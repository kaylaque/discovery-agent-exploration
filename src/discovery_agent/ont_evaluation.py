"""Evaluate frozen ONT artifacts without exposing evaluator inputs to discovery.

Taxonomy, hybrid decisions and scientific judgments are evaluator-supplied. Optional
reference-derived mapping is not known read origin or a completeness measurement.
"""

import argparse
import gzip
import json
import shutil
import subprocess
import sys
from pathlib import Path

from discovery_agent.ont_discovery import command, digest, paf_summary, separate, write_json
from discovery_agent.public_data import file_hashes

AUTHOR_REFERENCE_SIZE = 71433493
AUTHOR_REFERENCE_MD5 = 'e7b60972c37869e0e91513a06bdf9d33'


def frozen_report(run_dir):
    freeze = json.loads((run_dir / 'freeze.json').read_text(encoding='utf-8'))
    hashes = freeze.get('sha256')
    if not isinstance(hashes, dict) or not {'trace.json', 'report.json'} <= hashes.keys():
        raise ValueError('missing frozen discovery artifacts')
    for name, expected in hashes.items():
        if not isinstance(name, str) or Path(name).name != name:
            raise ValueError('invalid frozen artifact path')
        path = run_dir / name
        if path.is_symlink() or not path.is_file() or digest(path) != expected:
            raise ValueError(f'frozen artifact changed: {name}')
    trace = json.loads((run_dir / 'trace.json').read_text(encoding='utf-8'))
    if trace.get('status') != 'complete':
        raise ValueError('discovery did not complete')
    return hashes, trace, json.loads((run_dir / 'report.json').read_text(encoding='utf-8'))


def taxonomy(truth):
    if not isinstance(truth, dict) or not {'genus', 'species'} <= truth.keys():
        raise ValueError('truth must contain genus and species name-to-alias mappings')
    aliases = {}
    for rank in ('genus', 'species'):
        entries = truth[rank]
        if not isinstance(entries, dict) or not entries:
            raise ValueError(f'{rank} truth must be a nonempty mapping')
        aliases[rank] = {}
        for canonical, names in entries.items():
            if (not isinstance(canonical, str) or not canonical.strip() or
                    not isinstance(names, list) or any(not isinstance(n, str) or not n.strip()
                                                       for n in names)):
                raise ValueError('invalid taxonomy names')
            for name in [canonical, *names]:
                key = name.strip().casefold()
                if key in aliases[rank] and aliases[rank][key] != canonical:
                    raise ValueError('ambiguous taxonomy alias')
                aliases[rank][key] = canonical
    species_genus = truth.get('species_genus', {})
    if not isinstance(species_genus, dict):
        raise ValueError('species_genus must map species names to genus names')
    genus_map = {}
    for species, genus in species_genus.items():
        if (not isinstance(species, str) or not species.strip() or
                not isinstance(genus, str) or not genus.strip()):
            raise ValueError('invalid species_genus mapping')
        canonical_species = aliases['species'].get(species.strip().casefold(), species.strip().casefold())
        canonical_genus = aliases['genus'].get(genus.strip().casefold(), genus.strip().casefold())
        if canonical_species in genus_map and genus_map[canonical_species] != canonical_genus:
            raise ValueError('conflicting species_genus mapping')
        genus_map[canonical_species] = canonical_genus
    hybrids = truth.get('hybrids', {})
    if not isinstance(hybrids, dict):
        raise ValueError('hybrids must map a hybrid name to parental names')
    for hybrid, parents in hybrids.items():
        if (hybrid not in truth['species'] or not isinstance(parents, list) or not parents or
                any(not isinstance(p, str) or not p.strip() for p in parents)):
            raise ValueError('invalid hybrid definition')
        if any(aliases['species'].get(p.strip().casefold()) == hybrid for p in parents):
            raise ValueError('hybrid parent cannot be an alias for the hybrid')
    return aliases, genus_map, hybrids


