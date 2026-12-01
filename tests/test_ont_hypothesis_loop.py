import importlib.util
import json
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from discovery_agent.pilot import init


spec = importlib.util.spec_from_file_location(
    'ont_hypothesis_loop', Path(__file__).resolve().parents[1] / 'scripts/run-ont-hypothesis-loop.py'
)
loop = importlib.util.module_from_spec(spec)
spec.loader.exec_module(loop)


def analyst(*, checks=(), claims=(), decision='continue', hypotheses=(), unresolved=()):
    return {'hypotheses': list(hypotheses), 'checks': list(checks), 'claims': list(claims),
            'unresolved_questions': list(unresolved), 'decision': decision}


def claim(kind='observation'):
    return {'id': 'C1', 'statement': 'ACGT occurs twice', 'kind': kind,
            'evidence_ids': ['E1'], 'consequential': False}


def run_with_replies(tmp_path, monkeypatch, replies, variant='baseline'):
    run = tmp_path / 'run'
    init(run)
    output = tmp_path / 'trace.json'
    calls = []
    replies = iter(replies)

    def fake_run(command, call):
        calls.append((command, {}))
        value = next(replies)
        if isinstance(value, Exception):
            raise value
        event = {'type': 'message_end', 'message': {'role': 'assistant', 'content': [
            {'type': 'text', 'text': json.dumps(value)}]}}
        return SimpleNamespace(returncode=0, stdout=json.dumps(event), stderr='')

    monkeypatch.setattr(loop, 'run_measured', fake_run)
    status = loop.investigate(run, output, variant)
    return status, json.loads(output.read_text()), calls


def test_checks_create_evidence_that_is_cited_in_later_claim(tmp_path, monkeypatch):
    check = {'operation': 'sequence_count', 'sequence': 'ACGT'}
    status, trace, calls = run_with_replies(tmp_path, monkeypatch, [
        analyst(checks=[check], hypotheses=['ACGT repeats']),
        analyst(claims=[claim()], decision='evidence_sufficient'),
    ])
    assert status == 0
    assert trace['stop_reason'] == 'evidence_sufficient'
    assert trace['evidence'][0]['result'] == {'sequence': 'ACGT', 'count': 2}
    assert trace['claims'][0]['evidence_ids'] == ['E1']
    assert trace['revisions'][0]['after'] == trace['claims']
    assert '"id": "E1"' in calls[1][0][-1]
    assert [call['role'] for r in trace['rounds'] for call in r['calls']] == ['analyst', 'analyst']
    assert all('--no-tools' in command for command, _ in calls)
    assert all(call['usage'] == 'not_reported' for r in trace['rounds'] for call in r['calls'])


def test_review_is_attributed_and_followup_yields_evidence(tmp_path, monkeypatch):
    first = {'operation': 'sequence_count', 'sequence': 'ACGT'}
    followup = {'operation': 'list_reads'}
    review = {'verdicts': [{'id': 'C1', 'verdict': 'uncertain', 'reasoning': 'Needs context'}],
              'followup_checks': [followup]}
    status, trace, calls = run_with_replies(tmp_path, monkeypatch, [
        analyst(checks=[first]), analyst(claims=[claim('interpretation')]), review,
        analyst(claims=[claim()], decision='scientist_input', unresolved=['Identity unknown']),
    ], 'reviewed')
    assert status == 0
    assert trace['stop_reason'] == 'scientist_input'
    assert trace['rounds'][1]['review'] == review
    assert trace['rounds'][1]['checks'][0]['evidence_id'] == 'E2'
    assert trace['evidence'][1]['request'] == followup
    assert 'uncertain' in calls[-1][0][-1]
    assert trace['claims'] == [claim()]
    assert trace['unresolved_questions'] == ['Identity unknown']


def test_invalid_and_duplicate_checks_are_recorded_without_new_evidence(tmp_path, monkeypatch):
    valid = {'operation': 'list_reads'}
    status, trace, _ = run_with_replies(tmp_path, monkeypatch, [
        analyst(checks=[valid]),
        analyst(checks=[valid, {'operation': 'shell', 'command': 'id'}]),
    ])
    assert status == 0
    assert len(trace['evidence']) == 1
    assert trace['stop_reason'] == 'no_useful_check'
    assert all(item['status'] == 'failed' for item in trace['rounds'][1]['checks'])


def test_uncited_claim_and_provider_timeout_persist_failure(tmp_path, monkeypatch):
    status, trace, _ = run_with_replies(tmp_path, monkeypatch, [analyst(claims=[claim()])])
    assert status == 1
    assert trace['rounds'][0]['calls'][0]['status'] == 'failed'
    assert 'citation' in trace['error']

    other = tmp_path / 'other'
    other.mkdir()
    status, trace, _ = run_with_replies(other, monkeypatch, [
        subprocess.TimeoutExpired('omp', 90, output=b'partial')
    ])
    assert status == 1
    call = trace['rounds'][0]['calls'][0]
    assert call['stdout'] == 'partial'
    assert 'TimeoutExpired' in call['error']
    assert call['elapsed_seconds'] >= 0


