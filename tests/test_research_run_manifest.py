from discovery_agent.research_store import create_run, inspect_run


def test_run_manifest_records_default_caps_and_config_hash(tmp_path):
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
    run = inspect_run(root)
    assert run["budget"]["model_calls"] == 8
    assert run["budget"]["searches"] == 18
    assert run["round_number"] == 1
    assert len(run["config_sha256"]) == 64
    assert len(run["code_sha256"]) == 64
    assert run["source_snapshot_sha256"] is None
    assert (root / "workspaces").is_dir()
