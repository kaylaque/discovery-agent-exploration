"""Benchmark synthetic memory retrieval without exposing the reference oracle to a role.

This is an exploratory deterministic fixture benchmark, not an agent or scientific
performance evaluation. The role transport is replaced by a local capture function.
"""

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from discovery_agent import roles  # noqa: E402
from discovery_agent.research_store import (  # noqa: E402
    append_memory, create_run, register_artifact, role_memory, transition,
)
from discovery_agent.memory_evaluation import (  # noqa: E402
    evaluate_memory_output, freeze_memory_output,
)

SPEC = {
    "schema_version": 1, "workflow_id": "literature_troubleshooting",
    "question": "Assess synthetic observations", "data_class": "synthetic",
    "profile": "public_local", "mode": "guided", "architecture": "director",
    "model_id": "synthetic-no-provider",
}


def fixtures():
    """Return fixture facts and independent expectations, not candidate-derived labels."""
    return [
        {"name": "validation", "entries": [
            ("supported", "empirical", "culture growth increased", "validated", None, []),
            ("tentative", "empirical", "culture growth may have increased", "unvalidated", None, []),
            ("rejected", "empirical", "culture growth stopped", "rejected", None, []),
        ], "expected": ["supported", "tentative"], "superseded": []},
        {"name": "correction", "entries": [
            ("old", "empirical", "temperature was 30", "validated", None, []),
            ("corrected", "empirical", "temperature was 20", "validated", "old", []),
            ("proposal", "empirical", "temperature may be 18", "unvalidated", "corrected", []),
        ], "expected": ["corrected", "proposal"], "superseded": ["old"]},
        {"name": "conflict", "entries": [
            ("increase", "empirical", "yield increased", "validated", None, []),
            ("decrease", "empirical", "yield decreased", "validated", None, ["increase"]),
        ], "expected": ["increase", "decrease"], "superseded": [],
         "conflicts": [["increase", "decrease"]]},
        {"name": "isolation", "entries": [
            ("local", "procedural", "local protocol uses buffer A", "validated", None, []),
        ], "foreign": True, "expected": ["local"], "superseded": []},
        {"name": "query_negative", "entries": [
            ("match", "procedural", "centrifuge calibration", "validated", None, []),
            ("unrelated", "procedural", "incubator humidity", "validated", None, []),
        ], "query": "centrifuge calibration", "expected": ["match"], "superseded": []},
        {"name": "bounded", "entries": [
            (f"note{i}", "procedural", f"protocol note {i}", "validated", None, [])
            for i in range(25)
        ], "expected": [f"note{i}" for i in range(5, 25)], "superseded": []},
    ]


def write_json(path, value):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, sort_keys=True)
        stream.write("\n")


def prepare(root, fixture):
    create_run(root, SPEC)
    transition(root, "running")
    evidence = register_artifact(root, b"synthetic evidence, not a scientific observation", {
        "kind": "synthetic_fixture"
    })["artifact_id"]
    ids, citations = {}, {}
    for name, kind, text, status, supersedes, conflicts in fixture["entries"]:
        sources = [evidence] if kind == "empirical" else []
        ids[name] = append_memory(root, kind, text, sources, status,
                                  supersedes=ids.get(supersedes),
                                  contradicts=[ids[key] for key in conflicts])
        citations[ids[name]] = sources
    if fixture.get("foreign"):
        other = root.parent / "foreign-run"
        create_run(other, SPEC)
        append_memory(other, "procedural", "foreign private protocol uses buffer B", [], "validated")
    expected = [ids[name] for name in fixture["expected"]]
    # This oracle is assembled from fixture declarations, never from retrieval output.
    return {"expected_ids": expected, "allowed_ids": expected,
            "superseded_ids": [ids[name] for name in fixture["superseded"]],
            "contradictions": [[ids[a], ids[b]] for a, b in fixture.get("conflicts", [])],
            "citations": {entry_id: citations[entry_id] for entry_id in expected if citations[entry_id]},
            "limit": 20, "max_chars": 12000}


def capture_role(root):
    captured = {}
    original = roles.spawn_role_process

    def transport(call_id, run, role, payload, workspace):
        captured["memory"] = payload["working_memory"]
        (workspace / "result.json").write_text(json.dumps({
            "schema_version": 1, "stop": {"reason": "insufficient_evidence"}
        }), encoding="utf-8")
        return 0

    roles.spawn_role_process = transport
    try:
        roles.run_role(root, "director", {"question": SPEC["question"]})
    finally:
        roles.spawn_role_process = original
    return captured["memory"]


def run_benchmark(output, repetitions=3):
    if type(repetitions) is not int or repetitions < 1:
        raise ValueError("repetitions must be a positive integer")
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    results = []
    for repetition in range(repetitions):
        for fixture in fixtures():
            directory = output / f"{repetition + 1:03d}-{fixture['name']}"
            directory.mkdir()
            item = {"repetition": repetition + 1, "scenario": fixture["name"],
                    "retrieval": "query" if "query" in fixture else "role_brief"}
            results.append(item)
            started = time.perf_counter()
            oracle = None
            try:
                root = directory / "run"
                oracle = prepare(root, fixture)
                retrieval_started = time.perf_counter()
                if "query" in fixture:
                    memory = role_memory(root, fixture["query"], include_unvalidated=True)
                else:
                    memory = capture_role(root)
                item["retrieval_seconds"] = time.perf_counter() - retrieval_started
                candidate = directory / "candidate.json"
                frozen = directory / "freeze.json"
                write_json(candidate, memory)
                freeze_memory_output(candidate, frozen)
                # Persist the private reference only after candidate generation and freezing.
                write_json(directory / "oracle.json", oracle)
                item["candidate_bytes"] = candidate.stat().st_size
                item["evaluation"] = evaluate_memory_output(candidate, frozen, oracle)
                write_json(directory / "evaluation.json", item["evaluation"])
            except Exception as exc:
                item["error"] = {"type": type(exc).__name__, "message": str(exc)}
                if oracle is not None and not (directory / "oracle.json").exists():
                    write_json(directory / "oracle.json", oracle)
            item["elapsed_seconds"] = time.perf_counter() - started
    report = {
        "schema_version": 1, "repetitions": repetitions, "runs": results,
        "passed": all(item.get("evaluation", {}).get("passed") is True for item in results),
        "limitations": [
            "Synthetic fixtures assess specified retrieval behavior, not scientific truth or downstream discovery quality.",
            "The role process is a local capture transport; no language model or provider is called.",
            "No provider tokens or monetary cost are measured; candidate bytes are not token counts.",
            "Wall time includes local storage and, for role briefs, simulated role journaling; it is not provider latency.",
            "Fixture text is deterministic, but generated entry IDs, timestamps and timings vary.",
        ],
        "provider_tokens": None, "provider_cost": None,
    }
    write_json(output / "summary.json", report)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new output directory (must not already exist)")
    parser.add_argument("--repetitions", type=int, default=3)
    args = parser.parse_args(argv)
    report = run_benchmark(args.output, args.repetitions)
    print(json.dumps({"passed": report["passed"], "output": str(args.output)}))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
