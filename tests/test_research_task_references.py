import pytest

from discovery_agent.research_store import begin_task, create_run, transition


def test_task_cannot_reference_unknown_hypothesis(tmp_path):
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
        "task_id": "t1",
        "round_number": 1,
        "question": "Search?",
        "hypothesis_ids": ["missing"],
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
    with pytest.raises(ValueError):
        begin_task(root, task)
