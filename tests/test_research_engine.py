import json

import pytest

from discovery_agent import research_engine
from discovery_agent.research_store import create_run, inspect_run


def question(tmp_path):
    path = tmp_path / 'question.json'
    path.write_text(json.dumps({
        'schema_version': 1, 'workflow_id': 'literature_troubleshooting',
        'case_id': 'fictional_plant_pcr',
        'question': 'What explains weak amplification in the plant sample?',
        'observations': [{'text': 'Purified control DNA amplifies.',
                          'provenance': 'fictional_researcher_assertion'}],
        'data_class': 'public', 'public_declared': True,
        'queries': [{'language': 'en', 'query': 'plant DNA PCR inhibition'}]}), encoding='utf-8')
    return path


def run(tmp_path):
    root = tmp_path / 'run'
    create_run(root, {'schema_version': 1, 'workflow_id': 'literature_troubleshooting',
                      'question': 'What happened?', 'data_class': 'public',
                      'profile': 'public_hosted', 'mode': 'guided',
                      'architecture': 'director', 'model_id': 'opencode-go/qwen3.6-plus'})
    return root


def test_guided_run_awaits_plan_approval_before_retrieval(tmp_path):
    root = run(tmp_path)
    plan = research_engine.plan_run(root, question(tmp_path))
    assert plan['status'] == 'awaiting_input'
    assert plan['reason'] == 'plan_approval'
    assert inspect_run(root)['source_queries'] == []


def test_confidential_profile_is_rejected_before_any_call(tmp_path):
    root = tmp_path / 'run'
    create_run(root, {'schema_version': 1, 'workflow_id': 'literature_troubleshooting',
                      'question': 'What happened?', 'data_class': 'public',
                      'profile': 'confidential_local', 'mode': 'guided',
                      'architecture': 'director', 'model_id': 'opencode-go/qwen3.6-plus'})
    with pytest.raises(ValueError, match='confidential execution not ready'):
        research_engine.preflight(root)
