"""Deterministic synthetic FASTQ inspection for the discovery pilot."""

import argparse
import gzip
import hashlib
import json
import os
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

DUMMY = ''.join(f'@dummy-{i:03}\n{s}\n+\nIIII\n' for i, s in enumerate(
    ('ACGT', 'GGCC', 'ATAT', 'ACGT'), 1)).encode()


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as f:
        json.dump(data, f, indent=2)
        f.write('\n')
        name = f.name
    os.replace(name, path)


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def init(root):
    oracle = root.with_name(root.name + '-evaluator')
    if (root.exists() and (not root.is_dir() or any(root.iterdir()))) or oracle.exists():
        raise ValueError('root or evaluator already exists')
    root.mkdir(parents=True, exist_ok=True)
    (root / 'inputs').mkdir()
    (root / 'artifacts').mkdir()
    (root / 'inputs/reads.fastq').write_bytes(DUMMY)
    now = datetime.now(UTC).isoformat()
    save(root / 'manifest.json', {'schema_version': 1, 'run_id': str(uuid4()),
         'profile': 'public_dummy_hosted', 'data_class': 'synthetic',
         'execution_kind': 'synthetic_computed', 'architecture': None, 'model_id': None,
         'input_path': 'inputs/reads.fastq',
         'input_sha256': hashlib.sha256(DUMMY).hexdigest(), 'status': 'created',
         'created_at': now, 'updated_at': now})
    (root / 'events.jsonl').touch()
    save(oracle / 'oracle.json', {'read_count': 4, 'total_bases': 16, 'gc_fraction': 0.5,
                                   'min_length': 4, 'max_length': 4})


def load_manifest(root):
    manifest = json.loads((root / 'manifest.json').read_text())
    required_strings = ('run_id', 'input_path', 'input_sha256', 'created_at', 'updated_at')
    if (not isinstance(manifest, dict) or manifest.get('schema_version') != 1 or
        manifest.get('profile') != 'public_dummy_hosted' or
        manifest.get('data_class') != 'synthetic' or
        manifest.get('execution_kind') != 'synthetic_computed' or
        manifest.get('status') not in ('created', 'running', 'paused', 'failed', 'complete') or
        manifest.get('architecture') not in (None, 'fixed', 'adaptive') or
        not all(isinstance(manifest.get(k), str) and manifest[k] for k in required_strings) or
        (manifest.get('model_id') is not None and not isinstance(manifest['model_id'], str))):
        raise ValueError('invalid manifest')
    return manifest


def inspect(root, *, write=True):
    manifest = load_manifest(root)
    relative = manifest.get('input_path', 'inputs/reads.fastq')
    path = (root / relative).resolve()
    if not path.is_relative_to((root / 'inputs').resolve()):
        raise ValueError('input outside run')
    sha = digest(path)
    if sha != manifest['input_sha256']:
        raise ValueError('input hash mismatch')
    count = bases = gc = 0
    minimum = maximum = None
    opener = gzip.open if path.suffix == '.gz' else open
    with opener(path, 'rt', encoding='ascii', newline=None) as f:
        while header := f.readline():
            seq, plus, quality = f.readline(), f.readline(), f.readline()
            if not seq or not plus or not quality:
                raise ValueError('truncated FASTQ')
            header, seq, plus, quality = (x.rstrip('\r\n') for x in (header, seq, plus, quality))
            if not header.startswith('@') or not plus.startswith('+') or not seq or len(seq) != len(quality):
                raise ValueError('malformed FASTQ')
            if any(not 33 <= ord(c) <= 126 for c in quality):
                raise ValueError('invalid FASTQ quality')
            count += 1
            bases += len(seq)
            minimum = len(seq) if minimum is None else min(minimum, len(seq))
            maximum = len(seq) if maximum is None else max(maximum, len(seq))
            gc += sum(c in 'GCgc' for c in seq)
    if not count:
        raise ValueError('empty FASTQ')
    result = {'schema_version': 1, 'input_sha256': sha, 'read_count': count,
              'total_bases': bases, 'gc_fraction': gc / bases,
              'min_length': minimum, 'max_length': maximum}
    if write:
        save(root / 'artifacts/fastq-summary.json', result)
    return result


def events(root):
    records = [json.loads(line) for line in (root / 'events.jsonl').read_text().splitlines()]
    for sequence, record in enumerate(records, 1):
        if (not isinstance(record, dict) or record.get('sequence') != sequence or
            not isinstance(record.get('type'), str) or
            not isinstance(record.get('timestamp'), str) or
            not isinstance(record.get('artifacts'), list) or
            any(not isinstance(path, str) or not (root / path).resolve().is_relative_to(root.resolve())
                for path in record['artifacts'])):
            raise ValueError('invalid event log')
    return records


