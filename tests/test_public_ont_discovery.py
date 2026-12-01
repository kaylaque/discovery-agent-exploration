import json

import pytest

from discovery_agent import ont_discovery, ont_evaluation
from discovery_agent.ont_discovery import digest, paf_summary, separate, write_json
from discovery_agent.ont_evaluation import evaluate, score_claims


def test_alignment_summary_counts_secondary_records_without_calling_them_reads(tmp_path):
    paf = tmp_path / 'alignments.paf'
    paf.write_text('r1\t100\t0\t100\t+\ttarget\t1000\t0\t100\t90\t100\t60\n'
                   'r1\t100\t0\t100\t+\ttarget\t1000\t50\t150\t80\t100\t0\n'
                   'r1\t100\t0\t50\t+\tother\t1000\t0\t50\t40\t50\t0\n')
    summary = paf_summary(paf)
    assert summary['alignment_records'] == 3
    assert summary['matching_bases'] == 210
    assert summary['targets']['target']['covered_target_bases'] == 150
    assert summary['targets']['target']['mean_alignment_depth'] == 0.2
    assert summary['targets']['target']['observed_multimapping_queries'] == 1
    assert summary['queries']['r1']['aligned_fraction'] == 1
    assert 'secondary' in summary['note']


def test_evaluator_separates_tentative_and_checks_frozen_artifacts(tmp_path):
    run = tmp_path / 'run'
    run.mkdir()
    write_json(run / 'trace.json', {'status': 'complete'})
    report = {'claims': [
        {'name': 'Bacillus subtilis', 'rank': 'species', 'status': 'asserted'},
        {'name': 'Bacillus subtilis', 'rank': 'species', 'status': 'asserted'},
        {'name': 'Bacillus', 'rank': 'genus', 'status': 'tentative'},
    ]}
    write_json(run / 'report.json', report)
    write_json(run / 'freeze.json', {'sha256': {name: digest(run / name) for name in
                                                ('trace.json', 'report.json')}})
    truth = tmp_path / 'truth.json'
    write_json(truth, {'species': {'Bacillus subtilis': []}, 'genus': {'Bacillus': []},
                       'species_genus': {'Bacillus subtilis': 'Bacillus'}})
    result = evaluate(run, truth, tmp_path / 'evaluation.json')
    assert result['rank_results']['species']['recall'] == 1
    assert result['rank_results']['genus']['recall'] == 1
    assert result['rank_results']['genus']['tentative'] == ['Bacillus']
    assert result['evidence_support']['scientific_support'].startswith('not_measured')
    (run / 'report.json').write_text(json.dumps({'claims': []}))
    with pytest.raises(ValueError, match='frozen artifact changed'):
        evaluate(run, truth, tmp_path / 'second.json')


def test_evaluator_and_discovery_roots_cannot_overlap(tmp_path):
    with pytest.raises(ValueError, match='separate'):
        separate(tmp_path / 'run', tmp_path / 'run' / 'truth.json')


def test_wrong_source_cannot_reach_bioinformatics_or_model(tmp_path, monkeypatch):
    source = tmp_path / 'source.gz'
    source.write_bytes(b'not the admitted source')
    database = tmp_path / 'db'
    database.mkdir()
    files = ('hash.k2d', 'opts.k2d', 'taxo.k2d')
    for name in files:
        (database / name).write_bytes(name.encode())
    reference = tmp_path / 'reference.fa'
    reference.write_text('>reference\nACGT\n')
    manifest = tmp_path / 'manifest.json'
    write_json(manifest, {
        'database_provenance': 'fixture', 'taxonomy_release': 'fixture',
        'database_license': 'fixture', 'fungal_coverage': 'fixture',
        'reference_provenance': 'fixture', 'reference_license': 'fixture',
        'broad_non_mock_database': True, 'broad_non_mock_reference': True,
        'database_sha256': {name: digest(database / name) for name in files},
        'reference_sha256': digest(reference),
    })
    monkeypatch.setattr(ont_discovery.shutil, 'which', lambda name: name)
    def unexpected(*args, **kwargs):
        raise AssertionError('tool ran before admission')
    monkeypatch.setattr(ont_discovery.subprocess, 'run', unexpected)
    with pytest.raises(ValueError, match='source size or MD5 mismatch'):
        ont_discovery.run(source, database, reference, manifest, tmp_path / 'run',
                          tmp_path / 'evaluator', reads=1)
    trace = json.loads((tmp_path / 'run' / 'trace.json').read_text())
    assert trace['status'] == 'failed'
    assert trace['commands'] == []


