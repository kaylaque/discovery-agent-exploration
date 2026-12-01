import json
import sqlite3

import pytest

from discovery_agent.contracts import InvalidContract
from discovery_agent.research_store import (
    append_memory,
    create_run,
    inspect_run,
    register_artifact,
    role_memory,
)


@pytest.fixture
def runs(tmp_path):
    specification = {
        "schema_version": 1,
        "workflow_id": "literature_troubleshooting",
        "question": "What happened?",
        "data_class": "public",
        "profile": "public_hosted",
        "mode": "guided",
        "architecture": "director",
        "model_id": "model",
    }
    roots = [tmp_path / "first", tmp_path / "second"]
    for root in roots:
        create_run(root, specification)
    return roots


def test_conflicts_and_corrections_retain_immutable_history(runs):
    root = runs[0]
    evidence = register_artifact(root, b"evidence", {})["artifact_id"]
    original = append_memory(root, "empirical", "Temperature rose", [evidence], "validated")
    conflict = append_memory(root, "empirical", "Temperature fell", [evidence], "validated", contradicts=[original])
    proposal = append_memory(root, "empirical", "Temperature was steady", [evidence], "unvalidated", supersedes=original)
    current = {item["entry_id"]: item for item in role_memory(root, include_unvalidated=True)}
    assert set(current) == {original, conflict, proposal}
    assert current[original]["contradicts"] == [conflict]
    assert current[conflict]["contradicts"] == [original]
    assert current[proposal]["validation_status"] == "unvalidated"
    correction = append_memory(root, "empirical", "Temperature was unchanged", [evidence], "validated", supersedes=original)
    assert {item["entry_id"] for item in role_memory(root)} == {conflict, correction}
    assert [item["entry_id"] for item in inspect_run(root)["memory_entries"]] == [original, conflict, proposal, correction]
    with sqlite3.connect(root / "state.sqlite3") as db:
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE memory_entries SET text = 'changed'")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("DELETE FROM memory_contradictions")


def test_evidence_and_links_are_current_run_only(runs):
    first, second = runs
    evidence = register_artifact(first, b"one", {})["artifact_id"]
    entry = append_memory(first, "empirical", "Result", [evidence], "validated")
    with pytest.raises(InvalidContract):
        append_memory(second, "empirical", "Result", [evidence], "validated")
    with pytest.raises(InvalidContract):
        append_memory(second, "procedural", "Correction", [], "unvalidated", supersedes=entry)
    with pytest.raises(InvalidContract):
        append_memory(second, "procedural", "Conflict", [], "unvalidated", contradicts=[entry])
    with pytest.raises(InvalidContract):
        append_memory(first, "empirical", "Unsupported", [], "validated")
    assert role_memory(second, include_unvalidated=True) == []
    (first / "artifacts" / evidence).write_bytes(b"tampered")
    with pytest.raises(ValueError, match="integrity"):
        role_memory(first)
    with pytest.raises(ValueError, match="integrity"):
        append_memory(first, "empirical", "New result", [evidence], "validated")


def test_relevance_and_serialized_limits(runs):
    root = runs[0]
    relevant = append_memory(root, "procedural", "culture temperature measurement", [], "unvalidated")
    append_memory(root, "procedural", "culture temperature", [], "unvalidated")
    append_memory(root, "procedural", "unrelated task", [], "validated")
    result = role_memory(root, "temperature measurement", limit=1, include_unvalidated=True)
    assert [item["entry_id"] for item in result] == [relevant]
    assert role_memory(root, "nonexistent", include_unvalidated=True) == []
    assert role_memory(root, include_unvalidated=True, max_chars=10) == []
    bounded = role_memory(root, include_unvalidated=True, max_chars=500)
    assert len(json.dumps(bounded, ensure_ascii=False)) <= 500
    with pytest.raises(InvalidContract):
        role_memory(root, limit=101)


def test_older_run_recovers_without_contradiction_table(runs):
    root = runs[0]
    original = append_memory(root, "procedural", "Original", [], "validated")
    with sqlite3.connect(root / "state.sqlite3") as db:
        db.execute("DROP TABLE memory_contradictions")
    assert role_memory(root)[0]["contradicts"] == []
    conflict = append_memory(root, "procedural", "Conflicting", [], "unvalidated", contradicts=[original])
    entries = {item["entry_id"]: item for item in role_memory(root, include_unvalidated=True)}
    assert entries[original]["contradicts"] == [conflict]
