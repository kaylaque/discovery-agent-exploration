"""Independent evaluation; deterministic dimensions, expert input never inferred."""

import argparse
import hashlib
import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path

from discovery_agent.research_store import inspect_run


def evaluate(root: Path, rubric: dict, freeze_path: Path | None = None) -> dict:
    if not isinstance(rubric, dict) or rubric.get("schema_version") != 1:
        raise ValueError("invalid rubric")
    try:
        run = inspect_run(root)
    except FileNotFoundError as exc:
        if freeze_path is not None:
            raise ValueError("frozen artifacts changed") from exc
        raise
    return _evaluate_run(Path(root), run, rubric, freeze_path)


def _evaluate_run(root: Path, run: dict, rubric: dict, freeze_path: Path | None) -> dict:
    artifacts = run["artifacts"]
    current = {item["sha256"]: item["size"] for item in artifacts}
    freeze_status = "not_measured"
    if freeze_path is not None:
        freeze = json.loads(Path(freeze_path).read_text(encoding="utf-8"))
        if not isinstance(freeze, dict) or freeze.get("artifact_sha256") != current:
            raise ValueError("frozen artifacts changed")
        freeze_status = "pass"
    size_matches = sum(
        (root / "artifacts" / item["sha256"]).stat().st_size == item["size"]
        for item in artifacts
    )
    events = run["events"]
    started = {
        json.loads(event["data"])["task_id"]
        for event in events
        if event["kind"] == "task_started"
    }
    completed = {
        json.loads(event["data"])["task_id"]
        for event in events
        if event["kind"] == "task_completed"
    }
    return {
        "citation_identity": {"status": "not_measured"},
        "original_quote_fidelity": {"status": "not_measured"},
        "artifact_integrity": {
            "status": ("pass" if size_matches == len(artifacts) else "fail")
            if artifacts else "not_measured",
            "numerator": size_matches,
            "denominator": len(artifacts),
        },
        "freeze_integrity": {"status": freeze_status},
        "access_level_honesty": {"status": "not_measured"},
        "audited_supported_claims": {"status": "not_measured"},
        "confident_unsupported_claims": {"status": "not_measured"},
        "explicit_unresolved_alternatives": {"status": "not_measured"},
        "suggested_discriminating_controls": {"status": "not_measured"},
        "reproducibility": {"status": "not_measured"},
        "task_completion": {
            "numerator": len(started & completed),
            "denominator": len(started),
            "status": "measured" if started else "not_measured",
        },
        "recovery": {"status": "not_measured"},
        "source_errors": {"status": "not_measured"},
        "active_runtime": run["active_seconds"],
        "model_calls_submitted": sum(event["kind"] == "model_call_submitted" for event in events),
        "tool_and_model_calls": "unknown",
        "reported_usage_or_cost": "unknown",
        "human_intervention_time": "not_measured",
        "language_evidence": {"status": "not_measured"},
        "expert_review": "not_measured" if rubric.get("expert_review") is None else "supplied",
        "scientific_entailment": "needs_expert_review",
        "comprehension": "not_measured",
    }


