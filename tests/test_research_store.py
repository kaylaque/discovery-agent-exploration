import sqlite3

import pytest

from discovery_agent.research_store import create_run, inspect_run, register_artifact, transition


def specification():
    return {
        "schema_version": 1,
        "workflow_id": "literature_troubleshooting",
        "question": "What might explain weak amplification?",
        "data_class": "public",
        "profile": "public_hosted",
        "mode": "guided",
        "architecture": "director",
        "model_id": "opencode-go/qwen3.6-plus",
    }


def test_run_records_atomic_transition_and_events_are_immutable(tmp_path):
    root = tmp_path / "run"
    create_run(root, specification())
    transition(root, "awaiting_input", "plan_approval")
    run = inspect_run(root)
    assert run["status"] == "awaiting_input"
    assert run["reason"] == "plan_approval"
    with sqlite3.connect(root / "state.sqlite3") as db, pytest.raises(sqlite3.IntegrityError):
        db.execute("DELETE FROM events")


def test_registered_artifact_detects_corruption(tmp_path):
    root = tmp_path / "run"
    create_run(root, specification())
    artifact = register_artifact(root, b"original", {"kind": "researcher_assertion"})
    (root / "artifacts" / artifact["sha256"]).write_bytes(b"corrupted")
    with pytest.raises(ValueError):
        inspect_run(root)


def test_existing_nonempty_run_is_not_overwritten(tmp_path):
    root = tmp_path / "run"
    root.mkdir()
    (root / "keep").write_text("important")
    with pytest.raises((ValueError, OSError)):
        create_run(root, specification())
    assert (root / "keep").read_text() == "important"
