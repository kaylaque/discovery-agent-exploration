import pytest

from discovery_agent.contracts import validate_claim, validate_task, validate_transition


def test_terminal_run_cannot_resume():
    with pytest.raises(ValueError):
        validate_transition("completed", "running")


def test_proposal_cannot_claim_empirical_support():
    claim = {
        "schema_version": 1,
        "claim_id": "c1",
        "text": "Run a control",
        "kind": "proposal",
        "status": "supported",
        "scope": "case",
        "supporting_evidence": [],
        "contradicting_evidence": [],
        "assumptions": [],
        "limitations": [],
        "what_would_change_it": [],
    }
    with pytest.raises(ValueError):
        validate_claim(claim)


def test_task_rejects_path_traversal():
    task = {
        "schema_version": 1,
        "task_id": "t1",
        "round_number": 1,
        "question": "Read evidence?",
        "hypothesis_ids": [],
        "alternatives": [],
        "input_artifact_ids": [],
        "operation": "evidence.read",
        "parameters": {"artifact_id": "../../secret", "paragraph_ids": ["p1"]},
        "expected_evidence": [],
        "interpretation_criteria": [],
        "budget": {},
        "stop_conditions": [],
        "escalation_conditions": [],
        "status": "planned",
    }
    with pytest.raises(ValueError):
        validate_task(task)


def test_task_rejects_duplicate_ids():
    task = {
        "schema_version": 1,
        "task_id": "t1",
        "round_number": 1,
        "question": "Search?",
        "hypothesis_ids": ["h1", "h1"],
        "alternatives": [],
        "input_artifact_ids": [],
        "operation": "literature.search",
        "parameters": {"source": "europepmc", "query": "PCR", "language": "en"},
        "expected_evidence": [],
        "interpretation_criteria": [],
        "budget": {},
        "stop_conditions": [],
        "escalation_conditions": [],
        "status": "planned",
    }
    with pytest.raises(ValueError):
        validate_task(task)
