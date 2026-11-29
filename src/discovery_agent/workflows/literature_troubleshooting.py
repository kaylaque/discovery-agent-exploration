"""Literature-backed assay troubleshooting workflow."""

import json

from discovery_agent.research_engine import operation


@operation('literature.search')
def search(root, parameters):
    from discovery_agent.literature import search_literature

    return search_literature(root, parameters['source'], parameters['query'],
                             parameters['language'], parameters.get('limit', 10))


@operation('literature.fetch')
def fetch(root, parameters):
    from discovery_agent.literature import fetch_literature

    return fetch_literature(root, parameters['record_id'])


@operation('literature.resolve_citation')
def resolve(root, parameters):
    from discovery_agent.literature import resolve_citation

    return resolve_citation(root, parameters['identifier'])


@operation('evidence.read')
def read(root, parameters):
    from discovery_agent.research_store import get_literature_record, register_artifact

    record = get_literature_record(root, parameters['artifact_id'])
    selected = []
    if record.get('paragraph_artifact_id'):
        paragraphs = (root / 'artifacts' / record['paragraph_artifact_id']).read_text()
        index = {item['id']: item['text'] for item in json.loads(paragraphs)['paragraphs']}
        selected = [{'paragraph_id': pid, 'text': index[pid]}
                    for pid in parameters.get('paragraph_ids', []) if pid in index]
    encoded = json.dumps({'record_id': record['record_id'],
                          'title_original': record['title_original'],
                          'language': record['language'], 'access_level': record['access_level'],
                          'excerpts': selected}, ensure_ascii=False).encode('utf-8')
    artifact = register_artifact(root, encoded, {'kind': 'evidence_read'})['artifact_id']
    return {'artifact_id': artifact, 'excerpts': selected}
