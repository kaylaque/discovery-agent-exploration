import pytest

from discovery_agent.research_store import create_run, register_hypothesis


def test_hypothesis_rejects_unknown_claims(tmp_path):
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
    hypothesis = {
        "hypothesis_id": "h1",
        "text": "A possible cause",
        "status": "proposed",
        "supporting_claim_ids": ["missing"],
        "contradicting_claim_ids": [],
        "what_would_change_it": ["Obtain evidence"],
    }
    with pytest.raises(ValueError):
        register_hypothesis(root, hypothesis)
    hypothesis["supporting_claim_ids"] = []
    register_hypothesis(root, hypothesis)
