"""SQLite run state and content-addressed research evidence."""

import contextlib
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import tempfile
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from discovery_agent.contracts import (
    DEFAULT_BUDGET,
    InvalidContract,
    validate_budget,
    validate_claim,
    validate_hypothesis,
    validate_role_result,
    validate_task,
    validate_transition,
)

MAX_ARTIFACT_BYTES = 100 * 1024 * 1024


def _now():
    return datetime.now(UTC).isoformat()


def _safe(path: Path):
    """Resolve ancestor symlinks (e.g. macOS /tmp), but never accept a symlink leaf."""
    path = Path(path).absolute()
    if path.is_symlink():
        raise ValueError("symlink in run path")
    return Path(path.resolve())


def _database(root):
    root = _safe(root)
    path = _safe(root / "state.sqlite3")
    if not path.is_file():
        raise ValueError("run does not exist")
    connection = sqlite3.connect(path, timeout=5)
    connection.row_factory = sqlite3.Row
    return connection


def _event(db, event, data):
    db.execute(
        "INSERT INTO events (timestamp, kind, data) VALUES (?, ?, ?)",
        (_now(), event, json.dumps(data, ensure_ascii=False, sort_keys=True)),
    )


def _require_nonterminal(db):
    status = db.execute("SELECT status FROM runs").fetchone()["status"]
    if status in {"completed", "unresolved", "failed", "cancelled"}:
        raise ValueError("run_is_terminal")


def create_run(root: Path, specification: dict) -> str:
    required = {
        "schema_version",
        "workflow_id",
        "question",
        "data_class",
        "profile",
        "mode",
        "architecture",
        "model_id",
    }
    if (
        not isinstance(specification, dict)
        or not required <= set(specification)
        or set(specification) - required - {"budget", "question_path", "corpus_path"}
    ):
        raise InvalidContract("invalid run specification")
    if (
        type(specification["schema_version"]) is not int
        or specification["schema_version"] != 1
        or any(
            not isinstance(specification[k], str) or not specification[k].strip()
            for k in required - {"schema_version"}
        )
        or specification["data_class"] not in {"public", "synthetic"}
        or specification["profile"] not in {"public_hosted", "public_local", "confidential_local"}
        or specification["mode"] not in {"guided", "delegated"}
        or specification["architecture"] not in {"fixed", "director", "audited"}
    ):
        raise InvalidContract("invalid run specification")
    proposed_budget = {**DEFAULT_BUDGET, **validate_budget(specification.get("budget", {}))}
    config_json = json.dumps(
        specification, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    config_hash = hashlib.sha256(config_json.encode("utf-8")).hexdigest()
    package = Path(__file__).parent
    code = hashlib.sha256()
    for path in sorted(package.rglob("*.py")):
        if path.is_symlink():
            raise ValueError("symlink in code package")
        code.update(path.relative_to(package).as_posix().encode("utf-8") + b"\0")
        with path.open("rb") as stream:
            code.update(hashlib.file_digest(stream, "sha256").digest())
    code_hash = code.hexdigest()
    root = _safe(root)
    if root.exists():
        if not root.is_dir() or any(root.iterdir()):
            raise ValueError("run root is not empty")
    else:
        root.mkdir(parents=True)
    (root / "artifacts").mkdir()
    (root / "workspaces").mkdir()
    run_id = str(uuid.uuid4())
    with sqlite3.connect(root / "state.sqlite3") as db:
        db.executescript("""
            CREATE TABLE runs (run_id TEXT PRIMARY KEY, specification TEXT NOT NULL,
                status TEXT NOT NULL, reason TEXT, created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL, owner_token TEXT, owner_pid INTEGER, owner_start TEXT,
                active_seconds REAL NOT NULL DEFAULT 0, active_started REAL,
                round_number INTEGER NOT NULL DEFAULT 1, budget TEXT NOT NULL,
                config_sha256 TEXT NOT NULL, code_sha256 TEXT NOT NULL,
                source_snapshot_sha256 TEXT);
            CREATE TABLE artifacts (sha256 TEXT PRIMARY KEY, metadata TEXT NOT NULL,
                size INTEGER NOT NULL);
            CREATE TABLE artifact_provenance (sha256 TEXT NOT NULL, metadata TEXT NOT NULL,
                PRIMARY KEY (sha256, metadata), FOREIGN KEY (sha256) REFERENCES artifacts(sha256));
            CREATE TABLE tasks (task_id TEXT PRIMARY KEY, definition TEXT NOT NULL,
                round_number INTEGER NOT NULL, status TEXT NOT NULL,
                artifact_id TEXT REFERENCES artifacts(sha256));
            CREATE TABLE claims (claim_id TEXT PRIMARY KEY, definition TEXT NOT NULL);
            CREATE TABLE hypotheses (hypothesis_id TEXT PRIMARY KEY, definition TEXT NOT NULL);
            CREATE TABLE literature_records (record_id TEXT PRIMARY KEY, source TEXT NOT NULL,
                source_id TEXT NOT NULL, doi TEXT, pmid TEXT, pmcid TEXT, metadata TEXT NOT NULL);
            CREATE TABLE literature_aliases (source TEXT NOT NULL, source_id TEXT NOT NULL,
                record_id TEXT NOT NULL REFERENCES literature_records(record_id),
                PRIMARY KEY (source, source_id));
            CREATE TABLE evidence_documents (record_id TEXT PRIMARY KEY
                REFERENCES literature_records(record_id), selected_at TEXT NOT NULL);
            CREATE TABLE source_queries (sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                source TEXT NOT NULL, query TEXT NOT NULL, language TEXT NOT NULL,
                status TEXT NOT NULL, retrieved_at TEXT NOT NULL, raw_artifact_id TEXT,
                coverage TEXT NOT NULL);
            CREATE TABLE source_requests (sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                source TEXT NOT NULL, scheduled_at REAL NOT NULL);
            CREATE TABLE search_reservations (sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                source TEXT NOT NULL, query TEXT NOT NULL, language TEXT NOT NULL,
                reserved_at TEXT NOT NULL);
            CREATE TABLE mcp_sessions (sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                server_name TEXT NOT NULL, server_version TEXT NOT NULL,
                protocol_version TEXT NOT NULL, schema_sha256 TEXT NOT NULL,
                created_at TEXT NOT NULL);
            CREATE TABLE memory_entries (entry_id TEXT PRIMARY KEY, kind TEXT NOT NULL,
                text TEXT NOT NULL, evidence_ids TEXT NOT NULL, validation_status TEXT NOT NULL,
                supersedes TEXT REFERENCES memory_entries(entry_id), created_at TEXT NOT NULL);
            CREATE TABLE memory_contradictions (entry_id TEXT NOT NULL
                REFERENCES memory_entries(entry_id), other_id TEXT NOT NULL
                REFERENCES memory_entries(entry_id), PRIMARY KEY (entry_id, other_id));
            CREATE TRIGGER memory_contradictions_no_update BEFORE UPDATE ON memory_contradictions BEGIN
                SELECT RAISE(ABORT, 'memory contradictions are immutable'); END;
            CREATE TRIGGER memory_contradictions_no_delete BEFORE DELETE ON memory_contradictions BEGIN
                SELECT RAISE(ABORT, 'memory contradictions are immutable'); END;
            CREATE TABLE role_calls (call_id TEXT PRIMARY KEY, role TEXT NOT NULL,
                status TEXT NOT NULL, created_at TEXT NOT NULL, artifact_id TEXT);
            CREATE TABLE decisions (decision_id TEXT PRIMARY KEY, kind TEXT NOT NULL,
                data TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE TRIGGER memory_no_update BEFORE UPDATE ON memory_entries BEGIN
                SELECT RAISE(ABORT, 'memory entries are immutable'); END;
            CREATE TRIGGER memory_no_delete BEFORE DELETE ON memory_entries BEGIN
                SELECT RAISE(ABORT, 'memory entries are immutable'); END;
            CREATE TABLE events (sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL, kind TEXT NOT NULL, data TEXT NOT NULL);
            CREATE TRIGGER events_no_update BEFORE UPDATE ON events BEGIN
                SELECT RAISE(ABORT, 'events are immutable'); END;
            CREATE TRIGGER events_no_delete BEFORE DELETE ON events BEGIN
                SELECT RAISE(ABORT, 'events are immutable'); END;
        """)
        now = _now()
        db.execute(
            "INSERT INTO runs (run_id, specification, status, reason, created_at, updated_at, "
            "budget, config_sha256, code_sha256) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                run_id,
                json.dumps(specification, ensure_ascii=False, sort_keys=True),
                "planned",
                None,
                now,
                now,
                json.dumps(proposed_budget, sort_keys=True),
                config_hash,
                code_hash,
            ),
        )
        _event(db, "run_created", {"run_id": run_id})
    return run_id