def score_claims(report, truth):
    aliases, genus_map, hybrids = taxonomy(truth)
    asserted = {'genus': set(), 'species': set()}
    tentative = {'genus': set(), 'species': set()}
    unresolved = set()
    hybrid_cases = []
    for claim in report['claims']:
        rank = claim['rank']
        if rank not in asserted:
            continue
        key = claim['name'].strip().casefold()
        name = aliases[rank].get(key, key)
        bucket = asserted if claim['status'] == 'asserted' else tentative
        bucket[rank].add(name)
        if rank == 'species':
            if name in genus_map:
                bucket['genus'].add(genus_map[name])
            elif claim['status'] == 'asserted':
                unresolved.add(claim['name'])
            for hybrid, parents in hybrids.items():
                if key in {parent.strip().casefold() for parent in parents}:
                    hybrid_cases.append({'claim': claim['name'], 'hybrid': hybrid,
                                         'status': claim['status'],
                                         'decision': 'parent is not the hybrid'})
    results = {}
    for rank in ('genus', 'species'):
        known = set(truth[rank])
        tp, fp, fn = asserted[rank] & known, asserted[rank] - known, known - asserted[rank]
        incomplete = rank == 'genus' and bool(unresolved)
        results[rank] = {'true_positive': sorted(tp), 'false_positive': sorted(fp),
                         'false_negative': sorted(fn), 'tentative': sorted(tentative[rank]),
                         'precision': None if incomplete or not asserted[rank] else len(tp) / len(asserted[rank]),
                         'recall': None if incomplete else len(tp) / len(known),
                         'unresolved_species_genus': sorted(unresolved) if rank == 'genus' else []}
    return results, hybrid_cases


def audit_claims(report, hashes, review, report_hash):
    citations = []
    for index, claim in enumerate(report['claims']):
        evidence = claim.get('evidence')
        valid = (isinstance(evidence, list) and bool(evidence) and
                 all(isinstance(item, str) and item in hashes for item in evidence))
        citations.append({'claim_index': index, 'artifact_citations_valid': valid,
                          'row_or_coordinate_traceability': 'not_measured'})
    if review is None:
        return {'citations': citations, 'scientific_support': 'not_measured: expert review required'}
    if (not isinstance(review, dict) or review.get('report_sha256') != report_hash or
            not isinstance(review.get('judgments'), list)):
        raise ValueError('review must bind judgments to the frozen report hash')
    judgments = {}
    for item in review['judgments']:
        index = item.get('claim_index') if isinstance(item, dict) else None
        if (not isinstance(index, int) or isinstance(index, bool) or index < 0 or
                index >= len(citations) or index in judgments or
                item.get('verdict') not in ('supported', 'unsupported', 'uncertain') or
                not isinstance(item.get('rationale'), str) or not item['rationale'].strip() or
                not isinstance(item.get('evidence'), list) or not item['evidence'] or
                any(not isinstance(p, str) or p not in hashes for p in item['evidence'])):
            raise ValueError('invalid expert claim judgment')
        judgments[index] = item
    return {'citations': citations, 'scientific_support': 'expert judgments, not automated proof',
            'judgments': [judgments[i] for i in sorted(judgments)],
            'unreviewed_claim_indices': [i for i in range(len(citations)) if i not in judgments]}


def fasta_lengths(path):
    opener = gzip.open if path.suffix == '.gz' else open
    lengths = {}
    name = None
    with opener(path, 'rt', encoding='ascii') as stream:
        for line in stream:
            if line.startswith('>'):
                fields = line[1:].split()
                name = fields[0] if fields else ''
                if not name or name in lengths:
                    raise ValueError('invalid or duplicate FASTA identifier')
                lengths[name] = 0
            elif line.strip():
                if name is None:
                    raise ValueError('invalid FASTA')
                lengths[name] += len(line.strip())
    if not lengths or any(not length for length in lengths.values()):
        raise ValueError('empty FASTA sequence')
    return lengths


