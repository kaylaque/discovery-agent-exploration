import pytest

from discovery_agent.research_store import (
    begin_task,
    complete_task,
    create_run,
    register_artifact,
    resume_task,
    transition,
)


def test_corrupted_input_invalidates_completed_task_replay(tmp_path):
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
    source = register_artifact(root, b"source", {"kind": "source_response"})
    output = register_artifact(root, b"output", {"kind": "worker_output"})
    transition(root, "running")
    begin_task(
        root,
        {
            "schema_version": 1,
            "task_id": "t1",
            "round_number": 1,
            "question": "Read?",
            "hypothesis_ids": [],
            "alternatives": [],
            "input_artifact_ids": [source["artifact_id"]],
            "operation": "evidence.read",
            "parameters": {"artifact_id": source["artifact_id"], "paragraph_ids": ["p1"]},
            "expected_evidence": [],
            "interpretation_criteria": [],
            "budget": {},
            "stop_conditions": [],
            "escalation_conditions": [],
            "status": "planned",
        },
    )
    complete_task(root, "t1", output["artifact_id"])
    (root / "artifacts" / source["artifact_id"]).write_bytes(b"changed")
    with pytest.raises(ValueError, match="integrity"):
        resume_task(root, "t1")