def _active_seconds(row) -> float:
    elapsed = row["active_seconds"]
    if row["active_started"] is not None:
        delta = time.monotonic() - row["active_started"]
        if delta < 0:
            raise ValueError("active_clock_reset")
        elapsed += delta
    return elapsed


def _budget(db):
    return json.loads(db.execute("SELECT budget FROM runs").fetchone()["budget"])


def _require_time_budget(db):
    row = db.execute("SELECT * FROM runs").fetchone()
    if _active_seconds(row) >= json.loads(row["budget"])["active_seconds"]:
        raise ValueError("time_budget_exhausted")


def _change_status(db, status: str, reason: str | None = None):
    row = db.execute("SELECT * FROM runs").fetchone()
    validate_transition(row["status"], status, reason)
    active = status in {"running", "verification_required"}
    elapsed = _active_seconds(row)
    started = time.monotonic() if active else None
    db.execute(
        "UPDATE runs SET status = ?, reason = ?, updated_at = ?, "
        "active_seconds = ?, active_started = ?",
        (status, reason, _now(), elapsed, started),
    )
    _event(db, "transition", {"from": row["status"], "to": status, "reason": reason})


def transition(root: Path, status: str, reason: str | None = None) -> None:
    with _database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        _change_status(db, status, reason)


def register_artifact(root: Path, content: bytes, metadata: dict) -> dict:
    if not isinstance(content, bytes) or not isinstance(metadata, dict):
        raise InvalidContract("invalid artifact")
    if len(content) > MAX_ARTIFACT_BYTES:
        raise ValueError("artifact_budget_exhausted")
    root = _safe(root)
    sha = hashlib.sha256(content).hexdigest()
    with _database(root) as db:
        if db.execute("SELECT status FROM runs").fetchone()["status"] in {
            "completed",
            "unresolved",
            "failed",
            "cancelled",
        }:
            raise ValueError("run_is_terminal")
        existing = db.execute("SELECT 1 FROM artifacts WHERE sha256 = ?", (sha,)).fetchone()
        if existing is None:
            total = db.execute("SELECT COALESCE(SUM(size), 0) FROM artifacts").fetchone()[0]
            if total + len(content) > min(MAX_ARTIFACT_BYTES, _budget(db)["artifact_bytes"]):
                raise ValueError("artifact_budget_exhausted")
    directory = _safe(root / "artifacts")
    target = _safe(directory / sha)
    if not target.exists():
        fd, temp = tempfile.mkstemp(prefix=".tmp-", dir=directory)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            with contextlib.suppress(FileExistsError):
                os.link(temp, target)
            dirfd = os.open(directory, os.O_RDONLY)
            try:
                os.fsync(dirfd)
            finally:
                os.close(dirfd)
        finally:
            os.unlink(temp)
    with target.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != sha:
            raise ValueError("artifact integrity failure")
    with _database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT status FROM runs").fetchone()["status"] in {
            "completed",
            "unresolved",
            "failed",
            "cancelled",
        }:
            raise ValueError("run_is_terminal")
        existing = db.execute("SELECT metadata FROM artifacts WHERE sha256 = ?", (sha,)).fetchone()
        if existing is None:
            total = db.execute("SELECT COALESCE(SUM(size), 0) FROM artifacts").fetchone()[0]
            if total + len(content) > min(MAX_ARTIFACT_BYTES, _budget(db)["artifact_bytes"]):
                raise ValueError("artifact_budget_exhausted")
            db.execute(
                "INSERT INTO artifacts VALUES (?, ?, ?)",
                (sha, json.dumps(metadata, ensure_ascii=False, sort_keys=True), len(content)),
            )
            _event(db, "artifact_registered", {"sha256": sha})
        encoded_metadata = json.dumps(metadata, ensure_ascii=False, sort_keys=True)
        inserted = db.execute(
            "INSERT OR IGNORE INTO artifact_provenance VALUES (?, ?)", (sha, encoded_metadata)
        ).rowcount
        if inserted:
            _event(db, "artifact_provenance_added", {"sha256": sha})
    return {"artifact_id": sha, "sha256": sha, "size": len(content)}


