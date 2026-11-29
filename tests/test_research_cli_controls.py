import json

from discovery_agent.cli import main


def question(tmp_path):
    path = tmp_path / 'question.json'
    path.write_text(json.dumps({
        'schema_version': 1, 'workflow_id': 'literature_troubleshooting',
        'case_id': 'fictional_plant_pcr', 'question': 'What explains weak amplification?',
        'observations': [{'text': 'Control amplifies.',
                          'provenance': 'fictional_researcher_assertion'}],
        'data_class': 'public', 'public_declared': True,
        'queries': [{'language': 'en', 'query': 'plant DNA PCR inhibition'}]}), encoding='utf-8')
    return path


def test_cli_guided_approval_cycle(tmp_path, capsys):
    run = tmp_path / 'run'
    assert main(['research', 'init', '--run', str(run), '--question', str(question(tmp_path)),
                 '--architecture', 'director', '--mode', 'guided',
                 '--profile', 'public-hosted', '--languages', 'en', 'zh', 'ru',
                 '--model', 'opencode-go/qwen3.6-plus']) == 0
    assert main(['research', 'discover', '--run', str(run)]) == 0
    result = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert result['status'] == 'awaiting_input' and result['reason'] == 'plan_approval'
    assert main(['research', 'approve', '--run', str(run),
                 '--question', str(question(tmp_path))]) == 0
    assert main(['research', 'cancel', '--run', str(run)]) == 0
    final = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert final['status'] == 'cancelled'


def test_cli_confidential_preflight_fails_cleanly(tmp_path, capsys):
    run = tmp_path / 'confidential'
    assert main(['research', 'init', '--run', str(run), '--question', str(question(tmp_path)),
                 '--architecture', 'director', '--mode', 'guided',
                 '--profile', 'confidential-local', '--languages', 'en',
                 '--model', 'opencode-go/qwen3.6-plus']) == 0
    assert main(['research', 'preflight', '--run', str(run)]) != 0
    assert 'confidential execution not ready' in capsys.readouterr().err
