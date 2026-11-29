import pytest

from discovery_agent.research_store import begin_model_call, create_run, transition


def test_submitted_model_call_cannot_be_resubmitted_implicitly(tmp_path):
    root = tmp_path / 'run'
    create_run(root, {'schema_version': 1, 'workflow_id': 'literature_troubleshooting',
                      'question': 'What happened?', 'data_class': 'public',
                      'profile': 'public_hosted', 'mode': 'guided',
                      'architecture': 'director', 'model_id': 'opencode-go/qwen3.6-plus'})
    transition(root, 'running')
    begin_model_call(root, 'steward')
    with pytest.raises(ValueError, match='model_call_in_flight'):
        begin_model_call(root, 'steward')
