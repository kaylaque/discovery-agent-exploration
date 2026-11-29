from discovery_agent.research_store import create_run, register_artifact, run_status


def test_status_can_be_read_without_rehashing_unrelated_artifacts(tmp_path):
    root = tmp_path / 'run'
    create_run(root, {'schema_version': 1, 'workflow_id': 'literature_troubleshooting',
                      'question': 'What happened?', 'data_class': 'public',
                      'profile': 'public_hosted', 'mode': 'guided',
                      'architecture': 'director', 'model_id': 'opencode-go/qwen3.6-plus'})
    artifact = register_artifact(root, b'original', {'kind': 'source'})
    (root / 'artifacts' / artifact['artifact_id']).write_bytes(b'changed')
    assert run_status(root) == 'planned'
