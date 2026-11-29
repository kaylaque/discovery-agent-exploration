from discovery_agent.research_store import append_memory, create_run, role_memory


def test_role_context_excludes_rejected_and_superseded_memory(tmp_path):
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
    original = append_memory(root, "procedural", "Old approach", [], "validated")
    correction = append_memory(root, "procedural", "Correct approach", [], "validated", original)
    append_memory(root, "procedural", "Rejected approach", [], "rejected")
    assert [item["entry_id"] for item in role_memory(root)] == [correction]