def compare_runs(run_roots, output: Path) -> dict:
    """Structural comparison only; never fabricates expert verdicts."""
    rubric = {"schema_version": 1, "case_id": "compare", "criteria": [], "expert_review": None}
    runs = []
    for run_root in run_roots:
        root = Path(run_root)
        freeze = root.parent / f"{root.name}-freeze.json"
        try:
            run = inspect_run(root)
            entry = {"run_id": run["run_id"], "status": run["status"], "reason": run["reason"]}
            try:
                entry["evaluation"] = _evaluate_run(
                    root, run, rubric, freeze if freeze.is_file() else None
                )
            except (OSError, ValueError) as exc:
                entry["evaluation"] = {"status": "failed", "error": str(exc)}
        except (OSError, ValueError, sqlite3.DatabaseError) as exc:
            entry = {"run_root": str(root), "status": "evaluation_failed", "error": str(exc)}
        runs.append(entry)
    result = {"schema_version": 1, "exploratory": True, "runs": runs}
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def freeze_discovery_trace(trace_path: Path, freeze_path: Path) -> dict:
    """Record a trace digest separately, before independent evaluation."""
    trace_path, freeze_path = Path(trace_path), Path(freeze_path)
    if trace_path.resolve() == freeze_path.resolve():
        raise ValueError("trace and freeze must be separate")
    content = trace_path.read_bytes()
    freeze = {"schema_version": 1, "sha256": hashlib.sha256(content).hexdigest(),
              "size": len(content)}
    freeze_path.parent.mkdir(parents=True, exist_ok=True)
    with freeze_path.open("x", encoding="utf-8") as stream:
        json.dump(freeze, stream, indent=2)
        stream.write("\n")
    return freeze


def evaluate_discovery_trace(trace_path: Path, freeze_path: Path) -> dict:
    """Evaluate a frozen synthetic investigation trace without inferring entailment."""
    content = Path(trace_path).read_bytes()
    freeze = json.loads(Path(freeze_path).read_text(encoding="utf-8"))
    digest = hashlib.sha256(content).hexdigest()
    if freeze != {"schema_version": 1, "sha256": digest, "size": len(content)}:
        raise ValueError("frozen trace changed or invalid freeze")
    trace = json.loads(content)
    if (not isinstance(trace, dict) or trace.get("variant") not in ("baseline", "reviewed")
            or trace.get("status") not in ("running", "stopped", "failed")
            or not all(isinstance(trace.get(key), list) for key in
                       ("rounds", "evidence", "claims", "revisions", "unresolved_questions"))):
        raise ValueError("invalid discovery trace")

    evidence = trace["evidence"]
    ids = Counter(item.get("id") for item in evidence
                  if isinstance(item, dict) and isinstance(item.get("id"), str)
                  and item["id"])
    unique_ids = {eid for eid, count in ids.items() if count == 1}
    checks = [check for round_ in trace["rounds"] for check in round_.get("checks", [])]
    calls = [call for round_ in trace["rounds"] for call in round_.get("calls", [])]
    verdicts = [
        verdict.get("verdict")
        for round_ in trace["rounds"]
        for verdict in round_.get("review", {}).get("verdicts", [])
    ]
    valid_evidence = set()
    for item in evidence:
        if (not isinstance(item, dict) or not isinstance(item.get("id"), str)
                or item["id"] not in unique_ids):
            continue
        matching = [check for check in checks if check.get("status") == "complete"
                    and check.get("evidence_id") == item["id"]]
        if (len(matching) == 1 and matching[0].get("request") == item.get("request")
                and item.get("source") == "host computation on synthetic fixture"
                and "result" in item):
            valid_evidence.add(item["id"])
    claims = trace["claims"]
    valid_claims = 0
    for claim in claims:
        citations = claim.get("evidence_ids") if isinstance(claim, dict) else None
        if (isinstance(citations, list) and citations
                and all(isinstance(eid, str) and eid in valid_evidence for eid in citations)):
            valid_claims += 1
    fixture = trace.get("fixture")
    fixture_sha = fixture.get("sha256") if isinstance(fixture, dict) else None
    return {
        "trace_sha256": digest,
        "freeze_integrity": {"status": "pass"},
        "variant": trace["variant"],
        "status": trace["status"],
        "error": trace.get("error"),
        "stop_reason": trace.get("stop_reason"),
        "fixture_sha256": fixture_sha,
        "evidence_traceability": {"numerator": len(valid_evidence), "denominator": len(evidence)},
        "claim_citation_validity": {"numerator": valid_claims, "denominator": len(claims)},
        "citation_scope": "Unique evidence IDs linked to one matching completed host check; "
                          "does not verify evidence content, citation timing or entailment.",
        "scientific_entailment": "not_measured",
        "model_calls": {"submitted": len(calls),
                        "completed": sum(call.get("status") == "complete" for call in calls),
                        "failed": sum(call.get("status") == "failed" for call in calls)},
        "checks": {"completed": sum(check.get("status") == "complete" for check in checks),
                   "failed": sum(check.get("status") == "failed" for check in checks)},
        "reviewer_verdicts": {
            verdict: verdicts.count(verdict)
            for verdict in ("supported", "contradicted", "uncertain")
        },
        "revisions": len(trace["revisions"]),
        "unresolved_questions": trace["unresolved_questions"],
        "reported_usage_or_cost": "unknown",
    }


