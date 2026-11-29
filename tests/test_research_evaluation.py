import json

import pytest

from discovery_agent.research_evaluation import evaluate
from discovery_agent.research_store import create_run, inspect_run, register_artifact


def make_run(tmp_path):
    root = tmp_path / 'run'
    create_run(root, {'schema_version': 1, 'workflow_id': 'literature_troubleshooting',
                      'question': 'What happened?', 'data_class': 'public',
                      'profile': 'public_hosted', 'mode': 'guided',
                      'architecture': 'director', 'model_id': 'opencode-go/qwen3.6-plus'})
    register_artifact(root, json.dumps({'claims': []}).encode(), {'kind': 'role_result'})
    return root


def test_deterministic_dimensions_report_numerators(tmp_path):
    root = make_run(tmp_path)
    result = evaluate(root, {'schema_version': 1, 'case_id': 'x', 'criteria': [],
                             'expert_review': None})
    assert result['citation_identity']['status'] == 'not_measured'
    assert result['expert_review'] == 'not_measured'
    assert result['reproducibility']['numerator'] >= 0


def test_evaluator_refuses_changed_artifacts(tmp_path):
    root = make_run(tmp_path)
    artifacts = inspect_run(root)['artifacts']
    sha = artifacts[0]['sha256']
    (root / 'artifacts' / sha).unlink()
    freeze_path = root / 'freeze.json'
    freeze_path.write_text(json.dumps({'artifact_sha256': {sha: artifacts[0]['size']}}),
                           encoding='utf-8')
    with pytest.raises(ValueError):
        evaluate(root, {'schema_version': 1, 'case_id': 'x', 'criteria': [],
                        'expert_review': None}, freeze_path)
