import pytest

from discovery_agent.research_store import create_run, register_artifact, register_claim


def test_claim_cannot_reference_unregistered_or_mismatched_artifact(tmp_path):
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
    artifact = register_artifact(root, b"observation", {"kind": "researcher_assertion"})
    claim = {
        "schema_version": 1,
        "claim_id": "c1",
        "text": "Observation",
        "kind": "observation",
        "status": "unresolved",
        "scope": "case",
        "supporting_evidence": [
            {
                "artifact_id": artifact["artifact_id"],
                "sha256": "a" * 64,
                "locator": "p1",
                "quote_original": "observation",
            }
        ],
        "contradicting_evidence": [],
        "assumptions": [],
        "limitations": [],
        "what_would_change_it": [],
    }
    with pytest.raises(ValueError):
        register_claim(root, claim)
    claim["supporting_evidence"][0]["sha256"] = artifact["sha256"]
    register_claim(root, claim)
