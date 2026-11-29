import pytest

from discovery_agent.contracts import validate_task


def task(parameters):
    return {
        "schema_version": 1,
        "task_id": "t1",
        "round_number": 1,
        "question": "Read?",
        "hypothesis_ids": [],
        "alternatives": [],
        "input_artifact_ids": [],
        "operation": "evidence.read",
        "parameters": parameters,
        "expected_evidence": [],
        "interpretation_criteria": [],
        "budget": {},
        "stop_conditions": [],
        "escalation_conditions": [],
        "status": "planned",
    }


@pytest.mark.parametrize(
    "parameters",
    [
        {},
        {"artifact_id": "a1"},
        {"artifact_id": "a1", "paragraph_ids": ["p1"] * 9},
        {"artifact_id": "a1", "paragraph_ids": ["../secret"]},
        {"artifact_id": "a1", "paragraph_ids": ["p1"], "json_pointers": ["/x"]},
    ],
)
def test_invalid_evidence_read_rejected(parameters):
    with pytest.raises(ValueError):
        validate_task(task(parameters))


def test_bounded_evidence_read_accepted():
    value = task({"artifact_id": "a1", "paragraph_ids": ["p1"]})
    assert validate_task(value) == value
