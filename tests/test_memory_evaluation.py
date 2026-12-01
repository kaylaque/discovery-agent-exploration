import json

import pytest

from discovery_agent.memory_evaluation import evaluate_memory_output, freeze_memory_output


@pytest.fixture
def example(tmp_path):
    output = tmp_path / "output.json"
    freeze = tmp_path / "freeze.json"
    entries = [
        {"entry_id": "a", "evidence_ids": ["source-a"], "contradicts": ["b"]},
        {"entry_id": "b", "evidence_ids": ["source-b"], "contradicts": ["a"]},
    ]
    oracle = {
        "expected_ids": ["a", "b"],
        "contradictions": [["a", "b"]],
        "superseded_ids": ["old"],
        "allowed_ids": ["a", "b"],
        "citations": {"a": ["source-a"], "b": ["source-b"]},
        "limit": 2,
        "max_chars": 1000,
    }
    return output, freeze, entries, oracle


def evaluate(example, entries):
    output, freeze, _, oracle = example
    output.write_text(json.dumps(entries), encoding="utf-8")
    freeze_memory_output(output, freeze)
    return evaluate_memory_output(output, freeze, oracle)


def test_complete_output_passes_without_entailment_claim(example):
    result = evaluate(example, example[2])
    assert result["passed"]
    assert result["entailment"] == "not assessed"
    assert all(dimension["passed"] for dimension in result["dimensions"].values())


def test_missing_conflict_citation_and_stale_or_foreign_entries_are_reported(example):
    entries = [
        {"entry_id": "a", "evidence_ids": ["wrong"], "contradicts": ["b"]},
        {"entry_id": "old", "evidence_ids": [], "contradicts": []},
    ]
    result = evaluate(example, entries)
    dimensions = result["dimensions"]
    assert not result["passed"]
    assert dimensions["retention"]["missing_ids"] == ["b"]
    assert dimensions["contradictions"]["missing_pairs"] == [["a", "b"]]
    assert dimensions["superseded_leakage"]["leaked_ids"] == ["old"]
    assert dimensions["run_isolation"]["foreign_ids"] == ["old"]
    assert dimensions["citations"]["missing_citations"] == {
        "a": ["source-a"], "b": ["source-b"]
    }


def test_one_sided_contradiction_is_not_preserved(example):
    example[2][1]["contradicts"] = []
    result = evaluate(example, example[2])
    assert not result["dimensions"]["contradictions"]["passed"]


def test_duplicate_or_malformed_entries_and_bounds_fail(example):
    output, freeze, entries, oracle = example
    oracle["max_chars"] = 10
    output.write_text(json.dumps([entries[0], entries[0], None]), encoding="utf-8")
    freeze_memory_output(output, freeze)
    result = evaluate_memory_output(output, freeze, oracle)
    assert result["dimensions"]["format"]["malformed_indices"] == [1, 2]
    assert not result["dimensions"]["bounds"]["passed"]
    assert result["dimensions"]["bounds"]["count"] == 3


def test_freeze_detects_byte_changes_and_cannot_be_overwritten(example):
    output, freeze, entries, oracle = example
    output.write_text(json.dumps(entries), encoding="utf-8")
    freeze_memory_output(output, freeze)
    output.write_text(json.dumps(entries, indent=2), encoding="utf-8")
    result = evaluate_memory_output(output, freeze, oracle)
    assert not result["integrity"]["passed"]
    assert not result["passed"]
    with pytest.raises(FileExistsError):
        freeze_memory_output(output, freeze)
    assert not evaluate_memory_output(output, freeze, oracle)["passed"]


def test_invalid_output_and_freeze_fail_without_crashing(example):
    output, freeze, _, oracle = example
    output.write_bytes(b"not json")
    freeze.write_text("{}", encoding="utf-8")
    result = evaluate_memory_output(output, freeze, oracle)
    assert not result["passed"]
    assert not result["integrity"]["passed"]
    assert not result["dimensions"]["format"]["passed"]
    assert not result["dimensions"]["bounds"]["passed"]


def test_empty_zero_budget_and_invalid_oracle(example):
    output, freeze, _, oracle = example
    oracle.update(expected_ids=[], contradictions=[], citations={}, limit=0, max_chars=0)
    result = evaluate(example, [])
    assert result["passed"]
    oracle.pop("allowed_ids")
    with pytest.raises(ValueError, match="allowed_ids"):
        evaluate_memory_output(output, freeze, oracle)
