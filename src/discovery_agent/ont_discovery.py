"""Public ONT analysis using an admitted source, local bioinformatics and hosted inference.

The hosted model receives only bounded analysis summaries and has no enabled tools.
This is not an OS isolation boundary and is not suitable for confidential data.
"""

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

from discovery_agent.public_data import sample

SOURCE_SIZE = 14990469480
SOURCE_MD5 = '65cb805c21cd478d94e9d7f4c83fa01d'
SOURCE_READS = 3491390
SOURCE_BASES = 14382711098
MODEL = 'openai-codex/gpt-6.2-sol'


def digest(path):
    sha256 = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            sha256.update(block)
    return sha256.hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')


def separate(*paths):
    resolved = [Path(p).resolve() for p in paths]
    for i, path in enumerate(resolved):
        for other in resolved[i + 1:]:
            if path == other or path in other.parents or other in path.parents:
                raise ValueError('source, database, reference, run and evaluator paths must be separate')


def command(args, output, timeout, log):
    start = time.monotonic()
    event = {'command': [str(a) for a in args], 'status': 'started'}
    log.append(event)
    try:
        with output.open('wb') as stream:
            proc = subprocess.run(args, stdout=stream, stderr=subprocess.PIPE, timeout=timeout,
                                  check=False)
        event.update(status='complete' if proc.returncode == 0 else 'failed',
                     returncode=proc.returncode,
                     stderr=proc.stderr.decode('utf-8', errors='replace')[-16000:])
        if proc.returncode:
            raise RuntimeError(f'{args[0]} exited {proc.returncode}')
    except (OSError, subprocess.TimeoutExpired) as exc:
        event.update(status='failed', error=f'{type(exc).__name__}: {exc}')
        raise
    finally:
        event['wall_seconds'] = time.monotonic() - start


def paf_summary(path):
    """Summarize alignment records, target breadth, and observed multimapping.

    Minimap2's output limit means unreported alignments may exist. Identity is
    matching bases divided by alignment-block length, not a per-base consensus.
    """
    totals = Counter()
    targets = {}
    query_targets = {}
    query_intervals = {}
    with path.open(encoding='utf-8') as stream:
        for line in stream:
            fields = line.rstrip('\n').split('\t')
            if len(fields) < 12:
                raise ValueError('invalid minimap2 PAF record')
            query, target = fields[0], fields[5]
            query_length, query_start, query_end = map(int, fields[1:4])
            target_length, start, end = map(int, fields[6:9])
            matches, length = int(fields[9]), int(fields[10])
            if (query_length <= 0 or not 0 <= query_start < query_end <= query_length or
                    target_length <= 0 or not 0 <= start < end <= target_length or length <= 0
                    or matches < 0 or matches > length):
                raise ValueError('invalid minimap2 alignment counts or coordinates')
            entry = targets.setdefault(target, {'length': target_length, 'intervals': [],
                                                'matches': 0, 'blocks': 0, 'records': 0})
            if entry['length'] != target_length:
                raise ValueError('inconsistent target length')
            entry['intervals'].append((start, end))
            entry['matches'] += matches
            entry['blocks'] += length
            entry['records'] += 1
            query_targets.setdefault(query, set()).add(target)
            q = query_intervals.setdefault(query, {'length': query_length, 'intervals': [],
                                                   'matches': 0, 'blocks': 0})
            if q['length'] != query_length:
                raise ValueError('inconsistent query length')
            q['intervals'].append((query_start, query_end))
            q['matches'] += matches
            q['blocks'] += length
            totals['alignments'] += 1
            totals['matching_bases'] += matches
            totals['alignment_block_bases'] += length
    multi = Counter()
    for names in query_targets.values():
        if len(names) > 1:
            multi.update(names)
    per_target = {}
    for name, entry in targets.items():
        intervals = sorted(entry['intervals'])
        covered = 0
        start, end = intervals[0]
        for left, right in intervals[1:]:
            if left > end:
                covered += end - start
                start, end = left, right
            else:
                end = max(end, right)
        covered += end - start
        per_target[name] = {
            'length': entry['length'], 'alignment_records': entry['records'],
            'aligned_target_bases': sum(b - a for a, b in intervals),
            'covered_target_bases': covered, 'breadth': covered / entry['length'],
            'mean_alignment_depth': sum(b - a for a, b in intervals) / entry['length'],
            'matching_bases': entry['matches'], 'alignment_block_bases': entry['blocks'],
            'alignment_identity': entry['matches'] / entry['blocks'],
            'observed_multimapping_queries': multi[name],
        }
    queries = {}
    for name, entry in query_intervals.items():
        intervals = sorted(entry['intervals'])
        start, end = intervals[0]
        covered = 0
        for left, right in intervals[1:]:
            if left > end:
                covered += end - start
                start, end = left, right
            else:
                end = max(end, right)
        covered += end - start
        queries[name] = {'length': entry['length'], 'covered_query_bases': covered,
                         'aligned_fraction': covered / entry['length'],
                         'alignment_identity': entry['matches'] / entry['blocks'],
                         'targets': sorted(query_targets[name])}
    return {'alignment_records': totals['alignments'],
            'matching_bases': totals['matching_bases'],
            'alignment_block_bases': totals['alignment_block_bases'],
            'mapped_queries': len(query_targets),
            'observed_multimapping_queries': sum(len(v) > 1 for v in query_targets.values()),
            'targets': per_target,
            'queries': queries,
            'note': ('Alignment records include secondary mappings; counts are not organism '
                     'abundances. Multimapping is limited to alignments minimap2 reported.')}


