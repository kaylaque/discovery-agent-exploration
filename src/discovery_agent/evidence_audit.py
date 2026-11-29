"""Programmatic evidence auditing; deterministic checks, never semantic proof."""

import json
from pathlib import Path

from discovery_agent.research_store import inspect_run


def _paragraphs(root: Path, record: dict) -> dict:
    texts = {}
    if record.get('paragraph_artifact_id'):
        path = root / 'artifacts' / record['paragraph_artifact_id']
        data = json.loads(path.read_text(encoding='utf-8'))
        texts = {item['id']: item['text'] for item in data['paragraphs']}
    return texts


def audit_report(root: Path, report: dict) -> dict:
    run = inspect_run(root)
    paragraphs = {record['record_id']: _paragraphs(root, record)
                  for record in run['literature_records']}
    results = {}
    for claim in report.get('claims', []):
        if claim['kind'] == 'proposal':
            traceability = 'pass'
        else:
            traceability = 'pass' if claim['supporting_evidence'] else 'fail'
        for evidence in claim['supporting_evidence'] + claim['contradicting_evidence']:
            locator_texts = paragraphs.get(evidence['artifact_id'])
            if locator_texts is None or evidence['quote_original'] not in locator_texts.get(
                evidence['locator'], ''
            ):
                traceability = 'fail'
        translation_review = ('flagged' if any('translation' in evidence for evidence in
                                               claim['supporting_evidence']
                                               + claim['contradicting_evidence'])
                              else 'unreviewed')
        results[claim['claim_id']] = {'traceability': traceability,
                                      'translation_review': translation_review}
    return {'claims': results, 'scientific_entailment': 'needs_expert_review'}
