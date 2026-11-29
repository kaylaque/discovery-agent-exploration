from discovery_agent.research_store import (
    begin_task,
    complete_task,
    create_run,
    inspect_run,
    register_artifact,
    resume_task,
    transition,
)


def test_published_artifact_does_not_complete_task_and_resume_is_idempotent(tmp_path):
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
    task = {
        "schema_version": 1,
        "task_id": "t1",
        "round_number": 1,
        "question": "Search?",
        "hypothesis_ids": [],
        "alternatives": [],
        "input_artifact_ids": [],
        "operation": "literature.search",
        "parameters": {"source": "europepmc", "query": "PCR", "language": "en"},
        "expected_evidence": [],
        "interpretation_criteria": [],
        "budget": {},
        "stop_conditions": [],
        "escalation_conditions": [],
        "status": "planned",
    }
    begin_task(root, task)
    artifact = register_artifact(root, b"published", {"kind": "source_response"})
    assert resume_task(root, "t1")["status"] == "interrupted"
    complete_task(root, "t1", artifact["artifact_id"])
    assert resume_task(root, "t1")["artifact_id"] == artifact["artifact_id"]
    assert resume_task(root, "t1")["execution_kind"] == "replay"
    complete_task(root, "t1", artifact["artifact_id"])
    events = [event for event in inspect_run(root)["events"] if event["kind"] == "task_completed"]
    assert len(events) == 1
