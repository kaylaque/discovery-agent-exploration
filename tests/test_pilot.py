import hashlib
import json
import subprocess
import sys


def cli(*args):
    return subprocess.run(
        [sys.executable, '-m', 'discovery_agent.pilot', *map(str, args)],
        capture_output=True, text=True,
    )


def test_dummy_inspection(tmp_path):
    run = tmp_path / 'run'
    assert cli('dummy-init', '--root', run).returncode == 0
    assert cli('inspect-fastq', '--run', run).returncode == 0
    summary = json.loads((run / 'artifacts/fastq-summary.json').read_text())
    assert (summary['read_count'], summary['total_bases'], summary['gc_fraction']) == (4, 16, 0.5)
    assert (summary['min_length'], summary['max_length']) == (4, 4)


def test_malformed_and_truncated_fastq_fail(tmp_path):
    for index, text in enumerate(('@bad\nACGT\n+\nIII\n', '@bad\nACGT\n+\n', '')):
        run = tmp_path / str(index)
        assert cli('dummy-init', '--root', run).returncode == 0
        data = text.encode()
        (run / 'inputs/reads.fastq').write_bytes(data)
        manifest_path = run / 'manifest.json'
        manifest = json.loads(manifest_path.read_text())
        manifest['input_sha256'] = hashlib.sha256(data).hexdigest()
        manifest_path.write_text(json.dumps(manifest))
        assert cli('inspect-fastq', '--run', run).returncode != 0
        assert not (run / 'artifacts/fastq-summary.json').exists()


def test_changed_input_invalidates_result(tmp_path):
    run = tmp_path / 'run'
    assert cli('dummy-init', '--root', run).returncode == 0
    assert cli('inspect-fastq', '--run', run).returncode == 0
    input_path = run / 'inputs/reads.fastq'
    input_path.write_bytes(input_path.read_bytes().replace(b'ACGT', b'TCGT', 1))
    assert cli('inspect-fastq', '--run', run).returncode != 0
    assert cli('resume', '--run', run).returncode != 0


def test_refuses_existing_root(tmp_path):
    run = tmp_path / 'run'
    run.mkdir()
    (run / 'important').write_text('keep')
    assert cli('dummy-init', '--root', run).returncode != 0
    assert (run / 'important').read_text() == 'keep'


def test_resume_recovers_artifact_once(tmp_path):
    run = tmp_path / 'run'
    assert cli('dummy-init', '--root', run).returncode == 0
    assert cli('inspect-fastq', '--run', run).returncode == 0
    events = run / 'events.jsonl'
    events.write_text('')
    assert cli('resume', '--run', run).returncode == 0
    assert cli('resume', '--run', run).returncode == 0
    records = [json.loads(line) for line in events.read_text().splitlines()]
    assert sum(event['type'] == 'analysis_completed' for event in records) == 1


def test_report_requires_valid_evidence(tmp_path):
    run = tmp_path / 'run'
    assert cli('dummy-init', '--root', run).returncode == 0
    assert cli('inspect-fastq', '--run', run).returncode == 0
    report = {'claims': [{'text': 'Four reads', 'kind': 'observation',
        'status': 'supported', 'taxonomic_rank': None,
        'evidence': [{'artifact': '../outside', 'field': 'read_count'}],
        'limitations': ['synthetic']}]}
    result = subprocess.run(
        [sys.executable, '-m', 'discovery_agent.pilot', 'submit-report',
         '--run', str(run), '--json-stdin'], input=json.dumps(report),
        capture_output=True, text=True,
    )
    assert result.returncode != 0


def test_valid_report_and_resume_keeps_completion(tmp_path):
    run = tmp_path / 'run'
    assert cli('dummy-init', '--root', run).returncode == 0
    assert cli('inspect-fastq', '--run', run).returncode == 0
    evidence = [{'artifact': 'artifacts/fastq-summary.json', 'field': 'read_count'}]
    claims = [
        {'text': 'read_count: 4', 'kind': 'observation', 'status': 'supported',
         'taxonomic_rank': None, 'evidence': evidence, 'limitations': ['synthetic']},
        {'text': 'Organism identity is unresolved', 'kind': 'interpretation',
         'status': 'unresolved', 'taxonomic_rank': None, 'evidence': evidence,
         'limitations': ['No identification analysis']},
    ]
    result = subprocess.run(
        [sys.executable, '-m', 'discovery_agent.pilot', 'submit-report',
         '--run', str(run), '--json-stdin'], input=json.dumps({'claims': claims}),
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    assert cli('resume', '--run', run).returncode == 0
    assert json.loads((run / 'manifest.json').read_text())['status'] == 'complete'


def test_invalid_manifest_is_rejected(tmp_path):
    run = tmp_path / 'run'
    assert cli('dummy-init', '--root', run).returncode == 0
    path = run / 'manifest.json'
    manifest = json.loads(path.read_text())
    manifest['schema_version'] = 999
    path.write_text(json.dumps(manifest))
    assert cli('inspect-fastq', '--run', run).returncode != 0


def test_resume_rejects_corrupted_event_sequence(tmp_path):
    run = tmp_path / 'run'
    assert cli('dummy-init', '--root', run).returncode == 0
    assert cli('resume', '--run', run).returncode == 0
    path = run / 'events.jsonl'
    events = [json.loads(line) for line in path.read_text().splitlines()]
    events[0]['sequence'] = 99
    path.write_text(''.join(json.dumps(event) + '\n' for event in events))
    assert cli('resume', '--run', run).returncode != 0