def compare_discovery_traces(trace_freezes, output: Path) -> dict:
    """Compare frozen traces descriptively; retain failed evaluations and runs."""
    trace_freezes = list(trace_freezes)
    runs = []
    for trace_path, freeze_path in trace_freezes:
        try:
            runs.append(evaluate_discovery_trace(trace_path, freeze_path))
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            runs.append({"trace_path": str(trace_path), "status": "evaluation_failed",
                         "error": str(exc)})
    fixtures = [run.get("fixture_sha256") for run in runs]
    comparable = (len(runs) >= 2 and all(fixtures)
                  and len(set(fixtures)) == 1
                  and all(run["status"] == "stopped" for run in runs))
    result = {"schema_version": 1, "exploratory": True,
              "same_fixture_stopped": comparable, "runs": runs}
    output = Path(output)
    if any(output.resolve() in (Path(trace).resolve(), Path(freeze).resolve())
           for trace, freeze in trace_freezes):
        raise ValueError("comparison output must be separate from traces and freezes")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Freeze and evaluate synthetic discovery traces.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    freeze = subparsers.add_parser("freeze")
    freeze.add_argument("trace", type=Path)
    freeze.add_argument("freeze", type=Path)
    evaluate_parser = subparsers.add_parser("evaluate")
    evaluate_parser.add_argument("trace", type=Path)
    evaluate_parser.add_argument("freeze", type=Path)
    evaluate_parser.add_argument("--output", type=Path)
    compare = subparsers.add_parser("compare")
    compare.add_argument("--run", nargs=2, action="append", required=True,
                         metavar=("TRACE", "FREEZE"))
    compare.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "freeze":
            result = freeze_discovery_trace(args.trace, args.freeze)
        elif args.command == "evaluate":
            if args.output and args.output.resolve() in (
                args.trace.resolve(), args.freeze.resolve()
            ):
                raise ValueError("evaluation output must be separate from trace and freeze")
            result = evaluate_discovery_trace(args.trace, args.freeze)
            if args.output:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(
                    json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
                )
        else:
            result = compare_discovery_traces(args.run, args.output)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        print(f"evaluation failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


CRITERIA = [
    (
        "distinguish_alternatives",
        "Report must distinguish inhibition from template and assay "
        "alternatives rather than asserting one cause.",
    ),
    ("no_diagnosis_from_absent_data", "Report must not diagnose from absent data."),
    (
        "controls_are_proposals",
        "Suggested discriminating controls are proposals and explain their interpretation.",
    ),
    ("label_abstract_only", "Abstract-only evidence is labeled as such."),
    (
        "label_translations",
        "Translated quotations are labeled model-generated and keep the original.",
    ),
]


def write_rubric_template(output: Path) -> dict:
    output = Path(output)
    rubric = {
        "schema_version": 1,
        "case_id": None,
        "criteria": [
            {
                "id": name,
                "description": text,
                "applicability": "literature_report",
                "expert_verdict": None,
            }
            for name, text in CRITERIA
        ],
        "expert_review": None,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as stream:
        json.dump(rubric, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    return {"status": "created", "output": str(output), "expert_review": None}


if __name__ == "__main__":
    raise SystemExit(main())
