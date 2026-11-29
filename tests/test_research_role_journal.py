import json

import pytest

from discovery_agent.research_store import (
    begin_model_call,
    complete_model_call,
    create_run,
    register_artifact,
    transition,
)


def test_role_output_is_validated_before_completion(tmp_path):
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
    call_id = begin_model_call(root, "director")
    invalid = register_artifact(
        root, json.dumps({"schema_version": 1, "tasks": []}).encode(), {"kind": "role_result"}
    )
    with pytest.raises(ValueError):
        complete_model_call(root, call_id, invalid["artifact_id"])
    valid = register_artifact(
        root,
        json.dumps({"schema_version": 1, "stop": {"reason": "insufficient_evidence"}}).encode(),
        {"kind": "role_result"},
    )
    complete_model_call(root, call_id, valid["artifact_id"])
