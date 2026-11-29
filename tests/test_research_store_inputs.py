import pytest

from discovery_agent.research_store import begin_task, create_run, register_artifact, transition


def test_corrupted_input_artifact_cannot_start_task(tmp_path):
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
    artifact = register_artifact(root, b"original", {"kind": "source_response"})
    (root / "artifacts" / artifact["artifact_id"]).write_bytes(b"tampered")
    transition(root, "running")
    task = {
        "schema_version": 1,
        "task_id": "t1",
        "round_number": 1,
        "question": "Read?",
        "hypothesis_ids": [],
        "alternatives": [],
        "input_artifact_ids": [artifact["artifact_id"]],
        "operation": "evidence.read",
        "parameters": {"artifact_id": artifact["artifact_id"], "paragraph_ids": ["p1"]},
        "expected_evidence": [],
        "interpretation_criteria": [],
        "budget": {},
        "stop_conditions": [],
        "escalation_conditions": [],
        "status": "planned",
    }
    with pytest.raises(ValueError, match="integrity"):
        begin_task(root, task)
