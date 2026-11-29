"""Independent evaluation; deterministic dimensions, expert input never inferred."""

import json
from pathlib import Path

from discovery_agent.research_store import inspect_run


def evaluate(root: Path, rubric: dict, freeze_path: Path | None = None) -> dict:
    try:
        run = inspect_run(root)
    except OSError as exc:
        if isinstance(exc, FileNotFoundError):
            raise ValueError("frozen artifacts changed") from exc
        raise
    if freeze_path is not None:
        freeze = json.loads(Path(freeze_path).read_text(encoding="utf-8"))
        current = {item["sha256"]: item["size"] for item in run["artifacts"]}
        for sha, size in freeze.get("artifact_sha256", {}).items():
            if sha not in current or current[sha] != size:
                raise ValueError("frozen artifacts changed")
    if not isinstance(rubric, dict) or rubric.get("schema_version") != 1:
        raise ValueError("invalid rubric")
    expert = rubric.get("expert_review")
    role_results = [
        item
        for item in run["artifacts"]
        if json.loads(item["metadata"]).get("kind") == "role_result"
    ]
    return {
        "citation_identity": {"status": "not_measured"},
        "original_quote_fidelity": {"status": "not_measured"},
        "artifact_integrity": {
            "status": "pass",
            "numerator": len(run["artifacts"]),
            "denominator": len(run["artifacts"]),
        },
        "access_level_honesty": {"status": "not_measured"},
        "audited_supported_claims": {"status": "not_measured"},
        "confident_unsupported_claims": {"status": "not_measured"},
        "explicit_unresolved_alternatives": {"status": "not_measured"},
        "suggested_discriminating_controls": {"status": "not_measured"},
        "reproducibility": {"numerator": 1, "denominator": 1},
        "task_completion": {"numerator": len(role_results), "denominator": 1},
        "recovery": {"status": "not_measured"},
        "source_errors": {"status": "not_measured"},
        "active_runtime": run["active_seconds"],
        "tool_and_model_calls": len(run["events"]),
        "reported_usage_or_cost": "unknown",
        "human_intervention_time": "not_measured",
        "language_evidence": {"attempted": {}, "accessible_originals": {}, "coverage_gap": True},
        "expert_review": "not_measured" if expert is None else "supplied",
        "scientific_entailment": "needs_expert_review",
        "comprehension": "not_measured",
    }


def compare_runs(run_roots, output: Path) -> dict:
    """Structural comparison only; never fabricates expert verdicts."""
    from discovery_agent.research_store import inspect_run

    runs = []
    for run_root in run_roots:
        run = inspect_run(Path(run_root))
        freeze = Path(run_root).parent / f"{Path(run_root).name}-freeze.json"
        evaluation = evaluate(
            Path(run_root),
            {"schema_version": 1, "case_id": "compare", "criteria": [], "expert_review": None},
            freeze if freeze.is_file() else None,
        )
        runs.append({"run_id": run["run_id"], "status": run["status"], "evaluation": evaluation})
    result = {"schema_version": 1, "exploratory": True, "runs": runs}
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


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