def inspect_run(root: Path) -> dict:
    with _database(root) as db:
        row = db.execute("SELECT * FROM runs").fetchone()
        artifacts = [dict(item) for item in db.execute("SELECT * FROM artifacts ORDER BY sha256")]
        events = [dict(item) for item in db.execute("SELECT * FROM events ORDER BY sequence")]
        memory = [dict(item) for item in db.execute("SELECT * FROM memory_entries ORDER BY rowid")]
        memory_contradictions = (
            [dict(item) for item in db.execute(
                "SELECT entry_id, other_id FROM memory_contradictions ORDER BY rowid"
            )]
            if db.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' "
                "AND name = 'memory_contradictions'"
            ).fetchone()
            else []
        )
        provenance = [
            dict(item) for item in db.execute("SELECT * FROM artifact_provenance ORDER BY rowid")
        ]
        queries = [
            dict(item) for item in db.execute("SELECT * FROM source_queries ORDER BY sequence")
        ]
        records = [
            json.loads(item["metadata"])
            for item in db.execute("SELECT metadata FROM literature_records ORDER BY rowid")
        ]
    for item in artifacts:
        path = _safe(Path(root) / "artifacts" / item["sha256"])
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != item["sha256"]:
                raise ValueError("artifact integrity failure")
    return {
        "run_id": row["run_id"],
        "status": row["status"],
        "reason": row["reason"],
        "round_number": row["round_number"],
        "budget": json.loads(row["budget"]),
        "config_sha256": row["config_sha256"],
        "code_sha256": row["code_sha256"],
        "source_snapshot_sha256": row["source_snapshot_sha256"],
        "specification": json.loads(row["specification"]),
        "active_seconds": _active_seconds(row),
        "artifacts": artifacts,
        "artifact_provenance": provenance,
        "events": events,
        "source_queries": queries,
        "literature_records": records,
        "memory_entries": memory,
        "memory_contradictions": memory_contradictions,
    }


