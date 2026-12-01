"""General scientist-steered investigation engine; workflow supplies prompts only."""

import json
from pathlib import Path

from discovery_agent import roles
from discovery_agent.contracts import InvalidContract
from discovery_agent.research_store import (
    _change_status,
    _database,
    inspect_run,
    run_status,
)

OPERATIONS = {}


def operation(name):
    def register(func):
        OPERATIONS[name] = func
        return func

    return register


def _require_nonterminal(root):
    status = run_status(root)
    if status in {"completed", "unresolved", "failed", "cancelled"}:
        raise ValueError("run_is_terminal")


def load_question(path: Path) -> dict:
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise InvalidContract("unreadable question file") from exc
    required = {
        "schema_version",
        "workflow_id",
        "case_id",
        "question",
        "observations",
        "data_class",
        "public_declared",
        "queries",
    }
    if (
        not isinstance(value, dict)
        or set(value) != required
        or type(value["schema_version"]) is not int
        or value["schema_version"] != 1
        or value["workflow_id"] != "literature_troubleshooting"
        or not isinstance(value["case_id"], str)
        or not value["case_id"].strip()
        or not isinstance(value["question"], str)
        or not value["question"].strip()
        or value["data_class"] != "public"
        or value["public_declared"] is not True
        or not isinstance(value["observations"], list)
    ):
        raise InvalidContract("invalid question file")
    for observation in value["observations"]:
        if (
            not isinstance(observation, dict)
            or set(observation) != {"text", "provenance"}
            or observation["provenance"] != "fictional_researcher_assertion"
            or not isinstance(observation["text"], str)
            or not observation["text"].strip()
        ):
            raise InvalidContract("invalid observation")
    if not isinstance(value["queries"], list) or not value["queries"]:
        raise InvalidContract("missing approved queries")
    for query in value["queries"]:
        if (
            not isinstance(query, dict)
            or set(query) != {"language", "query"}
            or query["language"] not in {"en", "zh", "ru"}
            or not isinstance(query["query"], str)
            or not query["query"].strip()
            or len(query["query"]) > 2000
        ):
            raise InvalidContract("invalid approved query")
    return value


def preflight(root: Path) -> dict:
    run = inspect_run(root)
    profile = run["specification"]["profile"]
    if profile == "confidential_local":
        raise ValueError("confidential execution not ready")
    if run["specification"]["data_class"] not in {"public", "synthetic"}:
        raise ValueError("hosted profile requires explicit public or synthetic declaration")
    if roles.find_omp() is None:
        return {"status": "runtime_unverified", "reason": "omp_not_installed"}
    return {"status": "ready", "profile": profile, "model_id": run["specification"]["model_id"]}


