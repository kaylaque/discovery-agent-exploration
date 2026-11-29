import pytest

from discovery_agent.contracts import validate_task


def task(parameters):
    return {
        "schema_version": 1,
        "task_id": "t1",
        "round_number": 1,
        "question": "Search?",
        "hypothesis_ids": [],
        "alternatives": [],
        "input_artifact_ids": [],
        "operation": "literature.search",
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
        {"source": "europepmc", "query": "", "language": "en"},
        {"source": "other", "query": "PCR", "language": "en"},
        {"source": "europepmc", "query": "PCR", "language": "en", "limit": 11},
        {"source": "europepmc", "query": "PCR", "language": "en", "endpoint": "https://localhost"},
    ],
)
def test_invalid_search_parameters_are_rejected(parameters):
    with pytest.raises(ValueError):
        validate_task(task(parameters))


def test_valid_search_parameters_are_accepted():
    value = task({"source": "europepmc", "query": "PCR", "language": "en", "limit": 10})
    assert validate_task(value) == value
