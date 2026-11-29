import pytest

from discovery_agent.research_store import create_run, register_artifact, transition


def test_cancelled_run_rejects_new_artifact_registration(tmp_path):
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
    transition(root, "running")
    transition(root, "cancelled")
    with pytest.raises(ValueError):
        register_artifact(root, b"late data", {"kind": "source_response"})
