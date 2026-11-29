import json
import subprocess
import sys


def test_example_creates_public_fictional_question_exclusively(tmp_path):
    path = tmp_path / "question.json"
    command = [
        sys.executable,
        "-c",
        "from discovery_agent.cli import main; import sys; sys.exit(main())",
        "research",
        "example",
        "--output",
        str(path),
    ]
    first = subprocess.run(command, capture_output=True, text=True)
    assert first.returncode == 0, first.stderr
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["public_declared"] is True
    assert data["workflow_id"] == "literature_troubleshooting"
    assert all(o["provenance"] == "fictional_researcher_assertion" for o in data["observations"])
    assert [q["language"] for q in data["queries"]] == ["en", "en", "zh", "zh", "ru", "ru"]
    assert subprocess.run(command, capture_output=True).returncode != 0
    assert json.loads(path.read_text(encoding="utf-8")) == data