def reference_analysis(run_dir, hashes, trace, reference, artifacts, threads, timeout):
    artifacts.mkdir(parents=True, exist_ok=False)
    events = []
    result = {'status': 'running', 'commands': events,
              'interpretation': 'reference-derived alignments, not experimentally known read origins'}
    try:
        size, md5, sha256 = file_hashes(reference)
        result['reference_sha256'] = sha256
        if size != AUTHOR_REFERENCE_SIZE or md5.lower() != AUTHOR_REFERENCE_MD5:
            raise ValueError('author reference size or MD5 mismatch')
        if not shutil.which('minimap2'):
            raise ValueError('minimap2 unavailable')
        if 'sample.fastq.gz' not in hashes:
            raise ValueError('sample is not frozen')
        reference_lengths = fasta_lengths(reference)
        paf = artifacts / 'representation.paf'
        command(['minimap2', '-x', 'map-ont', '-t', str(threads), str(reference),
                 str(run_dir / 'sample.fastq.gz')], paf, timeout, events)
        summary = paf_summary(paf)
        for name, target in summary['targets'].items():
            if name not in reference_lengths or target['length'] != reference_lengths[name]:
                raise ValueError('alignment target differs from admitted reference')
        for name, length in reference_lengths.items():
            if name not in summary['targets']:
                summary['targets'][name] = {'length': length, 'alignment_records': 0,
                                            'aligned_target_bases': 0, 'covered_target_bases': 0,
                                            'breadth': 0, 'mean_alignment_depth': 0,
                                            'matching_bases': 0, 'alignment_block_bases': 0,
                                            'alignment_identity': None,
                                            'observed_multimapping_queries': 0}
        summary['unassigned_queries'] = trace['sample']['sample_reads'] - summary['mapped_queries']
        if summary['unassigned_queries'] < 0:
            raise ValueError('more mapped queries than sampled reads')
        write_json(artifacts / 'representation.json', summary)
        result['representation'] = {'status': 'complete', 'artifact': 'representation.json',
                                    'sha256': digest(artifacts / 'representation.json')}
        if 'assembly.fasta' in hashes:
            recovery_paf = artifacts / 'recovery.paf'
            command(['minimap2', '-x', 'asm5', '-t', str(threads), str(reference),
                     str(run_dir / 'assembly.fasta')], recovery_paf, timeout, events)
            recovery = paf_summary(recovery_paf)
            assembly_lengths = fasta_lengths(run_dir / 'assembly.fasta')
            for name, length in assembly_lengths.items():
                if name not in recovery['queries']:
                    recovery['queries'][name] = {'length': length, 'covered_query_bases': 0,
                                                 'aligned_fraction': 0, 'alignment_identity': None,
                                                 'targets': []}
            recovery['potential_chimerism'] = {
                name: data['targets'] for name, data in recovery['queries'].items()
                if len(data['targets']) > 1}
            recovery['chimerism_note'] = ('Multiple reference targets may indicate ambiguity or '
                                          'chimerism; manual coordinate review is required.')
            recovery['completeness'] = 'not_measured'
            write_json(artifacts / 'recovery.json', recovery)
            result['recovery'] = {'status': 'complete', 'artifact': 'recovery.json',
                                  'sha256': digest(artifacts / 'recovery.json')}
        else:
            result['recovery'] = {'status': 'not_measured', 'reason': 'no frozen assembly'}
        result['status'] = 'complete'
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        result.update(status='failed', error=f'{type(exc).__name__}: {exc}')
    write_json(artifacts / 'analysis.json', result)
    return result


def evaluate(run_dir, truth_path, output, review_path=None, reference=None, threads=4, timeout=3600):
    run_dir, truth_path, output = (Path(p).resolve() for p in (run_dir, truth_path, output))
    paths = [run_dir, truth_path, output]
    if review_path is not None:
        review_path = Path(review_path).resolve(strict=True)
        paths.append(review_path)
    if reference is not None:
        reference = Path(reference).resolve(strict=True)
        paths.append(reference)
    separate(*paths)
    if output.exists():
        raise ValueError('evaluation output already exists')
    if threads < 1 or timeout < 1:
        raise ValueError('threads and timeout must be positive')
    hashes, trace, report = frozen_report(run_dir)
    truth = json.loads(truth_path.read_text(encoding='utf-8'))
    results, hybrid_cases = score_claims(report, truth)
    review = json.loads(review_path.read_text(encoding='utf-8')) if review_path else None
    audit = audit_claims(report, hashes, review, hashes['report.json'])
    analysis = None
    if reference is not None:
        artifacts = output.parent / (output.stem + '-artifacts')
        separate(run_dir, truth_path, reference, output, artifacts)
        if review_path:
            separate(run_dir, review_path, artifacts)
        analysis = reference_analysis(run_dir, hashes, trace, reference, artifacts, threads, timeout)
    result = {'schema_version': 2, 'frozen_report_sha256': hashes['report.json'],
              'truth_sha256': digest(truth_path), 'rank_results': results,
              'matching': 'supplied aliases and explicit species_genus; hybrid parents do not match hybrids',
              'hybrid_resolution': hybrid_cases, 'evidence_support': audit,
              'reference_analysis': analysis if analysis is not None else {'status': 'not_measured'},
              'taxonomy_release': truth.get('taxonomy_release', 'not supplied'),
              'note': 'A name match is not evidence that a claim is supported.'}
    if review_path:
        result['review_sha256'] = digest(review_path)
    write_json(output, result)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', required=True, type=Path)
    parser.add_argument('--truth', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--review', type=Path)
    parser.add_argument('--author-reference', type=Path)
    parser.add_argument('--threads', type=int, default=4)
    parser.add_argument('--timeout', type=int, default=3600)
    args = parser.parse_args(argv)
    try:
        result = evaluate(args.run, args.truth, args.output, args.review, args.author_reference,
                          args.threads, args.timeout)
        failed = result['reference_analysis']['status'] == 'failed'
        print(json.dumps({'status': 'failed' if failed else 'complete', 'output': str(args.output)}))
        return 1 if failed else 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f'{type(exc).__name__}: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
