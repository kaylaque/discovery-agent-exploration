import json
import shutil
import subprocess
from pathlib import Path

import pytest

from discovery_agent import roles


def test_unknown_role_is_rejected_before_spawning(tmp_path):
    with pytest.raises(ValueError):
        roles.run_role(tmp_path, "unknown_role", {})


def test_payload_path_or_code_in_parameters_is_rejected(tmp_path):
    with pytest.raises(ValueError):
        roles.run_role(tmp_path, "steward", {"payload": {"parameters": {"path": "/etc"}}})


omp = shutil.which("omp")


@pytest.mark.skipif(not omp, reason="omp not installed")
def test_real_omp_rpc_enables_only_submit_role_result(tmp_path):
    root = tmp_path / "run"
    root.mkdir()
    (root / "workspaces").mkdir()
    probe = tmp_path / "probe.ts"
    probe.write_text(
        'export default function(pi) { pi.on("session_start", () => { '
        'console.error("ACTIVE=" + JSON.stringify(pi.getActiveTools())); }); }'
    )
    extension = Path(roles.__file__).parent.parent.parent / "integrations/omp/research-role.ts"
    env = {**__import__("os").environ, "DISCOVERY_ROLE_PAYLOAD": json.dumps({"question": "test"})}
    result = subprocess.run(
        [
            omp,
            "--profile",
            "wetlab-public",
            "--model",
            "opencode-go/qwen3.6-plus",
            "--smol",
            "--slow",
            "--plan",
            "--no-prewalk",
            "--no-extensions",
            "-e",
            str(extension),
            "-e",
            str(probe),
            "--no-skills",
            "--no-rules",
            "--no-context-files",
            "--no-title",
            "--no-session",
            "--no-tools",
            "--mode",
            "rpc",
            "--no-ui",
        ],
        input='{"type":"get_state"}\n',
        capture_output=True,
        text=True,
        timeout=30,
        cwd=tmp_path,
        env=env,
    )
    active = next(line for line in result.stderr.splitlines() if line.startswith("ACTIVE="))
    assert set(json.loads(active.removeprefix("ACTIVE="))) == {"submit_role_result"}


def test_fixture_role_transport_completes_journal(tmp_path, monkeypatch):
    from discovery_agent.research_store import create_run, transition

    root = tmp_path / "run"
    create_run(
        root,
        {
            "schema_version": 1,
            "workflow_id": "literature_troubleshooting",
            "question": "What happened?",
            "data_class": "public",
            "profile": "public_hosted",
            "mode": "guided",
            "architecture": "director",
            "model_id": "opencode-go/qwen3.6-plus",
        },
    )
    transition(root, "running")
    monkeypatch.setattr(roles, "find_omp", lambda: "/bin/false")

    def fixture(call_id, run, role_name, payload, workspace):
        (workspace / "result.json").write_text(
            json.dumps({"schema_version": 1, "stop": {"reason": "insufficient_evidence"}})
        )
        return 0

    monkeypatch.setattr(roles, "spawn_role_process", fixture)
    assert (
        roles.run_role(root, "director", {"question": "What happened?", "budget": {}})["result"][
            "stop"
        ]["reason"]
        == "insufficient_evidence"
    )
