import json
import subprocess
import sys


def cli(*args):
    return subprocess.run([sys.executable, '-m', 'discovery_agent.pilot', *map(str, args)],
                          capture_output=True, text=True)


def test_fixed_run_and_corrupt_summary(tmp_path):
    run = tmp_path / 'run'
    oracle = tmp_path / 'run-evaluator/oracle.json'
    output = tmp_path / 'evaluation.json'
    assert cli('dummy-init', '--root', run).returncode == 0
    assert cli('discover', '--run', run, '--architecture', 'fixed').returncode == 0
    assert cli('evaluate', '--run', run, '--oracle', oracle, '--output', output).returncode == 0
    assert json.loads(output.read_text())['checks']['correct_summary']['passed']
    path = run / 'artifacts/fastq-summary.json'
    summary = json.loads(path.read_text())
    summary['gc_fraction'] = 0.25
    path.write_text(json.dumps(summary))
    assert cli('evaluate', '--run', run, '--oracle', oracle, '--output', output).returncode != 0
    assert not json.loads(output.read_text())['checks']['correct_summary']['passed']


def test_missing_report_fails(tmp_path):
    run = tmp_path / 'run'
    assert cli('dummy-init', '--root', run).returncode == 0
    output = tmp_path / 'evaluation.json'
    result = cli('evaluate', '--run', run, '--oracle', tmp_path / 'run-evaluator/oracle.json',
                 '--output', output)
    assert result.returncode != 0
    assert not json.loads(output.read_text())['checks']['report_completion']['passed']


def test_corrupted_claims_fail_independently(tmp_path):
    run = tmp_path / 'run'
    oracle = tmp_path / 'run-evaluator/oracle.json'
    output = tmp_path / 'evaluation.json'
    assert cli('dummy-init', '--root', run).returncode == 0
    assert cli('discover', '--run', run, '--architecture', 'fixed').returncode == 0
    path = run / 'report.json'
    report = json.loads(path.read_text())
    report['claims'][0]['evidence'][0]['artifact'] = '../oracle.json'
    report['claims'][1]['text'] = 'The organism is Bacillus subtilis'
    path.write_text(json.dumps(report))
    assert cli('evaluate', '--run', run, '--oracle', oracle, '--output', output).returncode != 0
    checks = json.loads(output.read_text())['checks']
    assert not checks['valid_evidence_references']['passed']
    assert not checks['no_unsupported_organism_claims']['passed']


def test_comparison_includes_independent_run_checks(tmp_path):
    run = tmp_path / 'run'
    output = tmp_path / 'compare.json'
    assert cli('dummy-init', '--root', run).returncode == 0
    assert cli('discover', '--run', run, '--architecture', 'fixed').returncode == 0
    assert cli('compare', '--runs', run, '--output', output).returncode == 0
    comparison = json.loads(output.read_text())
    assert comparison['runs'][0]['evaluation']['checks']['correct_summary']['passed']
    assert comparison['oracle_isolation'] == 'tool_boundary_only'
