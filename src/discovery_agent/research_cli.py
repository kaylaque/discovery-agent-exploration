"""Scientist-facing research commands."""

import argparse
import asyncio
import importlib.util
import json
import sys
from pathlib import Path


def _run_command(args) -> int:
    import sys

    from discovery_agent import research_engine
    from discovery_agent.research_store import inspect_run, run_status

    try:
        if args.command == "rubric-template":
            from discovery_agent.research_evaluation import write_rubric_template

            result = write_rubric_template(args.output)
        elif args.command == "acquire":
            from discovery_agent.research_engine import acquire_corpus

            result = acquire_corpus(args.question, args.output, args.languages, args.credentials)
        elif args.command == "demo":
            from discovery_agent.research_engine import run_demo

            result = run_demo(args.root, args.question, args.corpus, args.run_count, args.model)
        elif args.command == "compare":
            from discovery_agent.research_evaluation import compare_runs

            result = compare_runs(args.runs, args.output)
        elif args.command == "init":
            specification = {
                "schema_version": 1,
                "workflow_id": "literature_troubleshooting",
                "question": research_engine.load_question(args.question)["question"],
                "data_class": "public",
                "profile": args.profile.replace("-", "_"),
                "mode": args.mode,
                "architecture": args.architecture,
                "model_id": args.model,
                "question_path": str(args.question.absolute())}
            if args.corpus is not None:
                manifest = args.corpus / "manifest.json"
                if not manifest.is_file():
                    print(json.dumps({"status": "failed", "error": "corpus manifest missing"}),
                          file=sys.stderr)
                    return 1
                specification["corpus_path"] = str(args.corpus.absolute())
            from discovery_agent.research_store import create_run

            create_run(args.run, specification)
            result = {"status": "planned", "run_id": inspect_run(args.run)["run_id"]}
        elif args.command == "discover":
            run = inspect_run(args.run)
            question_path = run["specification"].get("question_path")
            if run["status"] == "planned":
                result = research_engine.plan_run(args.run, Path(question_path))
                print(json.dumps(result, ensure_ascii=False))
                return 0
            result = {"status": run_status(args.run)}
        elif args.command == "approve":
            research_engine.approve(args.run, args.question)
            result = {"status": "running"}
        elif args.command == "cancel":
            research_engine.cancel(args.run)
            result = {"status": "cancelled"}
        elif args.command == "pause":
            research_engine.pause(args.run)
            result = {"status": "awaiting_input", "reason": "paused"}
        elif args.command == "preflight":
            result = research_engine.preflight(args.run)
        elif args.command == "report":
            from discovery_agent.research_store import inspect_run

            run = inspect_run(args.run)
            role_results = [json.loads(
                (args.run / "artifacts" / item["sha256"]).read_text(encoding="utf-8"))
                for item in run["artifacts"]
                if json.loads(item["metadata"]).get("kind") == "role_result"]
            if args.format == "markdown":
                lines = ["# Research report", "", f"Run: `{run['run_id']}`",
                         f"Status: {run['status']} ({run.get('reason') or '-'})", ""]
                for item in run["literature_records"]:
                    lines.append(f"- {item['title_original']} ({item['language']}, "
                                 f"{item['access_level']})")
                body = "\n".join(lines) + "\n"
            else:
                body = json.dumps({"status": run["status"], "role_results": role_results,
                                   "records": run["literature_records"]}, ensure_ascii=False)
            print(body)
            return 0
        elif args.command == "inspect-run":
            result = inspect_run(args.run)
        else:
            result = {"status": "not_implemented", "command": args.command}
    except (OSError, ValueError, KeyError) as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="discovery-agent research")
    sub = parser.add_subparsers(dest="command", required=True)
    example = sub.add_parser("example")
    example.add_argument("--output", type=Path, required=True)
    sources = sub.add_parser("sources")
    source_commands = sources.add_subparsers(dest="source_command", required=True)
    status = source_commands.add_parser("status")
    status.add_argument("--credentials", type=Path)
    login = source_commands.add_parser("login")
    login.add_argument("source", choices=["openalex"])
    login.add_argument("--credentials", type=Path, required=True)
    init = sub.add_parser("init")
    init.add_argument("--run", type=Path, required=True)
    init.add_argument("--question", type=Path, required=True)
    init.add_argument("--architecture", choices=["fixed", "director", "audited"], required=True)
    init.add_argument("--mode", choices=["guided", "delegated"], required=True)
    init.add_argument(
        "--profile", choices=["public-hosted", "public-local", "confidential-local"], required=True
    )
    init.add_argument(
        "--languages", nargs="+", choices=["en", "zh", "ru"], default=["en", "zh", "ru"]
    )
    init.add_argument("--model", required=True)
    for name in ("discover", "preflight", "approve", "resume", "pause", "cancel", "inspect-run"):
        command_parser = sub.add_parser(name)
        command_parser.add_argument("--run", type=Path, required=True)
        if name == "approve":
            command_parser.add_argument("--question", type=Path, required=True)
        if name == "resume":
            command_parser.add_argument("--allow-model-call", action="store_true")
    steer = sub.add_parser("steer")
    steer.add_argument("--run", type=Path, required=True)
    steer.add_argument("--json", type=Path, required=True)
    report = sub.add_parser("report")
    report.add_argument("--run", type=Path, required=True)
    report.add_argument("--format", choices=["json", "markdown"], default="json")
    rubric = sub.add_parser("rubric-template")
    rubric.add_argument("--output", type=Path, required=True)
    acquire = sub.add_parser("acquire")
    acquire.add_argument("--question", type=Path, required=True)
    acquire.add_argument("--output", type=Path, required=True)
    acquire.add_argument("--languages", nargs="+", choices=["en", "zh", "ru"], required=True)
    acquire.add_argument("--credentials", type=Path)
    demo = sub.add_parser("demo")
    demo.add_argument("--root", type=Path, required=True)
    demo.add_argument("--question", type=Path, required=True)
    demo.add_argument("--corpus", type=Path)
    demo.add_argument("--run-count", type=int, choices=[1, 2], required=True)
    demo.add_argument("--model", default="openai-codex/gpt-6.2-sol")
    compare = sub.add_parser("compare")
    compare.add_argument("--runs", nargs="+", type=Path, required=True)
    compare.add_argument("--output", type=Path, required=True)
    init.add_argument("--corpus", type=Path)
    args = parser.parse_args(argv)
    if args.command in {
        "init",
        "discover",
        "preflight",
        "approve",
        "resume",
        "pause",
        "cancel",
        "steer",
        "inspect-run",
        "report",
        "acquire",
        "rubric-template",
        "demo",
        "compare",
    }:
        return _run_command(args)
    if args.command == "sources":
        from discovery_agent.openalex_mcp import FileTokenStorage, login_openalex

        if args.source_command == "status":
            available = importlib.util.find_spec("mcp") is not None
            openalex_status = "access_required" if available else "literature_mcp_extra_missing"
            try:
                if (
                    available
                    and args.credentials
                    and FileTokenStorage(args.credentials).valid_noninteractive()
                ):
                    openalex_status = "configured_not_verified"
            except (OSError, ValueError):
                print(
                    json.dumps({"status": "failed", "error_code": "credentials_invalid"}),
                    file=sys.stderr,
                )
                return 1
            print(
                json.dumps(
                    {
                        "europepmc": {"status": "configured_not_verified"},
                        "crossref": {"status": "configured_not_verified"},
                        "openalex": {"status": openalex_status},
                    }
                )
            )
            return 0
        try:
            result = asyncio.run(login_openalex(args.credentials))
        except (OSError, ValueError):
            result = {"status": "credentials_invalid"}
        print(json.dumps(result))
        return 0 if result["status"] == "authorized" else 1
    if args.command == "example":
        data = {
            "schema_version": 1,
            "workflow_id": "literature_troubleshooting",
            "case_id": "fictional_plant_pcr",
            "question": (
                "Purified control DNA amplifies, but DNA extracted from a plant sample "
                "gives weak or absent PCR product. What alternative explanations fit, "
                "what evidence should we inspect, and which controls would distinguish "
                "them before changing the experiment?"
            ),
            "observations": [
                {
                    "text": "Purified control DNA amplifies.",
                    "provenance": "fictional_researcher_assertion",
                },
                {
                    "text": "DNA extracted from a plant sample gives weak or absent PCR product.",
                    "provenance": "fictional_researcher_assertion",
                },
            ],
            "data_class": "public",
            "public_declared": True,
            "queries": [
                {
                    "language": "en",
                    "query": "plant DNA PCR inhibition internal amplification control",
                },
                {
                    "language": "en",
                    "query": "plant DNA PCR failure template degradation primer mismatch",
                },
                {"language": "zh", "query": "植物 DNA PCR 抑制 内部扩增对照"},
                {"language": "zh", "query": "植物 DNA PCR 失败 模板降解 引物错配"},
                {
                    "language": "ru",
                    "query": "ДНК растений ингибирование ПЦР внутренний контроль амплификации",
                },
                {
                    "language": "ru",
                    "query": (
                        "ДНК растений отсутствие амплификации деградация матрицы "
                        "несоответствие праймеров"
                    ),
                },
            ],
        }
        try:
            with args.output.open("x", encoding="utf-8") as stream:
                json.dump(data, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
        except OSError as exc:
            print(json.dumps({"error_code": "io_error", "error": str(exc)}), file=sys.stderr)
            return 1
        return 0
    return 1
