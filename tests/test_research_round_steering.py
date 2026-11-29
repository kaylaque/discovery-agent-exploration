import pytest

from discovery_agent.research_store import (
    begin_task,
    create_run,
    inspect_run,
    steer_round,
    transition,
)


def test_task_cannot_open_unsteered_second_round(tmp_path):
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
    task = {
        "schema_version": 1,
        "task_id": "t2",
        "round_number": 2,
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
    }
    with pytest.raises(ValueError, match="round_not_approved"):
        begin_task(root, task)


def test_scientist_steering_opens_new_round_at_approval_checkpoint(tmp_path):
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
    transition(root, "verification_required")
    transition(root, "awaiting_input", "scientist_steering")
    steer_round(root, "Inspect an alternative explanation")
    result = inspect_run(root)
    assert result["round_number"] == 2
    assert result["status"] == "awaiting_input"
    assert result["reason"] == "plan_approval"
