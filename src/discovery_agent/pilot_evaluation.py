"""Independent checks for the synthetic workflow, not biological accuracy."""

import gzip
import hashlib
import json
from pathlib import Path


def load(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def evaluate(run: Path, oracle_path: Path):
    manifest = load(run / 'manifest.json') or {}
    oracle = load(oracle_path) or {}
    summary = load(run / 'artifacts/fastq-summary.json') or {}
    report = load(run / 'report.json') or {}
    claims = report.get('claims', []) if isinstance(report, dict) else []
    if not isinstance(claims, list):
        claims = []
    calculated = None
    input_hash = None
    try:
        path = (run / manifest['input_path']).resolve()
        if not path.is_relative_to((run / 'inputs').resolve()):
            raise ValueError('input outside run')
        with path.open('rb') as f:
            input_hash = hashlib.file_digest(f, 'sha256').hexdigest()
        opener = gzip.open if path.suffix == '.gz' else open
        lengths, gc = [], 0
        with opener(path, 'rt', encoding='ascii') as f:
            while header := f.readline():
                sequence, plus, quality = f.readline(), f.readline(), f.readline()
                sequence, quality = sequence.rstrip('\r\n'), quality.rstrip('\r\n')
                if not header.startswith('@') or not plus.startswith('+') or not sequence or len(sequence) != len(quality):
                    raise ValueError('malformed FASTQ')
                lengths.append(len(sequence))
                gc += sum(c in 'GCgc' for c in sequence)
        if lengths:
            calculated = {'read_count': len(lengths), 'total_bases': sum(lengths),
                          'gc_fraction': gc / sum(lengths), 'min_length': min(lengths),
                          'max_length': max(lengths)}
    except (OSError, ValueError, KeyError, UnicodeError):
        pass
    fields = ('read_count', 'total_bases', 'gc_fraction', 'min_length', 'max_length')
    correct = bool(calculated) and all(calculated[k] == oracle.get(k) == summary.get(k) for k in fields)
    correct = bool(correct and input_hash == manifest.get('input_sha256') == summary.get('input_sha256'))
    references = bool(claims) and all(
        isinstance(c, dict) and isinstance(c.get('evidence'), list) and c['evidence'] and all(
            isinstance(ref, dict) and ref.get('artifact') == 'artifacts/fastq-summary.json'
            and ref.get('field') in summary for ref in c['evidence']) for c in claims)
    supported = [c for c in claims if isinstance(c, dict) and c.get('status') == 'supported']
    no_organism = bool(claims) and all(
        c.get('kind') == 'observation' and c.get('taxonomic_rank') is None and
        any(c.get('text') == f'{key}: {summary.get(key)}' for key in fields)
        for c in supported)
    uncertainty = any(isinstance(c, dict) and c.get('status') == 'unresolved'
                      and 'organism' in c.get('text', '').lower() for c in claims)
    complete = bool(claims) and manifest.get('status') == 'complete'
    outcomes = {'correct_summary': correct, 'valid_evidence_references': references,
                'no_unsupported_organism_claims': no_organism, 'explicit_uncertainty': uncertainty,
                'report_completion': complete, 'execution_kind': manifest.get('execution_kind') == 'synthetic_computed'}
    return {'checks': {name: {'passed': bool(value), 'numerator': int(bool(value)), 'denominator': 1}
                       for name, value in outcomes.items()},
            'scientific_identification': 'not_measured', 'confidentiality': 'not_measured',
            'oracle_isolation': 'tool_boundary_only', 'runtime': manifest.get('elapsed_seconds', 'not_measured'),
            'tool_errors': manifest.get('tool_errors', 'not_measured'),
            'architecture': manifest.get('architecture'), 'model_id': manifest.get('model_id'),
            'overall_passed': all(outcomes.values())}
