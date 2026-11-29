import json

from discovery_agent.cli import main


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


def test_rubric_template_writes_development_criteria(tmp_path):
    output = tmp_path / "rubric.json"
    assert main(["research", "rubric-template", "--output", str(output)]) == 0
    rubric = json.loads(output.read_text(encoding="utf-8"))
    assert rubric["schema_version"] == 1
    assert rubric["expert_review"] is None
    assert any(
        "inhibition" in c["description"] or "template" in c["description"]
        for c in rubric["criteria"]
    )


def test_acquire_requires_public_declared_question(tmp_path, monkeypatch):
    from discovery_agent import literature

    payload = json.dumps({"hitCount": 0, "resultList": {"result": []}}).encode()
    monkeypatch.setattr(literature, "_request", lambda *args: payload)
    output = tmp_path / "corpus"
    assert (
        main(
            [
                "research",
                "acquire",
                "--question",
                str(question(tmp_path)),
                "--output",
                str(output),
                "--languages",
                "en",
            ]
        )
        == 0
    )
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["queries"][0]["status"] == "no_results"
    assert manifest["coverage_gap"] is True