def run(source, database, reference, manifest_path, run_dir, evaluator_dir, reads=100000,
        seed=3152364, threads=4, timeout=3600, model=MODEL, assemble=False):
    source, database, reference = (Path(p).resolve(strict=True) for p in
                                   (source, database, reference))
    manifest_path = Path(manifest_path).resolve(strict=True)
    run_dir, evaluator_dir = Path(run_dir).resolve(), Path(evaluator_dir).resolve()
    separate(source, database, reference, manifest_path, run_dir, evaluator_dir)
    if threads < 1 or timeout < 1 or reads < 1:
        raise ValueError('reads, threads and timeout must be positive')
    if run_dir.exists() or evaluator_dir.exists():
        raise ValueError('run and evaluator directories must not already exist')
    for name in ('kraken2', 'minimap2', 'omp'):
        if not shutil.which(name):
            raise ValueError(f'required executable unavailable: {name}')
    if not database.is_dir() or any(not (database / f).is_file() for f in
                                    ('hash.k2d', 'opts.k2d', 'taxo.k2d')):
        raise ValueError('incomplete Kraken2 database')
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    required = ('database_provenance', 'taxonomy_release', 'database_license',
                'fungal_coverage', 'reference_provenance', 'reference_license')
    if not isinstance(manifest, dict) or any(not isinstance(manifest.get(key), str) or
                                            not manifest[key].strip() for key in required):
        raise ValueError('database and reference provenance, licenses and fungal coverage required')
    if manifest.get('broad_non_mock_database') is not True or \
            manifest.get('broad_non_mock_reference') is not True:
        raise ValueError('broad non-mock database and reference attestations required')
    target_taxonomy = manifest.get('reference_target_taxonomy', {})
    if not isinstance(target_taxonomy, dict) or any(
            not isinstance(k, str) or not k or not isinstance(v, str) or not v or len(v) > 300
            for k, v in target_taxonomy.items()):
        raise ValueError('reference_target_taxonomy must map reference IDs to taxon labels')
    database_hashes = {f: digest(database / f) for f in ('hash.k2d', 'opts.k2d', 'taxo.k2d')}
    reference_hash = digest(reference)
    if (manifest.get('database_sha256') != database_hashes or
            manifest.get('reference_sha256') != reference_hash):
        raise ValueError('database or reference checksum mismatch')
    if not reference.is_file():
        raise ValueError('alignment reference must be a file')
    run_dir.mkdir(parents=True)
    evaluator_dir.mkdir(parents=True)
    trace = {'schema_version': 1, 'status': 'running', 'inference': 'hosted',
             'model': model, 'thinking': 'low', 'isolation': 'tool restrictions only; not OS isolation',
             'commands': [], 'token_usage': None, 'peak_memory_bytes': None,
             'reference_admission': 'operator attestation; coverage not independently verified'}
    trace_path = run_dir / 'trace.json'
    try:
        sample_path = run_dir / 'sample.fastq.gz'
        admitted = sample(source, SOURCE_MD5, SOURCE_SIZE, reads, seed, sample_path,
                          evaluator_dir / 'sample-provenance.json')
        if (admitted['source_reads'], admitted['source_bases']) != (SOURCE_READS, SOURCE_BASES):
            sample_path.unlink()
            raise ValueError('source FASTQ counts do not match published metadata')
        trace['sample'] = {key: admitted[key] for key in
                           ('sample_reads', 'sample_bases', 'sample_sha256')}
        trace['reference_sha256'] = reference_hash
        trace['database_files_sha256'] = database_hashes
        trace['manifest_sha256'] = digest(manifest_path)
        report = run_dir / 'kraken-report.tsv'
        command(['kraken2', '--db', str(database), '--threads', str(threads), '--gzip-compressed',
                 '--report', str(report), '--output', str(run_dir / 'kraken-reads.tsv'),
                 str(sample_path)], run_dir / 'kraken-stdout.txt', timeout, trace['commands'])
        paf = run_dir / 'alignments.paf'
        command(['minimap2', '-x', 'map-ont', '-t', str(threads), str(reference), str(sample_path)],
                paf, timeout, trace['commands'])
        summary = paf_summary(paf)
        for name, target in summary['targets'].items():
            target['taxonomy_label'] = target_taxonomy.get(name)
        summary['taxonomy_note'] = ('Reference target labels are operator-supplied, not '
                                    'independently verified; missing labels are unknown.')
        write_json(run_dir / 'alignment-summary.json', summary)
        assembly = {'status': 'not_attempted', 'reason': 'assembly not requested'}
        if assemble:
            if not shutil.which('flye'):
                assembly = {'status': 'failed', 'reason': 'flye unavailable'}
            else:
                try:
                    command(['flye', '--nano-raw', str(sample_path), '--meta', '--threads',
                             str(threads), '--out-dir', str(run_dir / 'flye')],
                            run_dir / 'flye-stdout.txt', timeout, trace['commands'])
                    assembly_path = run_dir / 'flye' / 'assembly.fasta'
                    if not assembly_path.is_file() or not assembly_path.stat().st_size:
                        raise ValueError('flye did not produce a nonempty assembly.fasta')
                    shutil.copyfile(assembly_path, run_dir / 'assembly.fasta')
                    assembly = {'status': 'produced', 'artifact': 'assembly.fasta',
                                'note': 'Contigs are unvalidated; completeness is not measured.'}
                except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
                    assembly = {'status': 'failed', 'reason': f'{type(exc).__name__}: {exc}'}
        trace['assembly'] = assembly
        ranked_targets = sorted(summary['targets'].items(),
                                key=lambda item: item[1]['alignment_records'], reverse=True)
        prompt_summary = {key: value for key, value in summary.items()
                          if key not in ('targets', 'queries')}
        prompt_summary.update(targets=dict(ranked_targets[:50]), target_count=len(ranked_targets),
                              targets_shown=min(50, len(ranked_targets)))
        # Limit the data sent to the provider; source identifiers and evaluator artifacts stay local.
        kraken = report.read_text(encoding='utf-8')
        if len(kraken) > 100000:
            raise ValueError('Kraken report exceeds hosted prompt limit')
        prompt = ('Analyze a public Oxford Nanopore single-end WGS sample. Answer what organisms '
                  'may be present, supporting evidence, ambiguity, possible genome components and '
                  'next steps. Separate observations from interpretations. Do not assert presence '
                  'without evidence. Kraken counts and mapping records are not independent '
                  'confirmation without suitable reference specificity; assess per-target breadth, '
                  'depth, identity, and observed multimapping, including close alternatives. '
                  'A contig is not necessarily a recovered genome; no completeness was measured. '
                  'Return JSON with keys report (string) and claims (list of objects with name, rank, '
                  'status, evidence and limitations). Status is tentative or asserted; cite only '
                  'kraken-report.tsv and alignment-summary.json. Only the top 50 PAF targets are shown.\n'
                  + 'Assembly status:\n' + json.dumps(assembly)
                  + '\nKraken report:\n' + kraken
                  + '\nAlignment summary:\n' + json.dumps(prompt_summary))
        if len(prompt.encode('utf-8')) > 120000:
            raise ValueError('hosted prompt exceeds byte limit')
        model_output = run_dir / 'model-output.txt'
        command(['omp', '--model', model, '--thinking', 'low', '--no-tools', '--no-extensions',
                 '--no-skills', '--no-rules', '--no-context-files', '--no-session', '--no-title',
                 '--max-time', '180s', '--max-cost', '1', '-p', prompt], model_output, 180,
                trace['commands'])
        result = json.loads(model_output.read_text(encoding='utf-8'))
        if (not isinstance(result, dict) or not isinstance(result.get('report'), str) or
                not isinstance(result.get('claims'), list)):
            raise ValueError('invalid model report')
        for claim in result['claims']:
            if (not isinstance(claim, dict) or claim.get('status') not in ('asserted', 'tentative')
                    or claim.get('rank') not in ('species', 'genus', 'other')
                    or not isinstance(claim.get('name'), str) or not claim['name'].strip()
                    or not isinstance(claim.get('limitations'), str)
                    or not isinstance(claim.get('evidence'), list) or not claim['evidence']
                    or any(item not in ('kraken-report.tsv', 'alignment-summary.json')
                           for item in claim['evidence'])):
                raise ValueError('invalid claim or evidence citation')
        write_json(run_dir / 'report.json', result)
        trace['status'] = 'complete'
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        trace.update(status='failed', error=f'{type(exc).__name__}: {exc}')
        raise
    finally:
        write_json(trace_path, trace)
        artifacts = {p.name: digest(p) for p in run_dir.iterdir() if p.is_file()}
        write_json(run_dir / 'freeze.json', {'schema_version': 1, 'sha256': artifacts})
    return trace


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True, type=Path)
    parser.add_argument('--database', required=True, type=Path)
    parser.add_argument('--reference', required=True, type=Path)
    parser.add_argument('--manifest', required=True, type=Path)
    parser.add_argument('--run', required=True, type=Path)
    parser.add_argument('--evaluator', required=True, type=Path)
    parser.add_argument('--reads', type=int, default=100000)
    parser.add_argument('--seed', type=int, default=3152364)
    parser.add_argument('--threads', type=int, default=4)
    parser.add_argument('--timeout', type=int, default=3600)
    parser.add_argument('--model', default=MODEL)
    parser.add_argument('--assemble', action='store_true', help='Attempt metagenome assembly with flye')
    args = parser.parse_args(argv)
    try:
        result = run(args.source, args.database, args.reference, args.manifest, args.run,
                     args.evaluator, args.reads, args.seed, args.threads, args.timeout,
                     args.model, args.assemble)
        print(json.dumps({'status': result['status'], 'run': str(args.run)}))
        return 0
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        print(f'{type(exc).__name__}: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