def acquire_corpus(question_path: Path, output: Path, languages, credentials=None) -> dict:
    """Run the approved literal queries and snapshot honest coverage; no synthetic substitution."""
    from discovery_agent.literature import search_literature
    from discovery_agent.research_store import create_run, inspect_run

    value = load_question(question_path)
    output = Path(output)
    if output.exists() and any(output.iterdir()):
        raise ValueError("corpus output is not empty")
    output.mkdir(parents=True)
    root = output / "workspace"
    create_run(
        root,
        {
            "schema_version": 1,
            "workflow_id": value["workflow_id"],
            "question": value["question"],
            "data_class": "public",
            "profile": "public_hosted",
            "mode": "guided",
            "architecture": "fixed",
            "model_id": "none",
        },
    )
    from discovery_agent.research_store import transition

    transition(root, "running")
    query_log = []
    allowed = set(languages)
    for query in value["queries"]:
        if query["language"] not in allowed:
            continue
        for source in ("europepmc", "crossref"):
            result = search_literature(root, source, query["query"], query["language"])
            query_log.append(
                {
                    "source": source,
                    "query": query["query"],
                    "language": query["language"],
                    "status": result["status"],
                    "records": len(result["records"]),
                    "coverage": result.get("coverage", {}),
                }
            )
    manifest = {
        "schema_version": 1,
        "case_id": value["case_id"],
        "queries": query_log,
        "records": inspect_run(root)["literature_records"],
        "coverage_gap": not any(entry["records"] for entry in query_log),
        "execution_kind": "frozen_literature_corpus",
    }
    (output / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return {
        "status": "acquired",
        "queries": len(query_log),
        "records": len(manifest["records"]),
        "coverage_gap": manifest["coverage_gap"],
    }


def run_demo(
    root: Path, question_path: Path, corpus, run_count: int, model: str = "openai-codex/gpt-6.2-sol"
) -> dict:
    """Fresh B run, then fresh C with the same scope; freezes and evaluates outside the runs."""
    from discovery_agent.research_evaluation import evaluate
    from discovery_agent.research_store import create_run, register_artifact, transition

    root = Path(root)
    if root.exists() and any(root.iterdir()):
        raise ValueError("demo root is not empty")
    if run_count not in (1, 2):
        raise ValueError("run count must be 1 or 2")
    load_question(question_path)
    root.mkdir(parents=True)
    runs = []
    for label in ("b", "c")[:run_count]:
        run_root = root / label
        create_run(
            run_root,
            {
                "schema_version": 1,
                "workflow_id": "literature_troubleshooting",
                "question": load_question(question_path)["question"],
                "data_class": "public",
                "profile": "public_hosted",
                "mode": "delegated",
                "architecture": "director" if label == "b" else "audited",
                "model_id": model,
            },
        )
        transition(run_root, "running")
        try:
            result = roles.run_role(
                run_root,
                "director" if label == "b" else "auditor",
                {"question": load_question(question_path)["question"]},
            )
            report = register_artifact(
                run_root,
                json.dumps(result["result"], ensure_ascii=False, sort_keys=True).encode("utf-8"),
                {"kind": "report"},
            )
            transition(run_root, "verification_required")
            transition(run_root, "completed")
        except (ValueError, OSError):
            status = inspect_run(run_root)["status"]
            if status == "running":
                transition(run_root, "failed")
            runs.append({"run_id": inspect_run(run_root)["run_id"], "status": "failed"})
            continue
        runs.append(
            {
                "run_id": inspect_run(run_root)["run_id"],
                "status": "completed",
                "report_artifact": report["artifact_id"],
            }
        )
    evaluations = []
    for entry, label in zip(runs, ("b", "c")[:run_count], strict=False):
        run_root = root / label
        if entry["status"] == "failed":
            evaluations.append({"status": "failed", "expert_review": "not_measured"})
            continue
        freeze = {
            "artifact_sha256": {
                item["sha256"]: item["size"] for item in inspect_run(run_root)["artifacts"]
            }
        }
        (root / f"{label}-freeze.json").write_text(json.dumps(freeze), encoding="utf-8")
        evaluations.append(
            evaluate(
                run_root,
                {"schema_version": 1, "case_id": "demo", "criteria": [], "expert_review": None},
                root / f"{label}-freeze.json",
            )
        )
    comparison = {
        "schema_version": 1,
        "exploratory": True,
        "expert_review": "not_measured",
        "runs": [
            {"run_id": entry["run_id"], "status": entry["status"], "evaluation": evaluation}
            for entry, evaluation in zip(runs, evaluations, strict=False)
        ],
    }
    (root / "comparison-final.json").write_text(
        json.dumps(comparison, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return {"status": "completed", "runs": len(runs), "output": str(root)}


def plan_run(root: Path, question_path: Path) -> dict:
    """Deterministic round-one scope from the approved question file."""
    _require_nonterminal(root)
    load_question(question_path)
    with _database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        _change_status(db, "awaiting_input", "plan_approval")
    return {"status": "awaiting_input", "reason": "plan_approval"}


def approve(root: Path, question_path: Path) -> None:
    """Record operator approval of the exact plan/config hash."""
    _require_nonterminal(root)
    run = inspect_run(root)
    reasons = {"plan_approval", "scientist_steering"}
    if run["status"] != "awaiting_input" or run["reason"] not in reasons:
        raise ValueError("approval_not_requested")
    load_question(question_path)
    if run_status(root) != "awaiting_input":
        raise ValueError("approval_not_requested")
    with _database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        _change_status(db, "running")


def cancel(root: Path) -> None:
    _require_nonterminal(root)
    with _database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        _change_status(db, "cancelled")


def pause(root: Path) -> None:
    _require_nonterminal(root)
    if run_status(root) != "running":
        raise ValueError("pause_requires_running")
    with _database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        _change_status(db, "awaiting_input", "paused")


def execute_task(root: Path, task: dict) -> dict:
    """Validate policy and dispatch one reviewed worker operation."""
    from discovery_agent.contracts import validate_task

    _require_nonterminal(root)
    validate_task(task)
    handler = OPERATIONS.get(task["operation"])
    if handler is None:
        raise InvalidContract("unregistered operation")
    return handler(root, task["parameters"])
