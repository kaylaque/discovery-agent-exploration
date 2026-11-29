"""Fail-closed diagnostics for the public/local discovery deployment."""

import argparse
import json
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def readiness(model_url, database):
    checks = {}
    for tool in ('kraken2', 'minimap2', 'samtools'):
        executable = shutil.which(tool)
        checks[tool] = {'status': 'available' if executable else 'failed', 'path': executable}
    required = ('hash.k2d', 'opts.k2d', 'taxo.k2d')
    missing = [name for name in required if not (database / name).is_file()]
    checks['database'] = {'status': 'failed' if missing else 'not_verified',
                          'missing_files': missing,
                          'reason': 'Database coverage and provenance are not established.'}
    try:
        url = urllib.parse.urlsplit(model_url)
        if (url.scheme != 'http' or url.hostname not in ('127.0.0.1', '::1') or
            url.username or url.password or url.query or url.fragment):
            raise ValueError('endpoint must be an explicit loopback HTTP address')
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        with opener.open(model_url.rstrip('/') + '/models', timeout=2) as response:
            data = json.load(response)
        models = data.get('data') if isinstance(data, dict) else None
        if not isinstance(models, list) or not models:
            raise ValueError('endpoint returned no models')
        checks['model_endpoint'] = {'status': 'available', 'model_count': len(models)}
    except (ValueError, OSError, urllib.error.URLError):
        checks['model_endpoint'] = {'status': 'failed', 'reason': 'local endpoint unavailable or invalid'}
    docker = shutil.which('docker')
    daemon = False
    if docker:
        try:
            result = subprocess.run([docker, 'info', '--format', '{{.ServerVersion}}'],
                                    capture_output=True, text=True, timeout=5)
            daemon = result.returncode == 0 and bool(result.stdout.strip()) and not result.stderr.strip()
        except (OSError, subprocess.TimeoutExpired):
            pass
    checks['containment'] = {'status': 'not_verified', 'docker_daemon_available': daemon,
                             'reason': 'No enforced sandbox and negative isolation tests configured.'}
    return {'ready': False, 'status': 'confidential execution not ready', 'checks': checks}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model-url', required=True, help='Loopback OpenAI-compatible API base URL')
    parser.add_argument('--database', required=True, type=Path)
    args = parser.parse_args()
    result = readiness(args.model_url, args.database)
    print(json.dumps(result))
    return 0 if result['ready'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
