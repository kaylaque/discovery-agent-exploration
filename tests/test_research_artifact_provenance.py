import json

from discovery_agent.research_store import create_run, inspect_run, register_artifact


def test_identical_bytes_keep_each_distinct_source_provenance(tmp_path):
    root = tmp_path / "run"
    create_run(
        root,
        {
            "schema_version": 1,
            "workflow_id": "literature_troubleshooting",
            "question": "What happened?",
            "data_class": "public",
            "profile": "public_hosted",
            "mode": "guided",
            "architecture": "director",
            "model_id": "opencode-go/qwen3.6-plus",
        },
    )
    first = register_artifact(root, b"same", {"source": "europepmc"})
    second = register_artifact(root, b"same", {"source": "crossref"})
    assert first["artifact_id"] == second["artifact_id"]
    provenance = inspect_run(root)["artifact_provenance"]
    assert {json.loads(item["metadata"])["source"] for item in provenance} == {
        "europepmc",
        "crossref",
    }
