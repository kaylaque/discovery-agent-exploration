import json

from discovery_agent import research_engine
from discovery_agent.workflows import literature_troubleshooting  # noqa: F401


def test_workflow_registry_registers_operations():
    assert set(research_engine.OPERATIONS) == {
        'literature.search', 'literature.fetch', 'literature.resolve_citation', 'evidence.read'}


def test_evidence_read_returns_selected_excerpts(tmp_path):
    from discovery_agent.literature import import_document
    from discovery_agent.research_store import create_run

    root = tmp_path / 'run'
    create_run(root, {'schema_version': 1, 'workflow_id': 'literature_troubleshooting',
                      'question': 'What happened?', 'data_class': 'public',
                      'profile': 'public_hosted', 'mode': 'guided',
                      'architecture': 'director', 'model_id': 'opencode-go/qwen3.6-plus'})
    text = tmp_path / 'article.txt'
    text.write_text('第一段。\n\nSecond paragraph.', encoding='utf-8')
    metadata = tmp_path / 'metadata.json'
    metadata.write_text(json.dumps({'schema_version': 1, 'title_original': 'Title',
                                    'authors': ['A'], 'year': 2021,
                                    'source_identifier': 'id-1', 'language': 'en',
                                    'rights_assertion': 'Authorized',
                                    'supplied_by': 'researcher'}), encoding='utf-8')
    record = import_document(root, text, metadata)['record']
    result = research_engine.execute_task(root, {
        'schema_version': 1, 'task_id': 't1', 'round_number': 1, 'question': 'Read?',
        'hypothesis_ids': [], 'alternatives': [], 'input_artifact_ids': [],
        'operation': 'evidence.read',
        'parameters': {'artifact_id': record['record_id'], 'paragraph_ids': ['p2']},
        'expected_evidence': [], 'interpretation_criteria': [], 'budget': {},
        'stop_conditions': [], 'escalation_conditions': [], 'status': 'planned'})
    assert result['excerpts'] == [{'paragraph_id': 'p2', 'text': 'Second paragraph.'}]


def test_second_unrelated_question_uses_same_engine(tmp_path):
    from discovery_agent.research_store import create_run, inspect_run

    root = tmp_path / 'run'
    create_run(root, {'schema_version': 1, 'workflow_id': 'literature_troubleshooting',
                      'question': 'Protein assay troubleshooting?', 'data_class': 'public',
                      'profile': 'public_hosted', 'mode': 'guided',
                      'architecture': 'director', 'model_id': 'opencode-go/qwen3.6-plus'})
    path = tmp_path / 'protein.json'
    path.write_text(json.dumps({
        'schema_version': 1, 'workflow_id': 'literature_troubleshooting', 'case_id': 'protein-x',
        'question': 'Why does the protein assay read low?',
        'observations': [{'text': 'Assay reads below standard curve.',
                          'provenance': 'fictional_researcher_assertion'}],
        'data_class': 'public', 'public_declared': True,
        'queries': [{'language': 'en', 'query': 'protein assay interference'}]}), encoding='utf-8')
    result = research_engine.plan_run(root, path)
    assert result['status'] == 'awaiting_input'
    assert inspect_run(root)['source_queries'] == []
