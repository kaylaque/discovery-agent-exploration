import pytest

from discovery_agent.contracts import validate_role_result


def test_steward_rejects_empty_directions():
    with pytest.raises(ValueError):
        validate_role_result("steward", {"schema_version": 1, "hypotheses": [], "directions": []})


def test_steward_accepts_unresolved_hypothesis_and_direction():
    result = {
        "schema_version": 1,
        "hypotheses": [
            {
                "hypothesis_id": "h1",
                "text": "Template is degraded",
                "status": "proposed",
                "supporting_claim_ids": [],
                "contradicting_claim_ids": [],
                "what_would_change_it": ["Inspect template"],
            }
        ],
        "directions": [
            {
                "question": "Is template degraded?",
                "rationale": "Alternative",
                "missing_information": ["Template quality"],
                "queries": [{"language": "en", "query": "template degradation"}],
            }
        ],
    }
    assert validate_role_result("steward", result) == result
