import importlib.util
import json
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "benchmark-memory.py"
spec = importlib.util.spec_from_file_location("memory_benchmark", SCRIPT)
benchmark = importlib.util.module_from_spec(spec)
spec.loader.exec_module(benchmark)


def test_benchmark_runs_repeated_fixtures_and_preserves_evidence(tmp_path):
    output = tmp_path / "benchmark"
    report = benchmark.run_benchmark(output, repetitions=2)
    assert report["passed"] is True
    assert len(report["runs"]) == 2 * len(benchmark.fixtures())
    assert report["provider_tokens"] is None
    assert report["provider_cost"] is None
    for item in report["runs"]:
        directory = output / f"{item['repetition']:03d}-{item['scenario']}"
        candidate = json.loads((directory / "candidate.json").read_text())
        oracle = json.loads((directory / "oracle.json").read_text())
        assert item["evaluation"]["passed"] is True
        assert {entry["entry_id"] for entry in candidate} == set(oracle["expected_ids"])
        assert (directory / "freeze.json").is_file()
        assert (directory / "evaluation.json").is_file()
        assert item["retrieval_seconds"] >= 0
        assert item["candidate_bytes"] == (directory / "candidate.json").stat().st_size
    with pytest.raises(FileExistsError):
        benchmark.run_benchmark(output, repetitions=1)


def test_incorrect_retrieval_is_scored_and_candidate_is_preserved(tmp_path, monkeypatch):
    original = benchmark.roles.role_memory

    def drop_memory(*args, **kwargs):
        original(*args, **kwargs)
        return []

    monkeypatch.setattr(benchmark.roles, "role_memory", drop_memory)
    output = tmp_path / "failure"
    report = benchmark.run_benchmark(output, repetitions=1)
    item = next(item for item in report["runs"] if item["scenario"] == "conflict")
    assert report["passed"] is False
    assert item["evaluation"]["passed"] is False
    directory = output / "001-conflict"
    assert json.loads((directory / "candidate.json").read_text()) == []
    assert len(json.loads((directory / "oracle.json").read_text())["contradictions"]) == 1
    assert (directory / "freeze.json").is_file()
    assert (output / "summary.json").is_file()


def test_exceptions_are_reported_without_losing_other_scenarios(tmp_path, monkeypatch):
    original = benchmark.prepare

    def fail_one(root, fixture):
        if fixture["name"] == "validation":
            raise RuntimeError("synthetic failure")
        return original(root, fixture)

    monkeypatch.setattr(benchmark, "prepare", fail_one)
    report = benchmark.run_benchmark(tmp_path / "errors", repetitions=1)
    assert report["passed"] is False
    assert report["runs"][0]["error"] == {"type": "RuntimeError", "message": "synthetic failure"}
    assert any(item.get("evaluation", {}).get("passed") for item in report["runs"][1:])


def test_repetitions_must_be_positive(tmp_path):
    with pytest.raises(ValueError):
        benchmark.run_benchmark(tmp_path / "invalid", repetitions=0)
    assert not (tmp_path / "invalid").exists()
