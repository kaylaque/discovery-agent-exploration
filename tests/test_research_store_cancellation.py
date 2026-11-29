import pytest

from discovery_agent.research_store import (
    begin_task,
    complete_task,
    create_run,
    register_artifact,
    transition,
)


def test_cancelled_run_rejects_late_task_completion(tmp_path):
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
    begin_task(
        root,
        {
            "schema_version": 1,
            "task_id": "t1",
            "round_number": 1,
            "question": "Search?",
            "hypothesis_ids": [],
            "alternatives": [],
            "input_artifact_ids": [],
            "operation": "literature.search",
            "parameters": {"source": "europepmc", "query": "PCR", "language": "en"},
            "expected_evidence": [],
            "interpretation_criteria": [],
            "budget": {},
            "stop_conditions": [],
            "escalation_conditions": [],
            "status": "planned",
        },
    )
    artifact = register_artifact(root, b"response", {"kind": "source_response"})
    transition(root, "cancelled")
    with pytest.raises(ValueError, match="run_not_running"):
        complete_task(root, "t1", artifact["artifact_id"])
