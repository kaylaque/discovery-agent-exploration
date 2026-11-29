import pytest

from discovery_agent.research_store import begin_task, create_run, transition


def test_seventh_task_in_round_is_rejected(tmp_path):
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
    for i in range(7):
        task = {
            "schema_version": 1,
            "task_id": f"t{i}",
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
        }
        if i < 6:
            begin_task(root, task)
        else:
            with pytest.raises(ValueError, match="task_budget_exhausted"):
                begin_task(root, task)
