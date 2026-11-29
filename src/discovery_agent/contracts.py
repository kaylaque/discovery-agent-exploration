"""Strict validation of research-stage data supplied by untrusted callers."""

import re


class InvalidContract(ValueError):
    error_code = "invalid_contract"


_TRANSITIONS = {
    "planned": {"awaiting_input", "running"},
    "awaiting_input": {"running", "cancelled"},
    "running": {"verification_required", "awaiting_input", "failed", "cancelled"},
    "verification_required": {"running", "completed", "unresolved", "awaiting_input", "failed"},
}

DEFAULT_BUDGET = {
    "rounds": 2,
    "tasks_per_round": 6,
    "searches": 18,
    "records_per_search": 10,
    "evidence_documents": 12,
    "source_requests": 60,
    "source_response_bytes": 20 * 1024 * 1024,
    "artifact_bytes": 100 * 1024 * 1024,
    "active_seconds": 900,
    "model_stage_seconds": 180,
    "model_calls": 8,
    "auditor_follow_up_tasks": 1,
    "model_stage_cost_usd": 1,
    "run_cost_usd": 5,
}


def validate_budget(value: dict) -> dict:
    if not isinstance(value, dict):
        raise InvalidContract("invalid budget")
    for key, amount in value.items():
        if (
            key not in DEFAULT_BUDGET
            or type(amount) not in (int, float)
            or not 0 < amount <= DEFAULT_BUDGET[key]
        ):
            raise InvalidContract("invalid budget limit")
        if not key.endswith("_usd") and type(amount) is not int:
            raise InvalidContract("budget count must be an integer")
    return value


def validate_transition(old: str, new: str, reason: str | None = None) -> None:
    if new not in _TRANSITIONS.get(old, set()):
        raise InvalidContract("invalid status transition")
    reasons = {
        "plan_approval",
        "scientist_steering",
        "paused",
        "interrupted_model_call",
        "access_required",
    }
    if (new == "awaiting_input" and reason not in reasons) or (new != "awaiting_input" and reason):
        raise InvalidContract("invalid transition reason")


def _fields(value, required, optional=()):
    if (
        not isinstance(value, dict)
        or set(value) - set(required) - set(optional)
        or set(required) - set(value)
    ):
        raise InvalidContract("missing or unknown fields")
    if value.get("schema_version") != 1 or isinstance(value.get("schema_version"), bool):
        raise InvalidContract("invalid schema version")


def _text(value):
    if not isinstance(value, str) or not value.strip():
        raise InvalidContract("expected nonempty text")