def _process_start(pid: int) -> str | None:
    result = subprocess.run(
        ["ps", "-o", "lstart=", "-p", str(pid)],
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    return result.stdout.strip() if result.returncode == 0 else None


def acquire_owner(root: Path) -> str:
    pid = os.getpid()
    start = _process_start(pid)
    if not start:
        raise ValueError("process_identity_unavailable")
    token = uuid.uuid4().hex
    with _database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT owner_token, owner_pid, owner_start FROM runs").fetchone()
        if row["owner_token"]:
            if _process_start(row["owner_pid"]) == row["owner_start"]:
                raise ValueError("run_busy")
            raise ValueError("interrupted_requires_resume")
        db.execute(
            "UPDATE runs SET owner_token = ?, owner_pid = ?, owner_start = ?", (token, pid, start)
        )
        _event(db, "owner_acquired", {"pid": pid, "start": start})
    return token


def release_owner(root: Path, token: str) -> None:
    with _database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT owner_token FROM runs").fetchone()
        if not token or row["owner_token"] != token:
            raise ValueError("invalid_owner")
        db.execute("UPDATE runs SET owner_token = NULL, owner_pid = NULL, owner_start = NULL")
        _event(db, "owner_released", {})


def recover_interrupted_owner(root: Path) -> None:
    """Record an abandoned controller; never replay its submitted model call."""
    with _database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM runs").fetchone()
        if not row["owner_token"]:
            raise ValueError("no_interrupted_owner")
        start = _process_start(row["owner_pid"])
        if start == row["owner_start"]:
            raise ValueError("run_busy")
        if start is None:
            try:
                os.kill(row["owner_pid"], 0)
            except ProcessLookupError:
                pass
            else:
                raise ValueError("process_identity_unavailable")
        pending = db.execute(
            "SELECT call_id FROM role_calls WHERE status = ? ORDER BY rowid DESC LIMIT 1",
            ("submitted",),
        ).fetchone()
        if pending:
            db.execute(
                "UPDATE role_calls SET status = ? WHERE call_id = ?",
                ("interrupted", pending["call_id"]),
            )
        if row["status"] in {"planned", "running", "verification_required"}:
            reason = "interrupted_model_call" if pending else "paused"
            _change_status(db, "awaiting_input", reason)
        db.execute("UPDATE runs SET owner_token = NULL, owner_pid = NULL, owner_start = NULL")
        _event(
            db,
            "owner_interrupted",
            {"pid": row["owner_pid"], "model_call_id": pending["call_id"] if pending else None},
        )


def append_memory(
    root: Path,
    kind: str,
    text: str,
    evidence_ids: list[str],
    validation_status: str,
    supersedes: str | None = None,
    *,
    contradicts: list[str] | None = None,
) -> str:
    if contradicts is None:
        contradicts = []
    if (
        kind not in {"empirical", "procedural"}
        or not isinstance(text, str)
        or not text.strip()
        or validation_status not in {"validated", "rejected", "unvalidated"}
        or not isinstance(evidence_ids, list)
        or any(not isinstance(x, str) or not x for x in evidence_ids)
        or len(evidence_ids) != len(set(evidence_ids))
        or (supersedes is not None and (not isinstance(supersedes, str) or not supersedes))
        or not isinstance(contradicts, list)
        or any(not isinstance(x, str) or not x for x in contradicts)
        or len(contradicts) != len(set(contradicts))
        or supersedes in contradicts
    ):
        raise InvalidContract("invalid memory entry")
    if kind == "empirical" and validation_status == "validated" and not evidence_ids:
        raise InvalidContract("validated empirical memory requires evidence")
    entry_id = uuid.uuid4().hex
    with _database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        _require_nonterminal(db)
        for artifact in evidence_ids:
            if not db.execute("SELECT 1 FROM artifacts WHERE sha256 = ?", (artifact,)).fetchone():
                raise InvalidContract("unknown evidence")
            path = _safe(Path(root) / "artifacts" / artifact)
            with path.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != artifact:
                    raise ValueError("artifact integrity failure")
        if supersedes:
            previous = db.execute(
                "SELECT kind FROM memory_entries WHERE entry_id = ?", (supersedes,)
            ).fetchone()
            if previous is None or previous["kind"] != kind:
                raise InvalidContract("unknown or incompatible superseded entry")
        for other in contradicts:
            if not db.execute(
                "SELECT 1 FROM memory_entries WHERE entry_id = ?", (other,)
            ).fetchone():
                raise InvalidContract("unknown contradictory entry")
        # Older runs predate contradiction links. Creating this table does not alter
        # their existing immutable entries.
        db.execute(
            "CREATE TABLE IF NOT EXISTS memory_contradictions "
            "(entry_id TEXT NOT NULL REFERENCES memory_entries(entry_id), "
            "other_id TEXT NOT NULL REFERENCES memory_entries(entry_id), "
            "PRIMARY KEY (entry_id, other_id))"
        )
        db.execute(
            "CREATE TRIGGER IF NOT EXISTS memory_contradictions_no_update "
            "BEFORE UPDATE ON memory_contradictions BEGIN "
            "SELECT RAISE(ABORT, 'memory contradictions are immutable'); END"
        )
        db.execute(
            "CREATE TRIGGER IF NOT EXISTS memory_contradictions_no_delete "
            "BEFORE DELETE ON memory_contradictions BEGIN "
            "SELECT RAISE(ABORT, 'memory contradictions are immutable'); END"
        )
        db.execute(
            "INSERT INTO memory_entries VALUES (?, ?, ?, ?, ?, ?, ?)",
            (entry_id, kind, text, json.dumps(evidence_ids), validation_status, supersedes, _now()),
        )
        db.executemany(
            "INSERT INTO memory_contradictions VALUES (?, ?)",
            ((entry_id, other) for other in contradicts),
        )
        _event(db, "memory_appended", {
            "entry_id": entry_id, "supersedes": supersedes, "contradicts": contradicts
        })
    return entry_id


def _new_model_call(db, role: str) -> str:
    if role not in {"steward", "director", "reporter", "auditor"}:
        raise InvalidContract("invalid model role")
    _require_time_budget(db)
    if db.execute("SELECT COUNT(*) FROM role_calls").fetchone()[0] >= _budget(db)["model_calls"]:
        raise ValueError("model_call_budget_exhausted")
    if db.execute("SELECT 1 FROM role_calls WHERE status = ? LIMIT 1", ("submitted",)).fetchone():
        raise ValueError("model_call_in_flight")
    call_id = uuid.uuid4().hex
    db.execute(
        "INSERT INTO role_calls VALUES (?, ?, ?, ?, NULL)", (call_id, role, "submitted", _now())
    )
    _event(db, "model_call_submitted", {"call_id": call_id, "role": role})
    return call_id


def begin_model_call(root: Path, role: str) -> str:
    with _database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT status FROM runs").fetchone()["status"] != "running":
            raise ValueError("run_not_running")
        return _new_model_call(db, role)


def interrupt_model_call(root: Path, call_id: str) -> None:
    with _database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT status FROM role_calls WHERE call_id = ?", (call_id,)).fetchone()
        if not row or row["status"] != "submitted":
            raise ValueError("invalid_model_call")
        if db.execute("SELECT status FROM runs").fetchone()["status"] != "running":
            raise ValueError("run_not_running")
        db.execute("UPDATE role_calls SET status = ? WHERE call_id = ?", ("interrupted", call_id))
        _change_status(db, "awaiting_input", "interrupted_model_call")
        _event(db, "model_call_interrupted", {"call_id": call_id})


def resume_model_call(root: Path, allow_model_call: bool = False) -> str:
    if allow_model_call is not True:
        raise ValueError("resume requires --allow-model-call")
    with _database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        run = db.execute("SELECT status, reason FROM runs").fetchone()
        if (run["status"], run["reason"]) != ("awaiting_input", "interrupted_model_call"):
            raise ValueError("no_interrupted_model_call")
        prior = db.execute(
            "SELECT * FROM role_calls WHERE status = ? ORDER BY rowid DESC LIMIT 1",
            ("interrupted",),
        ).fetchone()
        if prior is None:
            raise ValueError("no_interrupted_model_call")
        decision = uuid.uuid4().hex
        db.execute(
            "INSERT INTO decisions VALUES (?, ?, ?, ?)",
            (decision, "allow_model_call", json.dumps({"prior_call_id": prior["call_id"]}), _now()),
        )
        _event(db, "model_replay_approved", {"decision_id": decision})
        call_id = _new_model_call(db, prior["role"])
        _change_status(db, "running")
        return call_id


def begin_task(root: Path, task: dict) -> None:
    validate_task(task)
    definition = json.dumps(task, ensure_ascii=False, sort_keys=True)
    with _database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT status FROM runs").fetchone()["status"] != "running":
            raise ValueError("run_not_running")
        _require_time_budget(db)
        if db.execute("SELECT 1 FROM tasks WHERE task_id = ?", (task["task_id"],)).fetchone():
            raise ValueError("duplicate_task")
        if task["round_number"] > _budget(db)["rounds"]:
            raise ValueError("round_budget_exhausted")
        current_round = db.execute("SELECT round_number FROM runs").fetchone()["round_number"]
        if task["round_number"] != current_round:
            raise ValueError("round_not_approved")
        count = db.execute(
            "SELECT COUNT(*) FROM tasks WHERE round_number = ?", (task["round_number"],)
        ).fetchone()[0]
        if count >= _budget(db)["tasks_per_round"]:
            raise ValueError("task_budget_exhausted")
        for hypothesis_id in task["hypothesis_ids"]:
            if not db.execute(
                "SELECT 1 FROM hypotheses WHERE hypothesis_id = ?", (hypothesis_id,)
            ).fetchone():
                raise InvalidContract("unknown hypothesis reference")
        for artifact_id in task["input_artifact_ids"]:
            if not db.execute(
                "SELECT 1 FROM artifacts WHERE sha256 = ?", (artifact_id,)
            ).fetchone():
                raise ValueError("unknown_input_artifact")
            path = _safe(Path(root) / "artifacts" / artifact_id)
            with path.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != artifact_id:
                    raise ValueError("artifact integrity failure")
        db.execute(
            "INSERT INTO tasks VALUES (?, ?, ?, ?, NULL)",
            (task["task_id"], definition, task["round_number"], "running"),
        )
        _event(db, "task_started", {"task_id": task["task_id"]})


def complete_task(root: Path, task_id: str, artifact_id: str) -> None:
    with _database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT status FROM runs").fetchone()["status"] != "running":
            raise ValueError("run_not_running")
        task = db.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
        if task is None:
            raise ValueError("unknown_task")
        if task["status"] == "completed":
            if task["artifact_id"] != artifact_id:
                raise ValueError("task_already_completed")
            return
        artifact = db.execute("SELECT * FROM artifacts WHERE sha256 = ?", (artifact_id,)).fetchone()
        if artifact is None:
            raise ValueError("unknown_artifact")
        path = _safe(Path(root) / "artifacts" / artifact_id)
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != artifact_id:
                raise ValueError("artifact integrity failure")
        db.execute(
            "UPDATE tasks SET status = ?, artifact_id = ? WHERE task_id = ?",
            ("completed", artifact_id, task_id),
        )
        _event(db, "task_completed", {"task_id": task_id, "artifact_id": artifact_id})


def resume_task(root: Path, task_id: str) -> dict:
    with _database(root) as db:
        task = db.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
    if task is None:
        raise ValueError("unknown_task")
    if task["status"] != "completed":
        return {"status": "interrupted"}
    definition = json.loads(task["definition"])
    for artifact_id in [*definition["input_artifact_ids"], task["artifact_id"]]:
        path = _safe(Path(root) / "artifacts" / artifact_id)
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != artifact_id:
                raise ValueError("artifact integrity failure")
    return {"status": "completed", "artifact_id": task["artifact_id"], "execution_kind": "replay"}


def cache_key(
    operation: str,
    arguments: dict,
    input_hashes: list[str],
    adapter_revision: str,
    snapshot_hash: str,
) -> str:
    import re

    if operation not in {
        "literature.search",
        "literature.fetch",
        "literature.resolve_citation",
        "evidence.read",
    }:
        raise InvalidContract("invalid cache operation")
    if not isinstance(arguments, dict) or not isinstance(input_hashes, list):
        raise InvalidContract("invalid cache inputs")
    if not isinstance(adapter_revision, str) or not adapter_revision.strip():
        raise InvalidContract("invalid adapter revision")
    if any(
        not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value)
        for value in [*input_hashes, snapshot_hash]
    ):
        raise InvalidContract("invalid cache digest")
    canonical = json.dumps(
        {
            "operation": operation,
            "arguments": arguments,
            "input_hashes": input_hashes,
            "adapter_revision": adapter_revision,
            "source_snapshot_hash": snapshot_hash,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def role_memory(
    root: Path,
    query: str | None = None,
    *,
    limit: int = 20,
    max_chars: int = 12000,
    include_unvalidated: bool = False,
) -> list[dict]:
    """Return bounded, relevant current-run memory with its original validation labels."""
    if (
        (query is not None and not isinstance(query, str))
        or type(limit) is not int or not 0 <= limit <= 100
        or type(max_chars) is not int or not 0 <= max_chars <= 64000
        or type(include_unvalidated) is not bool
    ):
        raise InvalidContract("invalid memory retrieval options")
    if not limit or not max_chars:
        return []
    terms = list(dict.fromkeys(re.findall(r"\w+", (query or "").lower())))[:16]
    with _database(root) as db:
        statuses = ("validated", "unvalidated") if include_unvalidated else ("validated",)
        placeholders = ",".join("?" for _ in statuses)
        relevance = ""
        params = list(statuses)
        if terms:
            relevance = " AND (" + " OR ".join("instr(lower(m.text), ?) > 0" for _ in terms) + ")"
            params.extend(terms)
        rows = db.execute(
            f"SELECT m.* FROM memory_entries AS m WHERE m.validation_status IN ({placeholders}) "
            "AND NOT EXISTS (SELECT 1 FROM memory_entries AS newer "
            "WHERE newer.supersedes = m.entry_id AND "
            "(newer.validation_status = 'validated' OR "
            "(m.validation_status = 'unvalidated' AND newer.validation_status = 'unvalidated'))) "
            + relevance + " ORDER BY m.rowid DESC LIMIT 500",
            params,
        ).fetchall()
        if terms:
            rows = sorted(
                rows, key=lambda row: sum(term in row["text"].lower() for term in terms),
                reverse=True,
            )
        has_links = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'memory_contradictions'"
        ).fetchone()
        entries = []
        size = 2
        verified = set()
        for row in rows:
            item = dict(row)
            item["evidence_ids"] = json.loads(item["evidence_ids"])
            item["contradicts"] = []
            if has_links:
                item["contradicts"] = [
                    link[0] for link in db.execute(
                        "SELECT other_id FROM memory_contradictions WHERE entry_id = ? "
                        "UNION SELECT entry_id FROM memory_contradictions WHERE other_id = ? "
                        "ORDER BY 1", (item["entry_id"], item["entry_id"])
                    )
                ]
            item_size = len(json.dumps(item)) + (2 if entries else 0)
            if size + item_size > max_chars:
                continue
            for artifact in item["evidence_ids"]:
                if artifact not in verified:
                    if not db.execute(
                        "SELECT 1 FROM artifacts WHERE sha256 = ?", (artifact,)
                    ).fetchone():
                        raise InvalidContract("unknown evidence")
                    path = _safe(Path(root) / "artifacts" / artifact)
                    with path.open("rb") as stream:
                        if hashlib.file_digest(stream, "sha256").hexdigest() != artifact:
                            raise ValueError("artifact integrity failure")
                    verified.add(artifact)
            entries.append(item)
            size += item_size
            if len(entries) == limit:
                break
    return entries


def register_claim(root: Path, claim: dict) -> None:
    validate_claim(claim)
    with _database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        _require_nonterminal(db)
        for evidence in claim["supporting_evidence"] + claim["contradicting_evidence"]:
            artifact_id = evidence["artifact_id"]
            if (
                artifact_id != evidence["sha256"]
                or not db.execute(
                    "SELECT 1 FROM artifacts WHERE sha256 = ?", (artifact_id,)
                ).fetchone()
            ):
                raise InvalidContract("unknown or mismatched evidence")
            path = _safe(Path(root) / "artifacts" / artifact_id)
            with path.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != artifact_id:
                    raise ValueError("artifact integrity failure")
        db.execute(
            "INSERT INTO claims VALUES (?, ?)",
            (claim["claim_id"], json.dumps(claim, ensure_ascii=False, sort_keys=True)),
        )
        _event(db, "claim_registered", {"claim_id": claim["claim_id"]})


def register_hypothesis(root: Path, hypothesis: dict) -> None:
    validate_hypothesis(hypothesis)
    with _database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        _require_nonterminal(db)
        for claim_id in hypothesis["supporting_claim_ids"] + hypothesis["contradicting_claim_ids"]:
            if not db.execute("SELECT 1 FROM claims WHERE claim_id = ?", (claim_id,)).fetchone():
                raise InvalidContract("unknown claim reference")
        db.execute(
            "INSERT INTO hypotheses VALUES (?, ?)",
            (
                hypothesis["hypothesis_id"],
                json.dumps(hypothesis, ensure_ascii=False, sort_keys=True),
            ),
        )
        _event(db, "hypothesis_registered", {"hypothesis_id": hypothesis["hypothesis_id"]})


def steer_round(root: Path, instruction: str) -> None:
    if not isinstance(instruction, str) or not instruction.strip():
        raise InvalidContract("empty scientist instruction")
    with _database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        run = db.execute("SELECT * FROM runs").fetchone()
        if (run["status"], run["reason"]) != ("awaiting_input", "scientist_steering"):
            raise ValueError("scientist_steering_not_requested")
        next_round = run["round_number"] + 1
        if next_round > _budget(db)["rounds"]:
            raise ValueError("round_budget_exhausted")
        decision = uuid.uuid4().hex
        db.execute(
            "INSERT INTO decisions VALUES (?, ?, ?, ?)",
            (
                decision,
                "scientist_steering",
                json.dumps({"instruction": instruction}, ensure_ascii=False),
                _now(),
            ),
        )
        db.execute(
            "UPDATE runs SET round_number = ?, reason = ?, updated_at = ?",
            (next_round, "plan_approval", _now()),
        )
        _event(db, "scientist_steering", {"decision_id": decision, "round_number": next_round})


def complete_model_call(root: Path, call_id: str, artifact_id: str) -> None:
    with _database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT status FROM runs").fetchone()["status"] != "running":
            raise ValueError("run_not_running")
        call = db.execute("SELECT * FROM role_calls WHERE call_id = ?", (call_id,)).fetchone()
        if call is None or call["status"] != "submitted":
            raise ValueError("invalid_model_call")
        artifact = db.execute("SELECT * FROM artifacts WHERE sha256 = ?", (artifact_id,)).fetchone()
        if artifact is None or artifact["size"] > 64 * 1024:
            raise InvalidContract("invalid role result artifact")
        path = _safe(Path(root) / "artifacts" / artifact_id)
        content = path.read_bytes()
        if hashlib.sha256(content).hexdigest() != artifact_id:
            raise ValueError("artifact integrity failure")
        try:
            value = json.loads(content.decode("utf-8"))
        except (UnicodeError, ValueError) as exc:
            raise InvalidContract("invalid role JSON") from exc
        validate_role_result(call["role"], value)
        db.execute(
            "UPDATE role_calls SET status = ?, artifact_id = ? WHERE call_id = ?",
            ("completed", artifact_id, call_id),
        )
        _event(db, "model_call_completed", {"call_id": call_id, "artifact_id": artifact_id})


def register_literature_record(root: Path, record: dict, select_document: bool = False) -> dict:
    """Register a normalized record, preserving conflicting index metadata."""
    identifiers = record["identifiers"]
    with _database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        _require_nonterminal(db)
        existing = None
        for key in ("doi", "pmid", "pmcid"):
            value = identifiers.get(key)
            if value:
                existing = db.execute(
                    f"SELECT metadata FROM literature_records WHERE {key} = ?", (value,)
                ).fetchone()
                if existing:
                    break
        alias = db.execute(
            "SELECT r.metadata FROM literature_aliases a "
            "JOIN literature_records r ON r.record_id = a.record_id "
            "WHERE a.source = ? AND a.source_id = ?",
            (record["source"], record["source_id"]),
        ).fetchone()
        if (
            alias is not None
            and existing is not None
            and json.loads(alias["metadata"])["record_id"]
            != json.loads(existing["metadata"])["record_id"]
        ):
            raise InvalidContract("conflicting literature identifiers")
        if existing is None:
            existing = alias
        if existing is None:
            existing = db.execute(
                "SELECT metadata FROM literature_records WHERE record_id = ?",
                (record["record_id"],),
            ).fetchone()
        if existing:
            canonical = json.loads(existing["metadata"])
            if canonical["title_original"] != record["title_original"]:
                warning = {
                    "kind": "metadata_disagreement",
                    "source": record["source"],
                    "title_original": record["title_original"],
                }
                if warning not in canonical["warnings"]:
                    canonical["warnings"].append(warning)
            source_record = {
                key: record[key]
                for key in (
                    "source",
                    "source_id",
                    "raw_artifact_id",
                    "paragraph_artifact_id",
                    "access_level",
                    "provenance",
                    "metadata_artifact_id",
                    "integrity_signals",
                )
                if key in record
            }
            if not any(
                item["source"] == source_record["source"]
                and item["source_id"] == source_record["source_id"]
                and item["raw_artifact_id"] == source_record["raw_artifact_id"]
                for item in canonical["source_records"]
            ):
                canonical["source_records"].append(source_record)
            if record.get("integrity_status") == "review_required":
                canonical["integrity_status"] = "review_required"
                warning = {
                    "kind": "integrity_review_required",
                    "source": record["source"],
                    "signals": record.get("integrity_signals", {}),
                }
                if warning not in canonical["warnings"]:
                    canonical["warnings"].append(warning)
            for field in ("authors", "year", "language"):
                old, new = canonical.get(field), record.get(field)
                if old and new and old != "und" and new != "und" and old != new:
                    warning = {
                        "kind": "metadata_disagreement",
                        "source": record["source"],
                        "field": field,
                        "value": new,
                    }
                    if warning not in canonical["warnings"]:
                        canonical["warnings"].append(warning)
            for key in ("doi", "pmid", "pmcid"):
                if not canonical["identifiers"].get(key) and identifiers.get(key):
                    canonical["identifiers"][key] = identifiers[key]
                elif identifiers.get(key) and canonical["identifiers"].get(key) != identifiers[key]:
                    warning = {
                        "kind": "identifier_disagreement",
                        "identifier": key,
                        "source": record["source"],
                        "value": identifiers[key],
                    }
                    if warning not in canonical["warnings"]:
                        canonical["warnings"].append(warning)
            if record["source"] == "user_supplied" and canonical["access_level"] != "full_text":
                canonical["access_level"] = "user_supplied"
                canonical["paragraph_artifact_id"] = record["paragraph_artifact_id"]
                canonical["user_document_artifact_id"] = record["raw_artifact_id"]
                canonical["metadata_artifact_id"] = record["metadata_artifact_id"]
                canonical["provenance"] = record["provenance"]
            db.execute(
                "UPDATE literature_records SET metadata = ?, doi = ?, pmid = ?, pmcid = ? "
                "WHERE record_id = ?",
                (
                    json.dumps(canonical, ensure_ascii=False, sort_keys=True),
                    canonical["identifiers"].get("doi"),
                    canonical["identifiers"].get("pmid"),
                    canonical["identifiers"].get("pmcid"),
                    canonical["record_id"],
                ),
            )
            db.execute(
                "INSERT OR IGNORE INTO literature_aliases VALUES (?, ?, ?)",
                (record["source"], record["source_id"], canonical["record_id"]),
            )
            if select_document:
                _reserve_evidence_document(db, canonical["record_id"])
            _event(db, "literature_record_merged", {"record_id": canonical["record_id"]})
            return canonical
        db.execute(
            "INSERT INTO literature_records VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                record["record_id"],
                record["source"],
                record["source_id"],
                identifiers.get("doi"),
                identifiers.get("pmid"),
                identifiers.get("pmcid"),
                json.dumps(record, ensure_ascii=False, sort_keys=True),
            ),
        )
        db.execute(
            "INSERT INTO literature_aliases VALUES (?, ?, ?)",
            (record["source"], record["source_id"], record["record_id"]),
        )
        if select_document:
            _reserve_evidence_document(db, record["record_id"])
        _event(db, "literature_record_registered", {"record_id": record["record_id"]})
        return record


