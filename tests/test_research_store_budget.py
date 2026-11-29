import hashlib

import pytest

from discovery_agent import research_store


def test_artifact_budget_counts_unique_bytes(tmp_path, monkeypatch):
    root = tmp_path / "run"
    research_store.create_run(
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
    monkeypatch.setattr(research_store, "MAX_ARTIFACT_BYTES", 10)
    research_store.register_artifact(root, b"123456", {"source": "a"})
    research_store.register_artifact(root, b"123456", {"source": "b"})
    with pytest.raises(ValueError, match="budget"):
        research_store.register_artifact(root, b"abcdef", {"source": "c"})
    assert not (root / "artifacts" / hashlib.sha256(b"abcdef").hexdigest()).exists()
