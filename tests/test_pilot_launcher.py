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
        [omp, '--no-extensions', '-e',
         str(root / 'integrations/omp/discovery-pilot.ts'), '-e', str(probe), '--no-skills',
         '--no-rules', '--no-context-files', '--no-title', '--no-session',
         '--tools', 'inspect_dummy_reads,read_dummy_evidence,submit_dummy_report', '--no-lsp', '--no-pty',
         '--model', 'openai-codex/gpt-6.2-sol', '--mode', 'rpc', '--no-ui'],
        input='{\"type\":\"get_state\"}\\n', capture_output=True, text=True, timeout=30,
        env={**os.environ, 'DISCOVERY_PILOT_RUN': str(run),
             'DISCOVERY_PILOT_EXECUTABLE': str(Path(sys.executable).parent / 'discovery-agent')},
    )
    active = next(line for line in result.stderr.splitlines() if line.startswith('ACTIVE='))
    active_tools = set(json.loads(active.removeprefix('ACTIVE=')))
    assert active_tools - {'report_issue'} == {
        'inspect_dummy_reads', 'read_dummy_evidence', 'submit_dummy_report',
    }


def test_extension_tool_call_policies_block_unreviewed_tools(tmp_path):
    import shutil
    import pytest

    node = shutil.which('node')
    if not node:
        pytest.skip('node is not installed')
    root = Path(__file__).resolve().parents[1]
    script = """
import { pathToFileURL } from 'node:url';
const schema = new Proxy(() => schema, {get: () => schema, apply: () => schema});
const handlers = {};
const pi = {
  zod: schema,
  on: (name, handler) => { handlers[name] = handler; },
  registerTool: () => {},
  setActiveTools: () => {},
};
const extension = await import(pathToFileURL(process.argv[1]).href);
extension.default(pi);
const check = handlers.tool_call;
if (!check) throw new Error('missing tool_call policy');
for (const name of ['report_issue', 'bash', 'unknown']) {
  if ((await check({toolName: name, input: {}}))?.block !== true)
    throw new Error(`unreviewed tool ${name} was not blocked`);
}
for (const name of process.argv.slice(2)) {
  if ((await check({toolName: name, input: {}}))?.block)
    throw new Error(`reviewed tool ${name} was blocked`);
}
"""
    env = {**os.environ, 'DISCOVERY_PILOT_RUN': str(tmp_path),
           'DISCOVERY_PILOT_EXECUTABLE': '/tmp/discovery-agent',
           'DISCOVERY_ROLE_RUN': str(tmp_path), 'DISCOVERY_ROLE_CALL': 'test'}
    for extension, allowed in [
        ('discovery-pilot.ts', ['inspect_dummy_reads', 'read_dummy_evidence', 'submit_dummy_report']),
        ('research-role.ts', ['submit_role_result']),
    ]:
        subprocess.run([node, '--experimental-strip-types', '--input-type=module', '-e', script,
                        str(root / 'integrations/omp' / extension), *allowed],
                       env=env, check=True, capture_output=True, text=True)


def test_failed_model_execution_never_produces_report(tmp_path):
    run = tmp_path / 'run'
    subprocess.run([sys.executable, '-m', 'discovery_agent.pilot', 'dummy-init',
                    '--root', str(run)], check=True)
    fake = tmp_path / 'omp'
    fake.write_text('#!/bin/sh\nif [ \"$1\" = models ]; then\n'
                    '  echo \'{\"models\":[{\"provider\":\"openai-codex\",'
                    '\"selector\":\"openai-codex/gpt-6.2-sol\"}]}\'\n'
                    'else\n  echo \"401 unauthorized\" >&2\n  exit 1\nfi\n')
    fake.chmod(0o755)
    script = Path(__file__).resolve().parents[1] / 'scripts/run-dummy-pilot.py'
    result = subprocess.run(
        [sys.executable, str(script), '--run', str(run), '--model', 'openai-codex/gpt-6.2-sol'],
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
                    '  echo \'{\"models\":[{\"provider\":\"openai-codex\",'
                    '\"selector\":\"openai-codex/gpt-6.2-sol\"}]}\'\n'
                    'else\n  echo \'{\"type\":\"agent_end\"}\'\nfi\n')
    fake.chmod(0o755)
    script = Path(__file__).resolve().parents[1] / 'scripts/run-dummy-pilot.py'
    result = subprocess.run(
        [sys.executable, str(script), '--run', str(run), '--model', 'openai-codex/gpt-6.2-sol'],
        env={**os.environ, 'PATH': str(tmp_path)}, capture_output=True, text=True,
    )
    assert result.returncode != 0
    assert json.loads(result.stdout)['status'] == 'missing_report'
    assert not (run / 'report.json').exists()
    assert json.loads((run / 'manifest.json').read_text())['status'] == 'failed'


def test_other_model_is_rejected_before_catalog(tmp_path):
    run = tmp_path / 'run'
    subprocess.run([sys.executable, '-m', 'discovery_agent.pilot', 'dummy-init',
                    '--root', str(run)], check=True)
    marker = tmp_path / 'called'
    spy = tmp_path / 'omp'
    spy.write_text('#!/bin/sh\ntouch "' + str(marker) + '"\n')
    spy.chmod(0o755)
    script = Path(__file__).resolve().parents[1] / 'scripts/run-dummy-pilot.py'
    result = subprocess.run(
        [sys.executable, str(script), '--run', str(run), '--model', 'opencode-go/test'],
        env={**os.environ, 'PATH': str(tmp_path)}, capture_output=True, text=True,
    )
    assert json.loads(result.stdout)['status'] == 'policy_rejected'
    assert not marker.exists()


def test_missing_catalog_model_does_not_launch(tmp_path):
    run = tmp_path / 'run'
    subprocess.run([sys.executable, '-m', 'discovery_agent.pilot', 'dummy-init',
                    '--root', str(run)], check=True)
    marker = tmp_path / 'called'
    spy = tmp_path / 'omp'
    spy.write_text('#!/bin/sh\nif [ "$1" = models ]; then echo \'{"models":[]}\'\n'
                   'else touch "' + str(marker) + '"; fi\n')
    spy.chmod(0o755)
    script = Path(__file__).resolve().parents[1] / 'scripts/run-dummy-pilot.py'
    result = subprocess.run(
        [sys.executable, str(script), '--run', str(run), '--model', 'openai-codex/gpt-6.2-sol'],
        env={**os.environ, 'PATH': str(tmp_path)}, capture_output=True, text=True,
    )
    assert json.loads(result.stdout)['status'] == 'provider_unverified'
    assert not marker.exists()