def get_literature_record(root: Path, record_id: str) -> dict:
    with _database(root) as db:
        row = db.execute(
            "SELECT metadata FROM literature_records WHERE record_id = ?", (record_id,)
        ).fetchone()
    if row is None:
        raise InvalidContract("unknown literature record")
    return json.loads(row["metadata"])


def record_source_query(
    root: Path,
    source: str,
    query: str,
    language: str,
    status: str,
    retrieved_at: str,
    raw_artifact_id: str | None,
    coverage: dict,
) -> None:
    with _database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        _require_nonterminal(db)
        db.execute(
            "INSERT INTO source_queries (source, query, language, status, retrieved_at, "
            "raw_artifact_id, coverage) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                source,
                query,
                language,
                status,
                retrieved_at,
                raw_artifact_id,
                json.dumps(coverage, ensure_ascii=False, sort_keys=True),
            ),
        )
        _event(db, "source_query", {"source": source, "language": language, "status": status})


def reserve_source_request(root: Path, source: str) -> float:
    if source not in {"europepmc", "crossref", "openalex"}:
        raise InvalidContract("unknown source")
    with _database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT status FROM runs").fetchone()["status"] != "running":
            raise ValueError("run_not_running")
        _require_time_budget(db)
        if (
            db.execute("SELECT COUNT(*) FROM source_requests").fetchone()[0]
            >= _budget(db)["source_requests"]
        ):
            raise ValueError("source_request_budget_exhausted")
        last = db.execute(
            "SELECT MAX(scheduled_at) FROM source_requests WHERE source = ?", (source,)
        ).fetchone()[0]
        now = time.monotonic()
        scheduled = max(now, last + 1 if last is not None else now)
        if scheduled - now > 60:
            raise ValueError("source_rate_limit_queue_exhausted")
        db.execute(
            "INSERT INTO source_requests (source, scheduled_at) VALUES (?, ?)", (source, scheduled)
        )
        _event(db, "source_request_reserved", {"source": source})
        return scheduled


