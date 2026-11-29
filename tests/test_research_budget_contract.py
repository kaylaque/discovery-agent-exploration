import pytest

from discovery_agent.contracts import validate_task


def task(budget):
    return {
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
        "budget": budget,
        "stop_conditions": [],
        "escalation_conditions": [],
        "status": "planned",
    }


@pytest.mark.parametrize(
    "budget", [{"searches": -1}, {"searches": 0}, {"searches": True}, {"shell": "rm -rf /"}]
)
def test_invalid_task_budget_rejected(budget):
    with pytest.raises(ValueError):
        validate_task(task(budget))
