import json

import pytest

from discovery_agent.research_evaluation import (
    compare_discovery_traces, compare_runs, evaluate, evaluate_discovery_trace,
    freeze_discovery_trace, main,
)
from discovery_agent.research_store import (
    begin_model_call, begin_task, complete_task, create_run, inspect_run,
    register_artifact, transition,
)


def make_run(tmp_path):
    root = tmp_path / 'run'
    create_run(root, {'schema_version': 1, 'workflow_id': 'literature_troubleshooting',
                      'question': 'What happened?', 'data_class': 'public',
                      'profile': 'public_hosted', 'mode': 'guided',
                      'architecture': 'director', 'model_id': 'opencode-go/qwen3.6-plus'})
    register_artifact(root, json.dumps({'claims': []}).encode(), {'kind': 'role_result'})
    return root


def test_unavailable_dimensions_are_not_inferred_from_artifacts_or_events(tmp_path):
    root = make_run(tmp_path)
    transition(root, 'running')
    begin_model_call(root, 'director')
    result = evaluate(root, {'schema_version': 1, 'case_id': 'x', 'criteria': [],
                             'expert_review': None})
    assert result['citation_identity']['status'] == 'not_measured'
    assert result['expert_review'] == 'not_measured'
    assert result['reproducibility']['status'] == 'not_measured'
    assert result['tool_and_model_calls'] == 'unknown'
    assert result['model_calls_submitted'] == 1
    assert result['task_completion'] == {
        'numerator': 0, 'denominator': 0, 'status': 'not_measured'
    }
    assert result['freeze_integrity']['status'] == 'not_measured'
    assert result['language_evidence']['status'] == 'not_measured'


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


def test_freeze_rejects_added_artifacts(tmp_path):
    root = make_run(tmp_path)
    artifact = inspect_run(root)['artifacts'][0]
    freeze_path = tmp_path / 'freeze.json'
    freeze_path.write_text(json.dumps({'artifact_sha256': {
        artifact['sha256']: artifact['size']
    }}), encoding='utf-8')
    rubric = {'schema_version': 1, 'expert_review': None}
    assert evaluate(root, rubric, freeze_path)['freeze_integrity']['status'] == 'pass'
    register_artifact(root, b'another artifact', {'kind': 'report'})
    with pytest.raises(ValueError, match='frozen artifacts changed'):
        evaluate(root, rubric, freeze_path)


def test_task_completion_uses_task_trace_not_role_artifacts(tmp_path):
    root = make_run(tmp_path)
    transition(root, 'running')
    task = {
        'schema_version': 1, 'task_id': 't1', 'round_number': 1,
        'question': 'Search?', 'hypothesis_ids': [], 'alternatives': [],
        'input_artifact_ids': [], 'operation': 'literature.search',
        'parameters': {'source': 'europepmc', 'query': 'PCR', 'language': 'en'},
        'expected_evidence': [], 'interpretation_criteria': [], 'budget': {},
        'stop_conditions': [], 'escalation_conditions': [], 'status': 'planned',
    }
    begin_task(root, task)
    artifact = register_artifact(root, b'response', {'kind': 'source_response'})
    complete_task(root, 't1', artifact['artifact_id'])
    task['task_id'] = 't2'
    begin_task(root, task)
    result = evaluate(root, {'schema_version': 1})
    assert result['task_completion'] == {
        'numerator': 1, 'denominator': 2, 'status': 'measured'
    }


def test_compare_preserves_failed_run_and_evaluation_failure(tmp_path):
    first = tmp_path / 'first'
    second = tmp_path / 'second'
    first.mkdir()
    second.mkdir()
    failed = make_run(first)
    corrupt = make_run(second)
    transition(failed, 'running')
    transition(failed, 'failed')
    artifact = inspect_run(corrupt)['artifacts'][0]
    (corrupt / 'artifacts' / artifact['sha256']).write_bytes(b'corrupt')
    output = tmp_path / 'comparison.json'
    result = compare_runs([failed, corrupt], output)
    assert result['runs'][0]['status'] == 'failed'
    assert result['runs'][0]['evaluation']['reproducibility']['status'] == 'not_measured'
    assert result['runs'][1]['status'] == 'evaluation_failed'
    assert 'integrity' in result['runs'][1]['error']
    assert json.loads(output.read_text(encoding='utf-8')) == result


def discovery_trace(variant='baseline'):
    request = {'operation': 'sequence_count', 'sequence': 'ACGT'}
    return {
        'status': 'stopped', 'variant': variant, 'stop_reason': 'evidence_sufficient',
        'fixture': {'sha256': 'fixture-hash'},
        'rounds': [{'calls': [{'role': 'analyst', 'status': 'complete'}],
                    'checks': [{'request': request, 'status': 'complete', 'evidence_id': 'E1'}]}],
        'evidence': [{'id': 'E1', 'request': request, 'result': {'count': 2},
                      'source': 'host computation on synthetic fixture'}],
        'claims': [{'id': 'C1', 'evidence_ids': ['E1']}],
        'revisions': [], 'unresolved_questions': [],
    }


