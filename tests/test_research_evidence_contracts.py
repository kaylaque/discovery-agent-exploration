import pytest

from discovery_agent.contracts import validate_claim


def observation(evidence):
    return {
        "schema_version": 1,
        "claim_id": "c1",
        "text": "Observed",
        "kind": "observation",
        "status": "unresolved",
        "scope": "case",
        "supporting_evidence": evidence,
        "contradicting_evidence": [],
        "assumptions": [],
        "limitations": [],
        "what_would_change_it": [],
    }


def test_observation_rejects_fabricated_evidence_shape():
    with pytest.raises(ValueError):
        validate_claim(observation([{"anything": "fake"}]))


def test_original_evidence_requires_integrity_and_locator():
    evidence = {
        "artifact_id": "a1",
        "sha256": "a" * 64,
        "locator": "p1",
        "quote_original": "A sample observation.",
    }
    assert validate_claim(observation([evidence]))["supporting_evidence"] == [evidence]


def test_translation_must_include_language_and_model():
    evidence = {
        "artifact_id": "a1",
        "sha256": "a" * 64,
        "locator": "p1",
        "quote_original": "原文",
        "translation": "translated",
    }
    with pytest.raises(ValueError):
        validate_claim(observation([evidence]))
