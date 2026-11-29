import pytest

from discovery_agent.research_store import append_memory, create_run, transition


def test_cancelled_run_rejects_memory_changes(tmp_path):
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
        append_memory(root, "procedural", "Late result", [], "validated")
