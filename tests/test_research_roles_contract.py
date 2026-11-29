import pytest

from discovery_agent.contracts import validate_role_result


def test_reporter_rejects_unknown_claim_references():
    result = {
        "schema_version": 1,
        "claims": [],
        "observations": ["missing"],
        "interpretations": [],
        "unresolved": [],
        "next_actions": [],
    }
    with pytest.raises(ValueError):
        validate_role_result("reporter", result)


def test_auditor_rejects_duplicate_reviews():
    review = {
        "claim_id": "c1",
        "verdict": "unresolved",
        "cited_evidence_ids": [],
        "rationale": "Insufficient evidence",
    }
    result = {"schema_version": 1, "claim_reviews": [review, review]}
    with pytest.raises(ValueError):
        validate_role_result("auditor", result)


def test_auditor_accepts_one_unresolved_review():
    review = {
        "claim_id": "c1",
        "verdict": "unresolved",
        "cited_evidence_ids": [],
        "rationale": "Insufficient evidence",
    }
    result = {"schema_version": 1, "claim_reviews": [review]}
    assert validate_role_result("auditor", result) == result
