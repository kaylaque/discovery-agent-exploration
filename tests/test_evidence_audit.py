import json

from discovery_agent.evidence_audit import audit_report

from discovery_agent.literature import import_document
from discovery_agent.research_store import create_run


def make_run(tmp_path):
    root = tmp_path / 'run'
    create_run(root, {'schema_version': 1, 'workflow_id': 'literature_troubleshooting',
                      'question': 'What happened?', 'data_class': 'public',
                      'profile': 'public_hosted', 'mode': 'guided',
                      'architecture': 'audited', 'model_id': 'opencode-go/qwen3.6-plus'})
    return root


def imported(root, tmp_path, text, title='Title'):
    text_path = tmp_path / 'a.txt'
    text_path.write_text(text, encoding='utf-8')
    metadata = tmp_path / 'm.json'
    metadata.write_text(json.dumps({'schema_version': 1, 'title_original': title,
                                    'authors': ['A'], 'year': 2021,
                                    'source_identifier': title, 'language': 'en',
                                    'rights_assertion': 'Authorized',
                                    'supplied_by': 'researcher'}), encoding='utf-8')
    return import_document(root, text_path, metadata)['record']


def claim(quote, record):
    evidence = {'artifact_id': record['record_id'], 'sha256': record['record_id'],
                'locator': 'p1', 'quote_original': quote}
    return {'schema_version': 1, 'claim_id': 'c1', 'text': quote, 'kind': 'observation',
            'status': 'unresolved', 'scope': 'case', 'supporting_evidence': [evidence],
            'contradicting_evidence': [], 'assumptions': [], 'limitations': [],
            'what_would_change_it': []}


def test_accurate_quote_passes_traceability(tmp_path):
    root = make_run(tmp_path)
    record = imported(root, tmp_path, 'Control amplified normally.')
    result = audit_report(root, {'claims': [claim('Control amplified normally.', record)]})
    assert result['claims']['c1']['traceability'] == 'pass'


def test_quote_missing_from_original_fails(tmp_path):
    root = make_run(tmp_path)
    record = imported(root, tmp_path, 'Control amplified normally.')
    result = audit_report(root, {'claims': [claim('Completely different sentence.', record)]})
    assert result['claims']['c1']['traceability'] == 'fail'


def test_invented_doi_fails_identity(tmp_path):
    root = make_run(tmp_path)
    unknown = {'artifact_id': 'r_unknown', 'sha256': 'r_unknown',
               'locator': 'p1', 'quote_original': 'q'}
    report = {'claims': [{'schema_version': 1, 'claim_id': 'c1', 'text': 'x',
                          'kind': 'observation', 'status': 'unresolved', 'scope': 'case',
                          'supporting_evidence': [unknown],
                          'contradicting_evidence': [], 'assumptions': [], 'limitations': [],
                          'what_would_change_it': []}]}
    result = audit_report(root, report)
    assert result['claims']['c1']['traceability'] == 'fail'
    assert result['scientific_entailment'] == 'needs_expert_review'


def test_unresolved_claim_is_not_a_failure(tmp_path):
    root = make_run(tmp_path)
    result = audit_report(root, {'claims': [{'schema_version': 1, 'claim_id': 'c1',
                                             'text': 'Possible but unproven', 'kind': 'proposal',
                                             'status': 'unresolved', 'scope': 'case',
                                             'supporting_evidence': [], 'contradicting_evidence': [],
                                             'assumptions': [], 'limitations': [],
                                             'what_would_change_it': []}]})
    assert result['claims']['c1']['traceability'] == 'pass'


def test_translation_without_original_quote_is_flagged(tmp_path):
    root = make_run(tmp_path)
    record = imported(root, tmp_path, 'Original English sentence.')
    evidence = {'artifact_id': record['record_id'], 'sha256': record['record_id'],
                'locator': 'p1', 'quote_original': 'Original English sentence.',
                'translation': '翻译的句子', 'translation_language': 'zh',
                'translation_model_id': 'opencode-go/qwen3.6-plus'}
    report = {'claims': [{'schema_version': 1, 'claim_id': 'c1', 'text': 'translated claim',
                          'kind': 'observation', 'status': 'unresolved', 'scope': 'case',
                          'supporting_evidence': [evidence], 'contradicting_evidence': [],
                          'assumptions': [], 'limitations': [], 'what_would_change_it': []}]}
    result = audit_report(root, report)
    assert result['claims']['c1']['translation_review'] == 'flagged'
