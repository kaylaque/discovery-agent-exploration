import json

import pytest

from discovery_agent import roles
from discovery_agent.cli import main
from discovery_agent.research_store import inspect_run


def question(tmp_path):
    path = tmp_path / "question.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "workflow_id": "literature_troubleshooting",
                "case_id": "fictional_plant_pcr",
                "question": "What explains weak amplification?",
                "observations": [
                    {"text": "Control amplifies.", "provenance": "fictional_researcher_assertion"}
                ],
                "data_class": "public",
                "public_declared": True,
                "queries": [{"language": "en", "query": "plant DNA PCR inhibition"}],
            }
        ),
        encoding="utf-8",
    )
    return path


def test_demo_refuses_existing_root_and_bad_count(tmp_path):
    root = tmp_path / "comparison"
    root.mkdir()
    assert (
        main(
            [
                "research",
                "demo",
                "--root",
                str(root),
                "--question",
                str(question(tmp_path)),
                "--run-count",
                "2",
            ]
        )
        == 1
    )
    empty = tmp_path / "fresh"
    with pytest.raises(SystemExit):
        main(
            [
                "research",
                "demo",
                "--root",
                str(empty),
                "--question",
                str(question(tmp_path)),
                "--run-count",
                "3",
            ]
        )


def test_demo_runs_b_and_c_with_fixture_roles(tmp_path, monkeypatch):
    def fixture(call_id, run, role_name, payload, workspace):
        if role_name == "director":
            result = {"schema_version": 1, "stop": {"reason": "insufficient_evidence"}}
        else:
            result = {"schema_version": 1, "claim_reviews": []}
        (workspace / "result.json").write_text(json.dumps(result))
        return 0

    monkeypatch.setattr(roles, "spawn_role_process", fixture)
    monkeypatch.setattr(roles, "find_omp", lambda: "/bin/omp")
    root = tmp_path / "comparison"
    assert (
        main(
            [
                "research",
                "demo",
                "--root",
                str(root),
                "--question",
                str(question(tmp_path)),
                "--corpus",
                str(tmp_path),
                "--run-count",
                "2",
            ]
        )
        == 0
    )
    for name in ("b", "c"):
        run = inspect_run(root / name)
        assert run["status"] in {"unresolved", "completed"}
    comparison = json.loads((root / "comparison-final.json").read_text(encoding="utf-8"))
    assert comparison["runs"][0]["run_id"] == inspect_run(root / "b")["run_id"]
    assert comparison["runs"][1]["evaluation"]["expert_review"] == "not_measured"
