import pytest

from discovery_agent.contracts import validate_role_result


def make_task(i):
    return {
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


def test_director_rejects_more_than_six_tasks():
    with pytest.raises(ValueError):
        validate_role_result(
            "director", {"schema_version": 1, "tasks": [make_task(i) for i in range(7)]}
        )


def test_director_rejects_boolean_schema_version():
    with pytest.raises(ValueError):
        validate_role_result("director", {"schema_version": True, "tasks": [make_task(1)]})