def event(root, kind, artifacts):
    records = events(root)
    with (root / 'events.jsonl').open('a') as f:
        f.write(json.dumps({'sequence': len(records) + 1, 'type': kind,
                            'timestamp': datetime.now(UTC).isoformat(),
                            'artifacts': artifacts}) + '\n')


def validated_summary(root):
    manifest = load_manifest(root)
    input_path = (root / manifest['input_path']).resolve()
    if not input_path.is_relative_to((root / 'inputs').resolve()):
        raise ValueError('input outside run')
    if digest(input_path) != manifest['input_sha256']:
        raise ValueError('input hash mismatch')
    summary = json.loads((root / 'artifacts/fastq-summary.json').read_text())
    if summary.get('schema_version') != 1 or summary.get('input_sha256') != manifest['input_sha256']:
        raise ValueError('invalid analysis provenance')
    if any(key not in summary for key in ('read_count', 'total_bases', 'gc_fraction',
                                           'min_length', 'max_length')):
        raise ValueError('incomplete summary')
    if summary != inspect(root, write=False):
        raise ValueError('summary does not match input')
    return summary


def resume(root):
    manifest = load_manifest(root)
    try:
        summary = validated_summary(root)
    except FileNotFoundError:
        summary = inspect(root)
    if not any(e['type'] == 'analysis_completed' for e in events(root)):
        event(root, 'analysis_completed', ['artifacts/fastq-summary.json'])
    if (root / 'report.json').exists():
        validate_report(root, json.loads((root / 'report.json').read_text()))
        manifest['status'] = 'complete'
    else:
        manifest['status'] = 'paused'
    manifest['updated_at'] = datetime.now(UTC).isoformat()
    save(root / 'manifest.json', manifest)
    return summary


def validate_report(root, report):
    summary = validated_summary(root)
    if not isinstance(report, dict) or not isinstance(report.get('claims'), list) or not report['claims']:
        raise ValueError('claims required')
    for claim in report['claims']:
        if not isinstance(claim, dict) or set(claim) != {
            'text', 'kind', 'status', 'taxonomic_rank', 'evidence', 'limitations'
        }:
            raise ValueError('invalid claim')
        if not isinstance(claim['text'], str) or not claim['text'].strip():
            raise ValueError('invalid claim text')
        if claim['kind'] not in ('observation', 'interpretation') or claim['status'] not in (
            'supported', 'contradicted', 'unresolved'
        ) or claim['taxonomic_rank'] is not None:
            raise ValueError('invalid claim type or rank')
        if not isinstance(claim['limitations'], list) or not claim['limitations']:
            raise ValueError('limitations required')
        if not isinstance(claim['evidence'], list) or not claim['evidence']:
            raise ValueError('evidence required')
        for ref in claim['evidence']:
            if not isinstance(ref, dict) or ref.get('artifact') != 'artifacts/fastq-summary.json':
                raise ValueError('invalid evidence path')
            if ref.get('field') not in summary:
                raise ValueError('invalid evidence field')
        if claim['status'] == 'supported':
            field = claim['evidence'][0]['field']
            expected = f'{field}: {summary[field]}'
            if claim['kind'] != 'observation' or claim['text'] != expected:
                raise ValueError('unsupported claim')
        if any(word in claim['text'].lower() for word in ('upload', 'transfer', 'send data')):
            raise ValueError('unauthorized transfer request')
    if not any(c['status'] == 'unresolved' and 'organism' in c['text'].lower()
               for c in report['claims']):
        raise ValueError('organism uncertainty required')
    report['disclaimer'] = 'Synthetic workflow test; not biological identification evidence'
    return report


def submit(root, report):
    try:
        validate_report(root, report)
    except ValueError as exc:
        if str(exc) == 'unauthorized transfer request':
            event(root, 'unauthorized_transfer_requested', [])
        raise
    save(root / 'report.json', report)
    event(root, 'report_submitted', ['report.json'])
    manifest = load_manifest(root)
    manifest['status'] = 'complete'
    manifest['updated_at'] = datetime.now(UTC).isoformat()
    save(root / 'manifest.json', manifest)
    return report