def update_literature_record(root: Path, record: dict) -> None:
    """Replace a fetched snapshot only for an already registered identity."""
    with _database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        _require_nonterminal(db)
        existing = db.execute(
            "SELECT source, source_id FROM literature_records WHERE record_id = ?",
            (record["record_id"],),
        ).fetchone()
        if (
            existing is None
            or existing["source"] != record["source"]
            or existing["source_id"] != record["source_id"]
        ):
            raise InvalidContract("unknown or changed record identity")
        for key in ("raw_artifact_id", "paragraph_artifact_id", "full_text_raw_artifact_id"):
            artifact = record.get(key)
            if (
                artifact
                and not db.execute(
                    "SELECT 1 FROM artifacts WHERE sha256 = ?", (artifact,)
                ).fetchone()
            ):
                raise InvalidContract("unknown record artifact")
        db.execute(
            "UPDATE literature_records SET metadata = ? WHERE record_id = ?",
            (json.dumps(record, ensure_ascii=False, sort_keys=True), record["record_id"]),
        )
        _event(db, "literature_record_updated", {"record_id": record["record_id"]})


def run_status(root: Path) -> str:
    with _database(root) as db:
        return db.execute("SELECT status FROM runs").fetchone()["status"]


def source_response_limit(root: Path) -> int:
    with _database(root) as db:
        return _budget(db)["source_response_bytes"]