def test_hybrid_parent_never_matches_hybrid_and_unmapped_genus_is_undefined():
    truth = {'genus': {'Cryptococcus': []},
             'species': {'Cryptococcus hybrid': []},
             'species_genus': {'Cryptococcus hybrid': 'Cryptococcus'},
             'hybrids': {'Cryptococcus hybrid': ['Cryptococcus neoformans']}}
    report = {'claims': [{'rank': 'species', 'name': 'Cryptococcus neoformans',
                          'status': 'asserted'}]}
    results, cases = score_claims(report, truth)
    assert results['species']['false_negative'] == ['Cryptococcus hybrid']
    assert results['species']['false_positive'] == ['cryptococcus neoformans']
    assert results['genus']['recall'] is None
    assert cases[0]['decision'] == 'parent is not the hybrid'
    truth['species_genus']['Cryptococcus neoformans'] = 'Cryptococcus'
    results, _ = score_claims(report, truth)
    assert results['genus']['recall'] == 1


def test_reference_analysis_retains_unassigned_and_recovery_ambiguity(tmp_path, monkeypatch):
    reference = tmp_path / 'author.fa'
    reference.write_text('>ref1\nACGTACGT\n>ref2\nACGTACGT\n>ref3\nACGTACGT\n')
    size, md5, _ = ont_evaluation.file_hashes(reference)
    monkeypatch.setattr(ont_evaluation, 'AUTHOR_REFERENCE_SIZE', size)
    monkeypatch.setattr(ont_evaluation, 'AUTHOR_REFERENCE_MD5', md5)
    monkeypatch.setattr(ont_evaluation.shutil, 'which', lambda name: name)
    run = tmp_path / 'run'
    run.mkdir()
    (run / 'sample.fastq.gz').write_bytes(b'fixture')
    (run / 'assembly.fasta').write_text('>contig1\nACGT\n>contig2\nACGT\n')

    def fake_mapping(args, output, timeout, log):
        if args[2] == 'map-ont':
            output.write_text('read1\t4\t0\t4\t+\tref1\t8\t0\t4\t4\t4\t60\n')
        else:
            output.write_text('contig1\t4\t0\t4\t+\tref1\t8\t0\t4\t4\t4\t60\n'
                              'contig1\t4\t0\t4\t+\tref2\t8\t0\t4\t3\t4\t0\n')
        log.append({'status': 'complete'})

    monkeypatch.setattr(ont_evaluation, 'command', fake_mapping)
    artifacts = tmp_path / 'artifacts'
    result = ont_evaluation.reference_analysis(
        run, {'sample.fastq.gz': 'frozen', 'assembly.fasta': 'frozen'},
        {'sample': {'sample_reads': 2}}, reference, artifacts, 1, 5)
    assert result['status'] == 'complete'
    representation = json.loads((artifacts / 'representation.json').read_text())
    assert representation['unassigned_queries'] == 1
    assert representation['targets']['ref1']['breadth'] == 0.5
    assert representation['targets']['ref3']['alignment_identity'] is None
    recovery = json.loads((artifacts / 'recovery.json').read_text())
    assert recovery['queries']['contig2']['aligned_fraction'] == 0
    assert recovery['potential_chimerism']['contig1'] == ['ref1', 'ref2']
    assert recovery['completeness'] == 'not_measured'


def test_expert_review_is_bound_to_report_and_cited_artifacts():
    report = {'claims': [{'name': 'A', 'evidence': ['alignment-summary.json']}]}
    hashes = {'alignment-summary.json': 'hash'}
    review = {'report_sha256': 'report-hash', 'judgments': [
        {'claim_index': 0, 'verdict': 'uncertain', 'rationale': 'Ambiguous mapping',
         'evidence': ['alignment-summary.json']}]}
    audit = ont_evaluation.audit_claims(report, hashes, review, 'report-hash')
    assert audit['judgments'][0]['verdict'] == 'uncertain'
    assert audit['citations'][0]['artifact_citations_valid']
    with pytest.raises(ValueError, match='bind'):
        ont_evaluation.audit_claims(report, hashes, review, 'other-hash')
