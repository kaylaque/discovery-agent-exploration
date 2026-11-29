from discovery_agent import research_store


def test_waiting_for_scientist_does_not_consume_active_time(tmp_path, monkeypatch):
    root = tmp_path / "run"
    clock = [100.0]
    monkeypatch.setattr(research_store.time, "monotonic", lambda: clock[0])
    research_store.create_run(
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
    research_store.transition(root, "running")
    clock[0] = 110.0
    research_store.transition(root, "awaiting_input", "scientist_steering")
    clock[0] = 210.0
    research_store.transition(root, "running")
    clock[0] = 215.0
    research_store.transition(root, "verification_required")
    research_store.transition(root, "completed")
    assert research_store.inspect_run(root)["active_seconds"] == 15.0
