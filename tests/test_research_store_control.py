import pytest

from discovery_agent.research_store import (
    acquire_owner,
    append_memory,
    create_run,
    inspect_run,
    release_owner,
)


def specification():
    return {
        "schema_version": 1,
        "workflow_id": "literature_troubleshooting",
        "question": "What could explain the observation?",
        "data_class": "public",
        "profile": "public_hosted",
        "mode": "guided",
        "architecture": "director",
        "model_id": "opencode-go/qwen3.6-plus",
    }


def test_second_live_owner_is_rejected(tmp_path):
    root = tmp_path / "run"
    create_run(root, specification())
    token = acquire_owner(root)
    with pytest.raises(ValueError, match="run_busy"):
        acquire_owner(root)
    release_owner(root, token)
    acquire_owner(root)


def test_memory_corrections_append_without_overwriting(tmp_path):
    root = tmp_path / "run"
    create_run(root, specification())
    first = append_memory(root, "procedural", "First interpretation", [], "rejected")
    second = append_memory(
        root, "procedural", "Corrected interpretation", [], "validated", supersedes=first
    )
    memory = inspect_run(root)["memory_entries"]
    assert [item["entry_id"] for item in memory] == [first, second]
    assert memory[0]["text"] == "First interpretation"
    assert memory[1]["supersedes"] == first