def reserve_literature_search(root: Path, source: str, query: str, language: str) -> None:
    with _database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        _require_nonterminal(db)
        count = db.execute("SELECT COUNT(*) FROM search_reservations").fetchone()[0]
        if count >= _budget(db)["searches"]:
            raise ValueError("search_budget_exhausted")
        db.execute(
            "INSERT INTO search_reservations (source, query, language, reserved_at) "
            "VALUES (?, ?, ?, ?)",
            (source, query, language, _now()),
        )
        _event(db, "literature_search_reserved", {"source": source, "language": language})


def _reserve_evidence_document(db, record_id: str) -> None:
    if not db.execute(
        "SELECT 1 FROM literature_records WHERE record_id = ?", (record_id,)
    ).fetchone():
        raise InvalidContract("unknown literature record")
    if db.execute("SELECT 1 FROM evidence_documents WHERE record_id = ?", (record_id,)).fetchone():
        return
    count = db.execute("SELECT COUNT(*) FROM evidence_documents").fetchone()[0]
    if count >= _budget(db)["evidence_documents"]:
        raise ValueError("evidence_document_budget_exhausted")
    db.execute("INSERT INTO evidence_documents VALUES (?, ?)", (record_id, _now()))
    _event(db, "evidence_document_selected", {"record_id": record_id})


def reserve_evidence_document(root: Path, record_id: str) -> None:
    with _database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        _require_nonterminal(db)
        _reserve_evidence_document(db, record_id)


def pin_mcp_session(root: Path, identity: dict) -> None:
    required = {"server_name", "server_version", "protocol_version", "schema_sha256"}
    if (
        not isinstance(identity, dict)
        or set(identity) != required
        or any(not isinstance(identity[key], str) or not identity[key] for key in required)
    ):
        raise InvalidContract("invalid MCP identity")
    with _database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        _require_nonterminal(db)
        prior = db.execute("SELECT * FROM mcp_sessions ORDER BY sequence LIMIT 1").fetchone()
        if prior and any(prior[key] != identity[key] for key in required):
            raise ValueError("schema_incompatible")
        db.execute(
            "INSERT INTO mcp_sessions (server_name, server_version, protocol_version, "
            "schema_sha256, created_at) VALUES (?, ?, ?, ?, ?)",
            (
                identity["server_name"],
                identity["server_version"],
                identity["protocol_version"],
                identity["schema_sha256"],
                _now(),
            ),
        )
        _event(db, "mcp_session_validated", identity)
