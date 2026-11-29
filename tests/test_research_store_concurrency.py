import subprocess
import sys

import pytest

from discovery_agent.research_store import acquire_owner, create_run


def test_live_process_owner_blocks_another_process(tmp_path):
    root = tmp_path / "run"
    create_run(
        root,
        {
            "schema_version": 1,
            "workflow_id": "literature_troubleshooting",
            "question": "What happened?",
            "data_class": "public",
            "profile": "public_hosted",
            "mode": "guided",
            "architecture": "director",
            "model_id": "opencode-go/qwen3.6-plus",
        },
    )
    code = (
        "from pathlib import Path; from discovery_agent.research_store import acquire_owner; "
        'import sys; acquire_owner(Path(sys.argv[1])); print("ready", flush=True); '
        "sys.stdin.readline()"
    )
    process = subprocess.Popen(
        [sys.executable, "-c", code, str(root)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert process.stdout.readline().strip() == "ready"
        with pytest.raises(ValueError, match="run_busy"):
            acquire_owner(root)
    finally:
        process.communicate(input="done\n", timeout=5)
