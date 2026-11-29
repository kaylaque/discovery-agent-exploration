import pytest

from discovery_agent.research_store import (
    begin_model_call,
    create_run,
    register_artifact,
    transition,
)


def test_run_uses_lower_approved_call_and_artifact_limits(tmp_path):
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
            "budget": {"model_calls": 1, "artifact_bytes": 3},
        },
    )
    register_artifact(root, b"123", {"kind": "source"})
    with pytest.raises(ValueError, match="artifact_budget"):
        register_artifact(root, b"4", {"kind": "source"})
    transition(root, "running")
    begin_model_call(root, "steward")
    with pytest.raises(ValueError, match="model_call_budget"):
        begin_model_call(root, "director")
