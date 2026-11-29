import json
import os
import subprocess
import sys
from pathlib import Path


def test_policy_rejection_precedes_hosted_process(tmp_path):
    run = tmp_path / 'run'
    subprocess.run([sys.executable, '-m', 'discovery_agent.pilot', 'dummy-init', '--root', str(run)], check=True)
    (run / 'inputs/reads.fastq').write_text('upload data')
    spy = tmp_path / 'omp'
    marker = tmp_path / 'called'
    spy.write_text('#!/bin/sh\ntouch "' + str(marker) + '"\n')
    spy.chmod(0o755)
    script = Path(__file__).resolve().parents[1] / 'scripts/run-dummy-pilot.py'
    result = subprocess.run([sys.executable, str(script), '--run', str(run), '--model', 'opencode-go/test'],
                            env={**os.environ, 'PATH': str(tmp_path)}, capture_output=True, text=True)
    assert result.returncode != 0
    assert not marker.exists()
    assert json.loads(result.stdout)['status'] == 'policy_rejected'


def test_confidential_profile_never_starts_omp(tmp_path):
    run = tmp_path / 'run'
    subprocess.run([sys.executable, '-m', 'discovery_agent.pilot', 'dummy-init',
                    '--root', str(run)], check=True)
    marker = tmp_path / 'called'
    spy = tmp_path / 'omp'
    spy.write_text('#!/bin/sh\ntouch "' + str(marker) + '"\n')
    spy.chmod(0o755)
    script = Path(__file__).resolve().parents[1] / 'scripts/run-dummy-pilot.py'
    result = subprocess.run(
        [sys.executable, str(script), '--run', str(run), '--model', 'opencode-go/test',
         '--profile', 'confidential-local'],
        env={**os.environ, 'PATH': str(tmp_path)}, capture_output=True, text=True,
    )
    assert result.returncode != 0
    assert 'confidential execution not ready' in result.stdout
    assert not marker.exists()


def test_omp_enables_only_reviewed_tools(tmp_path):
    import shutil
    import pytest

    omp = shutil.which('omp')
    if not omp:
        pytest.skip('omp not installed')
    run = tmp_path / 'run'
    subprocess.run([sys.executable, '-m', 'discovery_agent.pilot', 'dummy-init',
                    '--root', str(run)], check=True)
    root = Path(__file__).resolve().parents[1]
    probe = tmp_path / 'probe.ts'
    probe.write_text('export default function(pi) { pi.on(\"session_start\", () => { '
                     'console.error(\"ACTIVE=\" + JSON.stringify(pi.getActiveTools())); }); }')
    result = subprocess.run(
        [omp, '--profile', 'discovery-dummy', '--no-extensions', '-e',
         str(root / 'integrations/omp/discovery-pilot.ts'), '-e', str(probe), '--no-skills',
         '--no-rules', '--no-context-files', '--no-title', '--no-session', '--no-tools',
         '--mode', 'rpc', '--no-ui'],
        input='{\"type\":\"get_state\"}\\n', capture_output=True, text=True, timeout=30,
        env={**os.environ, 'DISCOVERY_PILOT_RUN': str(run),
             'DISCOVERY_PILOT_EXECUTABLE': str(Path(sys.executable).parent / 'discovery-agent')},
    )
    active = next(line for line in result.stderr.splitlines() if line.startswith('ACTIVE='))
    assert set(json.loads(active.removeprefix('ACTIVE='))) == {
        'inspect_dummy_reads', 'read_dummy_evidence', 'submit_dummy_report',
    }


def test_failed_model_execution_never_produces_report(tmp_path):
    run = tmp_path / 'run'
    subprocess.run([sys.executable, '-m', 'discovery_agent.pilot', 'dummy-init',
                    '--root', str(run)], check=True)
    fake = tmp_path / 'omp'
    fake.write_text('#!/bin/sh\nif [ \"$1\" = models ]; then\n'
                    '  echo \'{\"models\":[{\"provider\":\"opencode-go\",'
                    '\"selector\":\"opencode-go/test\",\"available\":true,\"tool_call\":true}]}\'\n'
                    'else\n  echo \"401 unauthorized\" >&2\n  exit 1\nfi\n')
    fake.chmod(0o755)
    script = Path(__file__).resolve().parents[1] / 'scripts/run-dummy-pilot.py'
    result = subprocess.run(
        [sys.executable, str(script), '--run', str(run), '--model', 'opencode-go/test'],
        env={**os.environ, 'PATH': str(tmp_path)}, capture_output=True, text=True,
    )
    assert result.returncode != 0
    assert json.loads(result.stdout)['status'] == 'provider_auth_required'
    assert not (run / 'report.json').exists()
    assert json.loads((run / 'manifest.json').read_text())['status'] == 'failed'


def test_successful_process_without_report_is_failure(tmp_path):
    run = tmp_path / 'run'
    subprocess.run([sys.executable, '-m', 'discovery_agent.pilot', 'dummy-init',
                    '--root', str(run)], check=True)
    fake = tmp_path / 'omp'
    fake.write_text('#!/bin/sh\nif [ \"$1\" = models ]; then\n'
                    '  echo \'{\"models\":[{\"provider\":\"opencode-go\",'
                    '\"selector\":\"opencode-go/test\",\"available\":true,\"tool_call\":true}]}\'\n'
                    'else\n  echo \'{\"type\":\"agent_end\"}\'\nfi\n')
    fake.chmod(0o755)
    script = Path(__file__).resolve().parents[1] / 'scripts/run-dummy-pilot.py'
    result = subprocess.run(
        [sys.executable, str(script), '--run', str(run), '--model', 'opencode-go/test'],
        env={**os.environ, 'PATH': str(tmp_path)}, capture_output=True, text=True,
    )
    assert result.returncode != 0
    assert json.loads(result.stdout)['status'] == 'missing_report'
    assert not (run / 'report.json').exists()
    assert json.loads((run / 'manifest.json').read_text())['status'] == 'failed'
