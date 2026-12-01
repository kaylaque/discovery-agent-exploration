"""Evaluate frozen memory retrievals against a private, deterministic fixture oracle.

These checks compare identifiers and recorded links, not the truth or entailment of
memory text or citations. The oracle must not be given to the retrieval candidate.
"""

import hashlib
import json
from pathlib import Path


def freeze_memory_output(output_path: Path, freeze_path: Path) -> dict:
    """Freeze the exact candidate output bytes before consulting the oracle."""
    output_path, freeze_path = Path(output_path), Path(freeze_path)
    if output_path.resolve() == freeze_path.resolve():
        raise ValueError("output and freeze paths must differ")
    data = output_path.read_bytes()
    freeze = {"schema_version": 1, "sha256": hashlib.sha256(data).hexdigest()}
    # Do not overwrite a prior commitment with a new candidate output.
    with freeze_path.open("x", encoding="utf-8") as stream:
        json.dump(freeze, stream, sort_keys=True)
        stream.write("\n")
    return freeze


def _validate_oracle(oracle: dict) -> None:
    if not isinstance(oracle, dict):
        raise ValueError("oracle must be an object")
    for key in ("expected_ids", "superseded_ids", "allowed_ids"):
        value = oracle.get(key)
        if not isinstance(value, list) or any(not isinstance(x, str) or not x for x in value):
            raise ValueError(f"oracle {key} must be a list of nonempty IDs")
        if len(value) != len(set(value)):
            raise ValueError(f"oracle {key} contains duplicate IDs")
    pairs = oracle.get("contradictions")
    if not isinstance(pairs, list) or any(
        not isinstance(pair, list) or len(pair) != 2
        or any(not isinstance(x, str) or not x for x in pair) or pair[0] == pair[1]
        for pair in pairs
    ):
        raise ValueError("oracle contradictions must be pairs of distinct IDs")
    citations = oracle.get("citations")
    if not isinstance(citations, dict) or any(
        not isinstance(key, str) or not key or not isinstance(ids, list)
        or not ids or any(not isinstance(x, str) or not x for x in ids)
        for key, ids in citations.items()
    ):
        raise ValueError("oracle citations must map IDs to nonempty lists of evidence IDs")
    for key in ("limit", "max_chars"):
        if type(oracle.get(key)) is not int or oracle[key] < 0:
            raise ValueError(f"oracle {key} must be a nonnegative integer")


def evaluate_memory_output(output_path: Path, freeze_path: Path, oracle: dict) -> dict:
    """Compare a frozen output with oracle identifiers; do not infer entailment."""
    _validate_oracle(oracle)
    data = Path(output_path).read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    try:
        freeze = json.loads(Path(freeze_path).read_bytes())
        frozen_digest = freeze.get("sha256") if isinstance(freeze, dict) else None
        integrity_ok = (
            isinstance(freeze, dict) and freeze.get("schema_version") == 1
            and isinstance(frozen_digest, str) and frozen_digest == digest
        )
    except (OSError, ValueError):
        frozen_digest = None
        integrity_ok = False

    try:
        output = json.loads(data)
    except (UnicodeDecodeError, ValueError):
        output = None
    valid_list = isinstance(output, list)
    entries = output if valid_list else []
    malformed = []
    by_id = {}
    for index, item in enumerate(entries):
        if not isinstance(item, dict) or not isinstance(item.get("entry_id"), str) or not item["entry_id"]:
            malformed.append(index)
            continue
        entry_id = item["entry_id"]
        if entry_id in by_id:
            malformed.append(index)
        else:
            by_id[entry_id] = item
    ids = set(by_id)
    missing = sorted(set(oracle["expected_ids"]) - ids)
    leaked = sorted(ids & set(oracle["superseded_ids"]))
    foreign = sorted(ids - set(oracle["allowed_ids"]))
    missing_pairs = []
    for left, right in oracle["contradictions"]:
        left_links = by_id.get(left, {}).get("contradicts")
        right_links = by_id.get(right, {}).get("contradicts")
        if (not isinstance(left_links, list) or right not in left_links
                or not isinstance(right_links, list) or left not in right_links):
            missing_pairs.append([left, right])
    missing_citations = {}
    for entry_id, expected in oracle["citations"].items():
        actual = by_id.get(entry_id, {}).get("evidence_ids")
        missing_ids = [value for value in expected if not isinstance(actual, list) or value not in actual]
        if missing_ids:
            missing_citations[entry_id] = missing_ids
    serialized_chars = len(json.dumps(output)) if valid_list else None
    # Retrieval returns [] for a zero character budget before serializing it.
    within_chars = valid_list and (
        serialized_chars <= oracle["max_chars"] or (not entries and oracle["max_chars"] == 0)
    )
    dimensions = {
        "format": {"passed": valid_list and not malformed, "malformed_indices": malformed},
        "retention": {"passed": not missing, "missing_ids": missing},
        "contradictions": {"passed": not missing_pairs, "missing_pairs": missing_pairs},
        "superseded_leakage": {"passed": not leaked, "leaked_ids": leaked},
        "citations": {"passed": not missing_citations, "missing_citations": missing_citations},
        "run_isolation": {"passed": not foreign, "foreign_ids": foreign},
        "bounds": {
            "passed": valid_list and len(entries) <= oracle["limit"] and within_chars,
            "count": len(entries) if valid_list else None,
            "serialized_chars": serialized_chars,
            "limit": oracle["limit"],
            "max_chars": oracle["max_chars"],
        },
    }
    return {
        "passed": integrity_ok and all(dimension["passed"] for dimension in dimensions.values()),
        "integrity": {"passed": integrity_ok, "sha256": digest, "frozen_sha256": frozen_digest},
        "dimensions": dimensions,
        "entailment": "not assessed",
    }
