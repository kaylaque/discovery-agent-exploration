import subprocess
import sys

import pytest

from discovery_agent.research_store import (
    acquire_owner,
    create_run,
    inspect_run,
    recover_interrupted_owner,
    transition,
)


def test_dead_owner_requires_explicit_recovery(tmp_path):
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
    transition(root, "running")
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from pathlib import Path; from discovery_agent.research_store "
            "import acquire_owner; import sys; acquire_owner(Path(sys.argv[1]))",
            str(root),
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    with pytest.raises(ValueError, match="interrupted_requires_resume"):
        acquire_owner(root)
    recover_interrupted_owner(root)
    run = inspect_run(root)
    assert run["status"] == "awaiting_input"
    assert run["reason"] == "paused"