def _ids(values):
    if not isinstance(values, list) or any(
        not isinstance(x, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", x) for x in values
    ):
        raise InvalidContract("invalid identifiers")
    if len(values) != len(set(values)):
        raise InvalidContract("duplicate identifiers")


def validate_task(value: dict) -> dict:
    _fields(
        value,
        {
            "schema_version",
            "task_id",
            "round_number",
            "question",
            "hypothesis_ids",
            "alternatives",
            "input_artifact_ids",
            "operation",
            "parameters",
            "expected_evidence",
            "interpretation_criteria",
            "budget",
            "stop_conditions",
            "escalation_conditions",
            "status",
        },
    )
    _ids([value["task_id"]])
    _ids(value["hypothesis_ids"])
    _ids(value["input_artifact_ids"])
    _text(value["question"])
    if type(value["round_number"]) is not int or value["round_number"] < 1:
        raise InvalidContract("invalid round")
    if value["status"] not in {"planned", "running", "completed", "failed", "cancelled"}:
        raise InvalidContract("invalid task status")
    if value["operation"] not in {
        "literature.search",
        "literature.fetch",
        "literature.resolve_citation",
        "evidence.read",
    }:
        raise InvalidContract("unregistered operation")
    p = value["parameters"]
    if not isinstance(p, dict):
        raise InvalidContract("invalid parameters")
    allowed = {
        "literature.search": {"source", "query", "language", "limit"},
        "literature.fetch": {"record_id"},
        "literature.resolve_citation": {"identifier"},
        "evidence.read": {"artifact_id", "paragraph_ids", "json_pointers"},
    }[value["operation"]]
    if set(p) - allowed:
        raise InvalidContract("unknown parameter")
    if value["operation"] == "literature.search":
        if not {"source", "query", "language"} <= set(p):
            raise InvalidContract("missing search parameter")
        if p["source"] not in {"europepmc", "crossref", "openalex"}:
            raise InvalidContract("invalid source")
        _text(p["query"])
        if len(p["query"]) > 2000 or p["language"] not in {"en", "zh", "ru"}:
            raise InvalidContract("invalid search query or language")
        if "limit" in p and (type(p["limit"]) is not int or not 1 <= p["limit"] <= 10):
            raise InvalidContract("invalid search limit")
    if value["operation"] == "literature.fetch" and set(p) != {"record_id"}:
        raise InvalidContract("invalid fetch parameters")
    if value["operation"] == "literature.resolve_citation":
        if set(p) != {"identifier"}:
            raise InvalidContract("invalid citation parameters")
        _text(p["identifier"])
    if value["operation"] == "evidence.read":
        if set(p) not in ({"artifact_id", "paragraph_ids"}, {"artifact_id", "json_pointers"}):
            raise InvalidContract("invalid evidence parameters")
        key = "paragraph_ids" if "paragraph_ids" in p else "json_pointers"
        refs = p[key]
        if not isinstance(refs, list) or not 1 <= len(refs) <= 8:
            raise InvalidContract("invalid evidence selectors")
        if key == "paragraph_ids":
            _ids(refs)
        else:
            if any(
                not isinstance(ref, str) or not re.fullmatch(r"(?:/(?:[^~/]|~[01])*)*", ref)
                for ref in refs
            ) or len(refs) != len(set(refs)):
                raise InvalidContract("invalid JSON pointers")
    for key in ("artifact_id", "record_id"):
        if key in p:
            _ids([p[key]])
    for key in (
        "alternatives",
        "expected_evidence",
        "interpretation_criteria",
        "stop_conditions",
        "escalation_conditions",
    ):
        if not isinstance(value[key], list):
            raise InvalidContract("expected list")
    validate_budget(value["budget"])
    return value


def validate_claim(value: dict) -> dict:
    _fields(
        value,
        {
            "schema_version",
            "claim_id",
            "text",
            "kind",
            "status",
            "scope",
            "supporting_evidence",
            "contradicting_evidence",
            "assumptions",
            "limitations",
            "what_would_change_it",
        },
    )
    _ids([value["claim_id"]])
    _text(value["text"])
    if value["kind"] not in {"observation", "interpretation", "proposal"} or value[
        "status"
    ] not in {"supported", "contradicted", "unresolved"}:
        raise InvalidContract("invalid claim kind or status")
    if value["kind"] == "proposal" and value["status"] != "unresolved":
        raise InvalidContract("proposal is not an observed outcome")
    if value["kind"] == "observation" and not value["supporting_evidence"]:
        raise InvalidContract("observation requires provenance")
    for key in (
        "supporting_evidence",
        "contradicting_evidence",
        "assumptions",
        "limitations",
        "what_would_change_it",
    ):
        if not isinstance(value[key], list):
            raise InvalidContract("expected list")
    for entry in value["supporting_evidence"] + value["contradicting_evidence"]:
        required = {"artifact_id", "sha256", "locator", "quote_original"}
        translation = {"translation", "translation_language", "translation_model_id"}
        if not isinstance(entry, dict) or not required <= set(entry):
            raise InvalidContract("invalid evidence entry")
        if set(entry) - required - translation or (
            set(entry) & translation and not translation <= set(entry)
        ):
            raise InvalidContract("invalid evidence translation")
        _ids([entry["artifact_id"]])
        if not isinstance(entry["sha256"], str) or not re.fullmatch(
            r"[0-9a-f]{64}", entry["sha256"]
        ):
            raise InvalidContract("invalid evidence digest")
        for key in required - {"artifact_id", "sha256"}:
            _text(entry[key])
        for key in translation & set(entry):
            _text(entry[key])
    return value


def validate_hypothesis(value: dict) -> dict:
    fields = {
        "hypothesis_id",
        "text",
        "status",
        "supporting_claim_ids",
        "contradicting_claim_ids",
        "what_would_change_it",
    }
    if not isinstance(value, dict) or set(value) != fields:
        raise InvalidContract("invalid hypothesis")
    _ids([value["hypothesis_id"]])
    _text(value["text"])
    if value["status"] not in {"proposed", "supported", "contradicted", "unresolved"}:
        raise InvalidContract("invalid hypothesis status")
    _ids(value["supporting_claim_ids"])
    _ids(value["contradicting_claim_ids"])
    if not isinstance(value["what_would_change_it"], list):
        raise InvalidContract("invalid hypothesis conditions")
    for condition in value["what_would_change_it"]:
        _text(condition)
    return value


def validate_role_result(role: str, value: dict) -> dict:
    """Validate the top-level shape; nested contracts are validated separately."""
    if role == "director":
        if (
            not isinstance(value, dict)
            or type(value.get("schema_version")) is not int
            or value["schema_version"] != 1
        ):
            raise InvalidContract("invalid director result")
        if set(value) == {"schema_version", "tasks"}:
            if not isinstance(value["tasks"], list) or not 1 <= len(value["tasks"]) <= 6:
                raise InvalidContract("empty director plan")
            for task in value["tasks"]:
                validate_task(task)
            _ids([task["task_id"] for task in value["tasks"]])
        elif set(value) == {"schema_version", "stop"}:
            stop = value["stop"]
            if (
                not isinstance(stop, dict)
                or set(stop) != {"reason"}
                or stop["reason"]
                not in {
                    "evidence_sufficient",
                    "budget_exhausted",
                    "needs_scientist",
                    "insufficient_evidence",
                }
            ):
                raise InvalidContract("invalid director stop")
        else:
            raise InvalidContract("invalid director result")
        return value
    if role == "auditor":
        _fields(value, {"schema_version", "claim_reviews"}, {"follow_up_task"})
        reviews = value["claim_reviews"]
        if not isinstance(reviews, list):
            raise InvalidContract("invalid claim reviews")
        ids = []
        for review in reviews:
            fields = {"claim_id", "verdict", "cited_evidence_ids", "rationale"}
            if not isinstance(review, dict) or set(review) != fields:
                raise InvalidContract("invalid claim review")
            ids.append(review["claim_id"])
            if review["verdict"] not in {"supported", "contradicted", "unresolved"}:
                raise InvalidContract("invalid review verdict")
            _ids(review["cited_evidence_ids"])
            _text(review["rationale"])
        _ids(ids)
        if "follow_up_task" in value:
            validate_task(value["follow_up_task"])
        return value
    if role == "reporter":
        fields = {
            "schema_version",
            "claims",
            "observations",
            "interpretations",
            "unresolved",
            "next_actions",
        }
        _fields(value, fields)
        if not isinstance(value["claims"], list):
            raise InvalidContract("invalid claims")
        ids = []
        for claim in value["claims"]:
            validate_claim(claim)
            ids.append(claim["claim_id"])
        _ids(ids)
        for field in fields - {"schema_version", "claims"}:
            _ids(value[field])
            if set(value[field]) - set(ids):
                raise InvalidContract("unknown claim reference")
        return value
    if role == "steward":
        _fields(value, {"schema_version", "hypotheses", "directions"})
        if not isinstance(value["hypotheses"], list) or not value["hypotheses"]:
            raise InvalidContract("empty hypotheses")
        if not isinstance(value["directions"], list) or not value["directions"]:
            raise InvalidContract("empty directions")
        ids = []
        for hypothesis in value["hypotheses"]:
            validate_hypothesis(hypothesis)
            ids.append(hypothesis["hypothesis_id"])
        _ids(ids)
        for direction in value["directions"]:
            if not isinstance(direction, dict) or set(direction) != {
                "question",
                "rationale",
                "missing_information",
                "queries",
            }:
                raise InvalidContract("invalid direction")
            _text(direction["question"])
            _text(direction["rationale"])
            if not isinstance(direction["missing_information"], list):
                raise InvalidContract("invalid missing information")
            for item in direction["missing_information"]:
                _text(item)
            if not isinstance(direction["queries"], list) or not direction["queries"]:
                raise InvalidContract("invalid direction queries")
            for query in direction["queries"]:
                if not isinstance(query, dict) or set(query) != {"language", "query"}:
                    raise InvalidContract("invalid query")
                if query["language"] not in {"en", "zh", "ru"}:
                    raise InvalidContract("invalid query language")
                _text(query["query"])
                if len(query["query"]) > 2000:
                    raise InvalidContract("query too long")
        return value
    raise InvalidContract("unsupported role")
