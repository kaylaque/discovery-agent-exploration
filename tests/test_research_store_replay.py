import pytest

from discovery_agent.research_store import (
    begin_model_call,
    create_run,
    interrupt_model_call,
    resume_model_call,
    transition,
)


def test_interrupted_model_call_requires_explicit_spend_permission(tmp_path):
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
    transition(root, "running")
    call = begin_model_call(root, "steward")
    interrupt_model_call(root, call)
    with pytest.raises(ValueError, match="allow-model-call"):
        resume_model_call(root, allow_model_call=False)
    new_call = resume_model_call(root, allow_model_call=True)
    assert new_call != call
