"""Isolated OMP role execution; one process, one tool, no shell."""

import json
import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

from discovery_agent.contracts import InvalidContract
from discovery_agent.research_store import (
    begin_model_call,
    complete_model_call,
    register_artifact,
    role_memory,
    run_status,
)

_ALLOWED_ROLES = {"steward", "director", "reporter", "auditor"}
_RESULT_LIMIT = 64 * 1024
_PROFILE = "wetlab-public"
_MODEL = "openai-codex/gpt-6.2-sol"
_STAGE_SECONDS = 180
_EXTENSION = Path(__file__).resolve().parent.parent.parent / "integrations/omp/research-role.ts"
_FLAGS = [
    "--smol",
    "--slow",
    "--plan",
    "--no-prewalk",
    "--no-extensions",
    "--no-skills",
    "--no-rules",
    "--no-context-files",
    "--no-title",
    "--no-session",
    "--tools",
    "submit_role_result",
    "--no-lsp",
    "--no-pty",
]


def find_omp():
    return shutil.which("omp")


def _payload_type(payload):
    if not isinstance(payload, dict):
        raise InvalidContract("role payload must be an object")
    parameters = payload.get("parameters")
    if isinstance(parameters, dict) and any(
        key in parameters for key in ("path", "executable", "shell", "command", "endpoint", "url")
    ):
        raise InvalidContract("role payload contains forbidden parameters")
    if "working_memory" in payload:
        raise InvalidContract("working_memory is reserved for current-run memory")
    for key in ("path", "executable", "shell", "command", "endpoint", "url"):
        if key in payload:
            raise InvalidContract("role payload contains forbidden parameter")
    return payload


def spawn_role_process(call_id, root, role, payload, workspace):
    """Production launches the real OMP process; tests may monkeypatch this seam."""
    return _live_launcher(call_id, root, role, payload, workspace)


def run_role(root: Path, role: str, payload: dict) -> dict:
    if role not in _ALLOWED_ROLES:
        raise InvalidContract("unknown role")
    _payload_type(payload)
    root = Path(root)
    if run_status(root) != "running":
        raise ValueError("run_not_running")
    call_id = begin_model_call(root, role)
    workspace = root / "workspaces" / call_id
    result_path = workspace / "result.json"
    started = time.monotonic()
    try:
        workspace.mkdir(parents=True, exist_ok=False)
        role_payload = {
            **payload,
            "working_memory": role_memory(root, include_unvalidated=True),
        }
        brief = register_artifact(
            root,
            json.dumps(role_payload, ensure_ascii=False, sort_keys=True).encode("utf-8"),
            {"kind": "role_brief", "role": role, "call_id": call_id, "model": _MODEL},
        )
        exit_code = spawn_role_process(call_id, root, role, role_payload, workspace)
        elapsed = time.monotonic() - started
    except BaseException:
        _journal_failure(root, call_id, role, "interrupted")
        raise
    if exit_code != 0 or not result_path.is_file() or result_path.is_symlink():
        _journal_failure(root, call_id, role, "failed")
        raise ValueError("role_execution_failed")
    content = result_path.read_bytes()
    if len(content) > _RESULT_LIMIT:
        _journal_failure(root, call_id, role, "failed")
        raise ValueError("role result exceeds 64 KiB")
    artifact = register_artifact(
        root,
        content,
        {"kind": "role_result", "role": role, "call_id": call_id, "elapsed_seconds": elapsed,
         "model": _MODEL, "brief_artifact_id": brief["artifact_id"]},
    )
    try:
        complete_model_call(root, call_id, artifact["artifact_id"])
    except ValueError:
        _journal_failure(root, call_id, role, "failed")
        raise
    return {
        "call_id": call_id,
        "role": role,
        "artifact_id": artifact["artifact_id"],
        "result": json.loads(content.decode("utf-8")),
        "elapsed_seconds": elapsed,
    }


def _journal_failure(root, call_id, role, status):
    from discovery_agent.research_store import _database, _event
    from discovery_agent.research_store import _now as _timestamp

    try:
        with _database(root) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "UPDATE role_calls SET status = ? WHERE call_id = ? AND status = ?",
                (status, call_id, "submitted"),
            )
            _event(
                db, "model_call_" + status, {"call_id": call_id, "role": role, "at": _timestamp()}
            )
    except (OSError, ValueError):
        pass


def _live_launcher(call_id, root, role, payload, workspace):
    executable = find_omp()
    if not executable:
        raise ValueError("omp_not_installed")
    environment = {**os.environ, "DISCOVERY_ROLE_PAYLOAD": json.dumps(payload, ensure_ascii=False),
                   "DISCOVERY_ROLE_RUN": str(Path(root).resolve()), "DISCOVERY_ROLE_CALL": call_id}
    process = subprocess.Popen(
        [
            executable,
            "--profile",
            _PROFILE,
            "--model",
            _MODEL,
            "--thinking",
            "low",
            *_FLAGS,
            "-e",
            str(_EXTENSION),
            "--mode",
            "json",
            "-p",
            "--max-time",
            "180s",
            "--max-cost",
            "1",
        ],
        cwd=workspace,
        env=environment,
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
    )
    deadline = time.monotonic() + _STAGE_SECONDS
    while process.poll() is None:
        if run_status(root) != "running":
            os.killpg(process.pid, signal.SIGTERM)
            process.wait(timeout=5)
            return -1
        if time.monotonic() > deadline:
            os.killpg(process.pid, signal.SIGTERM)
            process.wait(timeout=5)
            return -1
        time.sleep(0.25)
    return process.returncode
