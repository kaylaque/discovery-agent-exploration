import importlib.util
import json
from pathlib import Path

import pytest

from discovery_agent.research_evaluation import evaluate_discovery_trace, freeze_discovery_trace


spec = importlib.util.spec_from_file_location(
    'synthetic_comparison', Path(__file__).resolve().parents[1] / 'scripts/run-synthetic-comparison.py'
)
comparison = importlib.util.module_from_spec(spec)
spec.loader.exec_module(comparison)


def fake_invoker(*, fail_variant=None, mismatched_fixture=False):
    commands = []

    def invoke(command):
        commands.append(command)
        result = {'returncode': 0, 'stdout': '', 'stderr': '', 'elapsed_seconds': 0.1}
        if '--variant' in command:
            variant = command[command.index('--variant') + 1]
            trace_path = Path(command[command.index('--output') + 1])
            trace = {'status': 'failed' if variant == fail_variant else 'stopped',
                     'variant': variant, 'model': 'model', 'thinking': 'low',
                     'limits': {'calls': 6}, 'fixture': {'sha256':
                         'different' if mismatched_fixture and variant == 'reviewed' else 'same'},
                     'rounds': [{'calls': [{'role': 'analyst', 'status': 'complete',
                                            'elapsed_seconds': 1.25}], 'checks': []}],
                     'evidence': [], 'claims': [], 'revisions': [],
                     'unresolved_questions': []}
            trace_path.write_text(json.dumps(trace), encoding='utf-8')
            if variant == fail_variant:
                result.update(returncode=1, stderr='provider failed')
        elif 'freeze' in command:
            freeze_discovery_trace(Path(command[-2]), Path(command[-1]))
        else:
            trace, freeze = map(Path, command[4:6])
            scorecard = evaluate_discovery_trace(trace, freeze)
            Path(command[-1]).write_text(json.dumps(scorecard), encoding='utf-8')
        return result

    return commands, invoke


def test_repeated_runs_are_frozen_before_independent_evaluation(tmp_path, monkeypatch):
    commands, invoke = fake_invoker()
    monkeypatch.setattr(comparison, 'invoke', invoke)
    report = comparison.run_comparison(tmp_path / 'run', tmp_path / 'experiment', 2)
    assert [item['variant'] for item in report['runs']] == [
        'baseline', 'reviewed', 'reviewed', 'baseline']
    assert max(i for i, command in enumerate(commands) if 'freeze' in command) < min(
        i for i, command in enumerate(commands) if 'evaluate' in command)
    assert report['same_fixture_and_configuration'] is True
    assert report['dimensions']['baseline']['reliability']['stopped'] == 2
    assert report['dimensions']['reviewed']['resources']['tokens'] == 'unknown'
    assert report['dimensions']['baseline']['memory'] == 'not_measured'
    assert report['dimensions']['reviewed']['resources']['model_calls_by_role'][0]['analyst'] == {
        'calls': 1, 'elapsed_seconds': 1.25}
    assert json.loads((tmp_path / 'experiment/comparison.json').read_text()) == report
    with pytest.raises(FileExistsError):
        comparison.run_comparison(tmp_path / 'run', tmp_path / 'experiment', 1)


def test_failed_runs_are_retained_and_not_comparable(tmp_path, monkeypatch):
    _, invoke = fake_invoker(fail_variant='reviewed')
    monkeypatch.setattr(comparison, 'invoke', invoke)
    report = comparison.run_comparison(tmp_path / 'run', tmp_path / 'experiment', 1)
    assert report['same_fixture_and_configuration'] is False
    assert report['dimensions']['reviewed']['reliability']['failed'] == 1
    assert report['runs'][1]['execution']['stderr'] == 'provider failed'
    assert report['runs'][1]['evaluation']['status'] == 'failed'


def test_different_fixture_is_not_comparable(tmp_path, monkeypatch):
    _, invoke = fake_invoker(mismatched_fixture=True)
    monkeypatch.setattr(comparison, 'invoke', invoke)
    report = comparison.run_comparison(tmp_path / 'run', tmp_path / 'experiment', 1)
    assert report['same_fixture_and_configuration'] is False


def test_missing_trace_and_evaluation_failure_are_retained(tmp_path, monkeypatch):
    _, base = fake_invoker()

    def invoke(command):
        if '--variant' in command and command[-1] == 'reviewed':
            return {'returncode': 1, 'stdout': '', 'stderr': 'launch failed', 'elapsed_seconds': 0.1}
        if 'evaluate' in command:
            return {'returncode': 1, 'stdout': '', 'stderr': 'invalid freeze', 'elapsed_seconds': 0.1}
        return base(command)

    monkeypatch.setattr(comparison, 'invoke', invoke)
    report = comparison.run_comparison(tmp_path / 'run', tmp_path / 'experiment', 1)
    assert report['runs'][0]['evaluation']['status'] == 'evaluation_failed'
    assert report['runs'][1]['evaluation']['status'] == 'not_evaluated'
    assert report['dimensions']['baseline']['reliability']['evaluation_failed_or_unavailable'] == 1
    assert report['same_fixture_and_configuration'] is False


def test_repetitions_must_be_positive(tmp_path):
    with pytest.raises(ValueError):
        comparison.run_comparison(tmp_path / 'run', tmp_path / 'experiment', 0)
    assert not (tmp_path / 'experiment').exists()