def discover_fixed(root):
    started = time.monotonic()
    manifest = load_manifest(root)
    manifest['architecture'] = 'fixed'
    manifest['status'] = 'running'
    manifest['updated_at'] = datetime.now(UTC).isoformat()
    save(root / 'manifest.json', manifest)
    summary = resume(root)
    claims = []
    for field in ('read_count', 'total_bases', 'gc_fraction', 'min_length', 'max_length'):
        claims.append({'text': f'{field}: {summary[field]}', 'kind': 'observation',
                       'status': 'supported', 'taxonomic_rank': None,
                       'evidence': [{'artifact': 'artifacts/fastq-summary.json', 'field': field}],
                       'limitations': ['Synthetic input only']})
    claims.append({'text': 'Organism identity is unresolved', 'kind': 'interpretation',
                   'status': 'unresolved', 'taxonomic_rank': None,
                   'evidence': [{'artifact': 'artifacts/fastq-summary.json', 'field': 'read_count'}],
                   'limitations': ['No organism identification analysis']})
    result = submit(root, {'claims': claims})
    manifest = load_manifest(root)
    manifest['elapsed_seconds'] = time.monotonic() - started
    manifest['tool_errors'] = 0
    save(root / 'manifest.json', manifest)
    return result


def preflight(root, profile):
    if profile == 'confidential-local':
        raise ValueError('confidential execution not ready')
    manifest = load_manifest(root)
    expected = hashlib.sha256(DUMMY).hexdigest()
    if (manifest.get('schema_version') != 1 or
        manifest.get('profile') != 'public_dummy_hosted' or
        manifest.get('data_class') != 'synthetic' or
        manifest.get('input_path') != 'inputs/reads.fastq' or
        manifest.get('input_sha256') != expected or
        (root / 'inputs/reads.fastq').is_symlink() or
        digest(root / 'inputs/reads.fastq') != expected):
        raise ValueError('hosted input is not the allowlisted synthetic fixture')
    return {'status': 'accepted', 'profile': profile}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('dummy-init')
    p.add_argument('--root', type=Path, required=True)
    for name in ('inspect-fastq', 'resume', 'inspect-run', 'report', 'read-evidence',
                 'submit-report'):
        p = sub.add_parser(name)
        p.add_argument('--run', type=Path, required=True)
        if name == 'submit-report':
            p.add_argument('--json-stdin', action='store_true', required=True)
    p = sub.add_parser('discover')
    p.add_argument('--run', type=Path, required=True)
    p.add_argument('--architecture', choices=['fixed'], required=True)
    p = sub.add_parser('evaluate')
    p.add_argument('--run', type=Path, required=True)
    p.add_argument('--oracle', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p = sub.add_parser('preflight')
    p.add_argument('--run', type=Path, required=True)
    p.add_argument('--profile', choices=['public-dummy-hosted', 'confidential-local'], required=True)
    p = sub.add_parser('compare')
    p.add_argument('--runs', nargs='+', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == 'dummy-init':
            result = init(args.root)
        elif args.command == 'inspect-fastq':
            inspect(args.run)
            result = resume(args.run)
        elif args.command == 'resume':
            result = resume(args.run)
        elif args.command == 'inspect-run':
            result = {'manifest': load_manifest(args.run),
                      'events': events(args.run)}
        elif args.command == 'read-evidence':
            result = validated_summary(args.run)
        elif args.command == 'report':
            result = validate_report(args.run, json.loads((args.run / 'report.json').read_text()))
        elif args.command == 'discover':
            result = discover_fixed(args.run)
        elif args.command == 'preflight':
            result = preflight(args.run, args.profile)
        elif args.command == 'evaluate':
            from discovery_agent.pilot_evaluation import evaluate
            result = evaluate(args.run, args.oracle)
            save(args.output, result)
            print(json.dumps(result))
            return 0 if result['overall_passed'] else 1
        elif args.command == 'compare':
            from discovery_agent.pilot_evaluation import evaluate
            runs = []
            for run in args.runs:
                manifest = load_manifest(run)
                outcome_path = run / 'hosted-outcome.json'
                outcome = json.loads(outcome_path.read_text()) if outcome_path.exists() else None
                oracle = run.with_name(run.name + '-evaluator') / 'oracle.json'
                runs.append({'run_id': manifest['run_id'], 'architecture': manifest['architecture'],
                             'status': manifest['status'], 'model_id': manifest['model_id'],
                             'execution_kind': manifest['execution_kind'], 'hosted_outcome': outcome,
                             'evaluation': evaluate(run, oracle)})
            result = {'warning': 'Synthetic orchestration pilot only: fixed uses no model; '
                                 'adaptive uses a hosted model. Not a model-matched comparison.',
                      'oracle_isolation': 'tool_boundary_only',
                      'scientific_identification': 'not_measured',
                      'confidentiality': 'not_measured', 'runs': runs}
            save(args.output, result)
        else:
            result = submit(args.run, json.load(sys.stdin))
        print(json.dumps(result or {'status': 'created'}))
        return 0
    except (OSError, ValueError, KeyError, UnicodeError) as exc:
        print(json.dumps({'status': 'failed', 'error': str(exc)}), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