def test_reported_usage_and_failed_cost_limit_are_saved(tmp_path, monkeypatch):
    run = tmp_path / 'run'
    init(run)
    output = tmp_path / 'trace.json'
    usage = {'input': 123, 'output': 45, 'cacheRead': 7}
    message = {'type': 'message_end', 'message': {
        'role': 'assistant', 'content': [{'type': 'text', 'text': 'partial'}], 'usage': usage}}

    def fake_run(command, call):
        assert command[command.index('--mode') + 1] == 'json'
        call.update(peak_ram=4096, peak_ram_unit='bytes',
                    peak_ram_method='sampled Linux process-tree RSS, 20ms interval')
        return SimpleNamespace(returncode=3, stdout=json.dumps(message), stderr='cost limit')

    monkeypatch.setattr(loop, 'run_measured', fake_run)
    assert loop.investigate(run, output) == 1
    call = json.loads(output.read_text())['rounds'][0]['calls'][0]
    assert call['usage'] == [usage]
    assert call['peak_ram'] == 4096
    assert call['returncode'] == 3
    assert call['stdout'] == 'partial'
    assert call['stderr'] == 'cost limit'
    assert call['elapsed_seconds'] >= 0
    assert call['status'] == 'failed'


def test_timeout_preserves_reported_usage(tmp_path, monkeypatch):
    run = tmp_path / 'run'
    init(run)
    output = tmp_path / 'trace.json'
    usage = {'input': 12, 'output': 5}
    event = {'type': 'message_end', 'message': {'role': 'assistant',
             'content': [{'type': 'text', 'text': 'partial'}], 'usage': usage}}

    def fake_run(command, call):
        call['peak_ram'] = 1024
        raise subprocess.TimeoutExpired(command, 90, output=json.dumps(event), stderr='timed out')

    monkeypatch.setattr(loop, 'run_measured', fake_run)
    assert loop.investigate(run, output) == 1
    call = json.loads(output.read_text())['rounds'][0]['calls'][0]
    assert call['usage'] == [usage]
    assert call['peak_ram'] == 1024
    assert call['stdout'] == 'partial'
    assert call['stderr'] == 'timed out'


@pytest.mark.parametrize('timeout', [False, True])
def test_process_sampling_survives_completion_and_timeout(monkeypatch, timeout):
    sampled = threading.Event()

    def fake_rss(pid):
        assert pid == 123
        sampled.set()
        return 8192

    class Process:
        pid = 123
        returncode = 0
        killed = False

        def communicate(self, timeout=None):
            assert sampled.wait(1)
            if timeout is not None and self_timeout:
                raise subprocess.TimeoutExpired('omp', timeout)
            return 'output', 'error'

    def killpg(pid, sig):
        assert pid == 123
        proc.killed = True

    self_timeout = timeout
    proc = Process()
    monkeypatch.setattr(loop.subprocess, 'Popen', lambda *args, **kwargs: proc)
    monkeypatch.setattr(loop.os, 'killpg', killpg)
    monkeypatch.setattr(loop, 'process_tree_rss', fake_rss)
    call = {}
    if timeout:
        with pytest.raises(subprocess.TimeoutExpired) as exc:
            loop.run_measured(['omp'], call)
        assert exc.value.stdout == 'output'
        assert proc.killed
    else:
        assert loop.run_measured(['omp'], call).stdout == 'output'
    assert call['peak_ram'] == 8192
    assert call['peak_ram_unit'] == 'bytes'


def test_policy_rejection_precedes_model_call(tmp_path, monkeypatch):
    run = tmp_path / 'run'
    init(run)
    (run / 'inputs' / 'reads.fastq').write_text('changed')
    monkeypatch.setattr(loop.subprocess, 'run', lambda *args, **kwargs: pytest.fail('model called'))
    output = tmp_path / 'trace.json'
    assert loop.investigate(run, output) == 1
    assert json.loads(output.read_text())['rounds'] == []


def test_host_checks_reject_unbounded_and_unknown_parameters():
    fixture = loop.synthetic_evidence()
    for check in [
        {'operation': 'sequence_count', 'sequence': 'A' * 101},
        {'operation': 'read_stats', 'read_id': 'missing'},
        {'operation': 'compare_reads', 'read_ids': ['missing', 'missing']},
        {'operation': 'list_reads', 'extra': True},
    ]:
        with pytest.raises(ValueError):
            loop.execute_check(check, fixture)
