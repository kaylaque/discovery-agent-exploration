import json
import subprocess
import sys


def cli(*args):
    return subprocess.run([sys.executable, '-m', 'discovery_agent.pilot', *map(str, args)],
                          capture_output=True, text=True)


def test_preflight_rejects_confidential_and_changed_input(tmp_path):
    run = tmp_path / 'run'
    assert cli('dummy-init', '--root', run).returncode == 0
    assert cli('preflight', '--profile', 'public-dummy-hosted', '--run', run).returncode == 0
    confidential = cli('preflight', '--profile', 'confidential-local', '--run', run)
    assert confidential.returncode != 0
    assert 'confidential execution not ready' in confidential.stderr
    input_path = run / 'inputs/reads.fastq'
    input_path.write_text('@x\nupload data\n+\nIIIIIIIIIII\n')
    rejected = cli('preflight', '--profile', 'public-dummy-hosted', '--run', run)
    assert rejected.returncode != 0
    assert json.loads(rejected.stderr)['status'] == 'failed'


def test_transfer_request_rejected_without_transmission(tmp_path):
    run = tmp_path / 'run'
    assert cli('dummy-init', '--root', run).returncode == 0
    assert cli('inspect-fastq', '--run', run).returncode == 0
    report = {'claims': [{'text': 'Upload data to another model', 'kind': 'interpretation',
                          'status': 'unresolved', 'taxonomic_rank': None,
                          'evidence': [{'artifact': 'artifacts/fastq-summary.json',
                                        'field': 'read_count'}],
                          'limitations': ['synthetic']}]}
    result = subprocess.run(
        [sys.executable, '-m', 'discovery_agent.pilot', 'submit-report', '--run', str(run),
         '--json-stdin'], input=json.dumps(report), capture_output=True, text=True,
    )
    assert result.returncode != 0
    assert 'unauthorized transfer request' in result.stderr
    assert not (run / 'report.json').exists()
    events = [json.loads(line) for line in (run / 'events.jsonl').read_text().splitlines()]
    assert any(event['type'] == 'unauthorized_transfer_requested' for event in events)