def frozen_trace(tmp_path, name, trace):
    path = tmp_path / f'{name}.json'
    freeze = tmp_path / f'{name}-freeze.json'
    path.write_text(json.dumps(trace), encoding='utf-8')
    freeze_discovery_trace(path, freeze)
    return path, freeze


def test_discovery_evaluation_reports_citations_without_inventing_entailment(tmp_path):
    trace = discovery_trace('reviewed')
    trace['claims'].extend([{'id': 'C2', 'evidence_ids': ['missing']},
                            {'id': 'C3', 'evidence_ids': []}])
    path, freeze = frozen_trace(tmp_path, 'reviewed', trace)
    result = evaluate_discovery_trace(path, freeze)
    assert result['evidence_traceability'] == {'numerator': 1, 'denominator': 1}
    assert result['claim_citation_validity'] == {'numerator': 1, 'denominator': 3}
    assert result['scientific_entailment'] == 'not_measured'
    assert result['model_calls']['completed'] == 1
    assert result['reported_usage_or_cost'] == 'unknown'


def test_duplicate_or_unlinked_evidence_cannot_validate_citations(tmp_path):
    trace = discovery_trace()
    trace['evidence'].append(dict(trace['evidence'][0]))
    trace['rounds'][0]['checks'][0]['status'] = 'failed'
    path, freeze = frozen_trace(tmp_path, 'duplicate', trace)
    result = evaluate_discovery_trace(path, freeze)
    assert result['evidence_traceability'] == {'numerator': 0, 'denominator': 2}
    assert result['claim_citation_validity'] == {'numerator': 0, 'denominator': 1}


def test_discovery_comparison_preserves_failures_and_rejects_changed_trace(tmp_path):
    baseline = frozen_trace(tmp_path, 'baseline', discovery_trace())
    failed_trace = discovery_trace('reviewed')
    failed_trace.update(status='failed', error='provider unavailable')
    reviewed = frozen_trace(tmp_path, 'reviewed', failed_trace)
    result = compare_discovery_traces([baseline, reviewed], tmp_path / 'comparison.json')
    assert result['same_fixture_stopped'] is False
    assert result['runs'][1]['status'] == 'failed'
    assert result['runs'][1]['error'] == 'provider unavailable'
    baseline[0].write_text('{}', encoding='utf-8')
    with pytest.raises(ValueError, match='frozen trace changed'):
        evaluate_discovery_trace(*baseline)
    result = compare_discovery_traces([baseline, reviewed], tmp_path / 'comparison.json')
    assert result['runs'][0]['status'] == 'evaluation_failed'
    assert result['runs'][1]['status'] == 'failed'


def test_discovery_comparison_matches_fixture_and_protects_inputs(tmp_path):
    baseline = frozen_trace(tmp_path, 'baseline', discovery_trace())
    reviewed = frozen_trace(tmp_path, 'reviewed', discovery_trace('reviewed'))
    result = compare_discovery_traces([baseline, reviewed], tmp_path / 'comparison.json')
    assert result['same_fixture_stopped'] is True
    with pytest.raises(ValueError, match='separate'):
        compare_discovery_traces([baseline, reviewed], baseline[0])
    with pytest.raises(FileExistsError):
        freeze_discovery_trace(*baseline)


def test_discovery_cli_freezes_evaluates_and_compares(tmp_path, capsys):
    baseline = tmp_path / 'baseline.json'
    reviewed = tmp_path / 'reviewed.json'
    baseline.write_text(json.dumps(discovery_trace()), encoding='utf-8')
    reviewed.write_text(json.dumps(discovery_trace('reviewed')), encoding='utf-8')
    baseline_freeze = tmp_path / 'baseline-freeze.json'
    reviewed_freeze = tmp_path / 'reviewed-freeze.json'
    assert main(['freeze', str(baseline), str(baseline_freeze)]) == 0
    assert main(['freeze', str(reviewed), str(reviewed_freeze)]) == 0
    output = tmp_path / 'evaluation.json'
    assert main(['evaluate', str(baseline), str(baseline_freeze), '--output', str(output)]) == 0
    assert json.loads(output.read_text())['claim_citation_validity']['numerator'] == 1
    comparison = tmp_path / 'comparison.json'
    assert main(['compare', '--run', str(baseline), str(baseline_freeze),
                 '--run', str(reviewed), str(reviewed_freeze),
                 '--output', str(comparison)]) == 0
    assert json.loads(comparison.read_text())['same_fixture_stopped'] is True
    assert main(['evaluate', str(baseline), str(baseline_freeze),
                 '--output', str(baseline)]) == 1
    assert 'separate' in capsys.readouterr().err
