import json
import subprocess
import sys


def test_readiness_fails_closed_for_remote_model_and_missing_database(tmp_path):
    result = subprocess.run(
        [sys.executable, '-m', 'discovery_agent.public_readiness',
         '--model-url', 'https://example.com/v1', '--database', str(tmp_path / 'missing')],
        text=True, capture_output=True,
    )
    assert result.returncode != 0
    data = json.loads(result.stdout)
    assert data['ready'] is False
    assert data['checks']['model_endpoint']['status'] == 'failed'
    assert data['checks']['database']['status'] == 'failed'
    assert data['checks']['containment']['status'] == 'not_verified'


def test_docker_error_with_zero_exit_is_not_a_running_daemon(tmp_path):
    import os

    docker = tmp_path / 'docker'
    docker.write_text('#!/bin/sh\necho \"Cannot connect to daemon\" >&2\nexit 0\n')
    docker.chmod(0o755)
    result = subprocess.run(
        [sys.executable, '-m', 'discovery_agent.public_readiness',
         '--model-url', 'http://127.0.0.1:1/v1', '--database', str(tmp_path)],
        env={**os.environ, 'PATH': str(tmp_path)}, text=True, capture_output=True,
    )
    assert json.loads(result.stdout)['checks']['containment']['docker_daemon_available'] is False
