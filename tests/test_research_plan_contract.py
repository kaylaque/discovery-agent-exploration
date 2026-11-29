import pytest

from discovery_agent.contracts import validate_role_result


def test_director_rejects_duplicate_task_ids():
    task = {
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
    }
    with pytest.raises(ValueError):
        validate_role_result("director", {"schema_version": 1, "tasks": [task, task]})
