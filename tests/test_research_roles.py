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
    env = {**__import__("os").environ, "DISCOVERY_ROLE_PAYLOAD": json.dumps({"question": "test"}),
           "DISCOVERY_ROLE_RUN": str(root), "DISCOVERY_ROLE_CALL": "test"}
    result = subprocess.run(
        [
            omp,
            "--profile",
            "wetlab-public",
            "--model",
            "openai-codex/gpt-6.2-sol",
            "--thinking",
            "low",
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
            "--tools",
            "submit_role_result",
            "--no-lsp",
            "--no-pty",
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
    assert set(json.loads(active.removeprefix("ACTIVE="))) - {"report_issue"} == {"submit_role_result"}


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


def test_working_memory_is_reserved(tmp_path):
    with pytest.raises(ValueError, match="working_memory"):
        roles.run_role(tmp_path, "director", {"working_memory": [{"text": "forged"}]})


def test_role_brief_uses_bounded_current_run_memory_and_records_attribution(tmp_path, monkeypatch):
    from discovery_agent.research_store import (
        append_memory,
        create_run,
        inspect_run,
        register_artifact,
        transition,
    )

    specification = {
        "schema_version": 1,
        "workflow_id": "literature_troubleshooting",
        "question": "What happened?",
        "data_class": "public",
        "profile": "public_hosted",
        "mode": "guided",
        "architecture": "director",
        "model_id": "configured-model",
    }
    root, other = tmp_path / "run", tmp_path / "other"
    for run in (root, other):
        create_run(run, specification)
        transition(run, "running")
    evidence = register_artifact(root, b"evidence", {"kind": "source"})["artifact_id"]
    append_memory(other, "procedural", "other run secret", [], "unvalidated")
    append_memory(root, "procedural", "discarded", [], "rejected")
    for index in range(25):
        append_memory(root, "procedural", f"note {index}", [], "unvalidated")
    validated = append_memory(root, "empirical", "supported finding", [evidence], "validated")
    tentative = append_memory(root, "empirical", "tentative finding", [evidence], "unvalidated")
    supplied = {"question": "What happened?"}
    captured = {}

    def fixture(call_id, run, role_name, payload, workspace):
        captured.update(payload)
        (workspace / "result.json").write_text(
            json.dumps({"schema_version": 1, "stop": {"reason": "insufficient_evidence"}})
        )
        return 0

    monkeypatch.setattr(roles, "spawn_role_process", fixture)
    result = roles.run_role(root, "director", supplied)
    assert supplied == {"question": "What happened?"}
    memory = captured["working_memory"]
    assert len(memory) <= 20
    assert sum(len(item["text"]) for item in memory) <= 12000
    entries = {item["entry_id"]: item for item in memory}
    assert entries[validated]["validation_status"] == "validated"
    assert entries[tentative]["validation_status"] == "unvalidated"
    assert entries[validated]["evidence_ids"] == [evidence]
    assert all(item["text"] not in {"other run secret", "discarded"} for item in memory)
    provenance = [
        json.loads(item["metadata"])
        for item in inspect_run(root)["artifact_provenance"]
    ]
    brief = next(item for item in provenance if item.get("kind") == "role_brief")
    result_metadata = next(item for item in provenance if item.get("kind") == "role_result")
    assert brief["call_id"] == result["call_id"]
    assert brief["model"] == roles._MODEL
    assert result_metadata["model"] == roles._MODEL
    brief_id = result_metadata["brief_artifact_id"]
    assert json.loads((root / "artifacts" / brief_id).read_text()) == captured
