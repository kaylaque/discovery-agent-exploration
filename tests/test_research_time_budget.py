import pytest

from discovery_agent import research_store


def test_no_model_call_starts_after_active_time_budget(tmp_path, monkeypatch):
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
    clock[0] = 1000.0
    with pytest.raises(ValueError, match="time_budget_exhausted"):
        research_store.begin_model_call(root, "steward")
