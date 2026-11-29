"""Public literature retrieval; all source text remains untrusted evidence."""

import contextlib
import hashlib
import http.client
import ipaddress
import json
import multiprocessing
import os
import re
import signal
import socket
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree

from discovery_agent.contracts import InvalidContract
from discovery_agent.research_store import (
    get_literature_record,
    record_source_query,
    register_artifact,
    register_literature_record,
    reserve_evidence_document,
    reserve_literature_search,
    reserve_source_request,
    run_status,
    source_response_limit,
    update_literature_record,
)

_ORIGINS = {
    "europepmc": ("www.ebi.ac.uk", "https://www.ebi.ac.uk/europepmc/webservices/rest"),
    "crossref": ("api.crossref.org", "https://api.crossref.org"),
}
_MAX_RESPONSE = 20 * 1024 * 1024


class SourceError(ValueError):
    def __init__(self, error_code, message="", retry_after=None, http_status=None):
        super().__init__(message or error_code)
        self.error_code = error_code
        self.retry_after = retry_after
        self.http_status = http_status


class _Redirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, hostname):
        self.hostname = hostname

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parts = urllib.parse.urlsplit(newurl)
        if (
            parts.scheme != "https"
            or parts.hostname != self.hostname
            or parts.port not in (None, 443)
            or parts.username
            or parts.password
        ):
            raise SourceError("source_unavailable", "cross-origin redirect rejected")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host, vetted_ip, **kwargs):
        super().__init__(host, **kwargs)
        self._create_connection = lambda address, timeout, source_address=None: (
            socket.create_connection((vetted_ip, address[1]), timeout, source_address)
        )


class _PinnedHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self, vetted_ip):
        super().__init__()
        self.vetted_ip = vetted_ip

    def https_open(self, req):
        def connection(host, **kwargs):
            return _PinnedHTTPSConnection(host, self.vetted_ip, **kwargs)

        return self.do_open(
            connection, req, context=self._context, check_hostname=self._check_hostname
        )


def _http_fetch(source: str, url: str, accept: str, limit: int | None = None) -> bytes:
    limit = _MAX_RESPONSE if limit is None else min(limit, _MAX_RESPONSE)
    host = _ORIGINS[source][0]
    parts = urllib.parse.urlsplit(url)
    if (
        parts.scheme != "https"
        or parts.hostname != host
        or parts.port not in (None, 443)
        or parts.username
        or parts.password
    ):
        raise InvalidContract("invalid public source URL")
    try:
        addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        if not addresses or any(
            not ipaddress.ip_address(item[4][0]).is_global for item in addresses
        ):
            raise SourceError("source_unavailable", "source resolved to a nonpublic address")
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            _Redirect(host),
            _PinnedHTTPSHandler(addresses[0][4][0]),
        )
        request = urllib.request.Request(
            url, headers={"Accept": accept, "User-Agent": "discovery-agent/0.1"}
        )
        with opener.open(request, timeout=20) as response:
            content_type = response.headers.get_content_type().lower()
            permitted = (
                {"application/json"}
                if accept == "application/json"
                else {"application/xml", "text/xml"}
            )
            if content_type not in permitted:
                raise SourceError("malformed_response", "unexpected content type")
            chunks = []
            size = 0
            while True:
                chunk = response.read(min(65536, limit + 1 - size))
                if not chunk:
                    return b"".join(chunks)
                size += len(chunk)
                if size > limit:
                    raise SourceError("malformed_response", "source response exceeds byte limit")
                chunks.append(chunk)
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise SourceError(
                "access_required", retry_after=exc.headers.get("Retry-After"), http_status=exc.code
            ) from exc
        if exc.code == 429:
            raise SourceError(
                "quota_exceeded", retry_after=exc.headers.get("Retry-After"), http_status=exc.code
            ) from exc
        raise SourceError("source_unavailable", f"HTTP {exc.code}", http_status=exc.code) from exc
    except TimeoutError as exc:
        raise SourceError("timeout") from exc
    except (urllib.error.URLError, OSError) as exc:
        if isinstance(getattr(exc, "reason", None), (TimeoutError, socket.timeout)):
            raise SourceError("timeout") from exc
        raise SourceError("source_unavailable", type(exc).__name__) from exc


def _transport_context():
    return multiprocessing.get_context("spawn")


def _transport_child(source, url, accept, output_path, channel, limit=None):
    limit = _MAX_RESPONSE if limit is None else min(limit, _MAX_RESPONSE)
    try:
        if hasattr(os, "setsid"):
            with contextlib.suppress(OSError):
                os.setsid()
        payload = _http_fetch(source, url, accept, limit)
        if not isinstance(payload, bytes) or len(payload) > limit:
            raise SourceError("malformed_response", "invalid source payload")
        flags = os.O_WRONLY | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
        with os.fdopen(os.open(output_path, flags), "wb") as stream:
            stream.write(payload)
        channel.send(("ok", None, None))
    except SourceError as exc:
        channel.send((exc.error_code, exc.retry_after, exc.http_status))
    except Exception:
        channel.send(("source_unavailable", None, None))
    finally:
        channel.close()


def _stop_transport(process):
    if not process.is_alive():
        return
    try:
        if hasattr(os, "getpgid") and os.getpgid(process.pid) == process.pid:
            os.killpg(process.pid, signal.SIGTERM)
        else:
            process.terminate()
    except ProcessLookupError:
        pass
    process.join(timeout=1)
    if process.is_alive():
        process.kill()
        process.join()


def _request(root: Path, source: str, url: str, accept: str) -> bytes:
    if source not in _ORIGINS:
        raise InvalidContract("invalid public source")
    host = _ORIGINS[source][0]
    parts = urllib.parse.urlsplit(url)
    if (
        parts.scheme != "https"
        or parts.hostname != host
        or parts.port not in (None, 443)
        or parts.username
        or parts.password
    ):
        raise InvalidContract("invalid public source URL")
    scheduled = reserve_source_request(root, source)
    limit = min(_MAX_RESPONSE, source_response_limit(root))
    while True:
        if run_status(root) != "running":
            raise SourceError("cancelled")
        remaining = scheduled - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(0.25, remaining))
    workspace = Path(root) / "workspaces"
    if workspace.is_symlink() or not workspace.is_dir():
        raise ValueError("invalid run workspace")
    fd, output_path = tempfile.mkstemp(prefix=".source-", dir=workspace)
    os.close(fd)
    context = _transport_context()
    receiver, sender = context.Pipe(duplex=False)
    process = context.Process(
        target=_transport_child, args=(source, url, accept, output_path, sender, limit)
    )
    deadline = time.monotonic() + 20
    try:
        process.start()
        sender.close()
        while process.is_alive():
            if run_status(root) != "running":
                raise SourceError("cancelled")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise SourceError("timeout")
            process.join(timeout=min(0.25, remaining))
        process.join()
        if not receiver.poll():
            raise SourceError("source_unavailable", "source process terminated")
        status, retry_after, http_status = receiver.recv()
        if status != "ok":
            raise SourceError(status, retry_after=retry_after, http_status=http_status)
        if run_status(root) != "running":
            raise SourceError("cancelled")
        with open(output_path, "rb") as stream:
            payload = stream.read(limit + 1)
        if len(payload) > limit:
            raise SourceError("malformed_response", "source response exceeds byte limit")
        return payload
    finally:
        if process.pid is not None:
            _stop_transport(process)
        sender.close()
        receiver.close()
        with contextlib.suppress(FileNotFoundError):
            os.unlink(output_path)


def _language(value):
    if isinstance(value, list):
        value = value[0] if value else None
    return {
        "en": "en",
        "eng": "en",
        "zh": "zh",
        "chi": "zh",
        "zho": "zh",
        "ru": "ru",
        "rus": "ru",
    }.get(str(value).lower(), "und")


def _doi(value):
    if not isinstance(value, str):
        return None
    value = value.strip().lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi.org/"):
        if value.startswith(prefix):
            value = value[len(prefix) :]
            break
    return value or None


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def _plain(value):
    if not isinstance(value, str):
        return ""
    parser = _Text()
    parser.feed(value)
    return "".join(parser.parts).strip()


def _record(root, source, item, raw_id, retrieved_at):
    if not isinstance(item, dict):
        raise SourceError("malformed_response", "record is not an object")
    if source == "europepmc":
        provider, external_id = item.get("source"), item.get("id")
        if (
            not isinstance(provider, str)
            or not re.fullmatch(r"[A-Z]{2,8}", provider)
            or not isinstance(external_id, (str, int))
            or isinstance(external_id, bool)
            or not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", str(external_id))
        ):
            raise SourceError("malformed_response", "invalid provider identity")
        source_id = provider + ":" + str(external_id)
        title = item.get("title")
        abstract = _plain(item.get("abstractText"))
        author_list = item.get("authorList", {}).get("author", [])
        authors = [
            a.get("fullName") or " ".join(filter(None, [a.get("firstName"), a.get("lastName")]))
            for a in author_list
            if isinstance(a, dict)
        ]
        if not authors and item.get("authorString"):
            authors = [item["authorString"]]
        year = item.get("pubYear")
        identifiers = {
            "doi": _doi(item.get("doi")),
            "pmid": item.get("pmid"),
            "pmcid": item.get("pmcid"),
        }
        language = _language(item.get("language"))
        license_value = item.get("license")
        publication_type = item.get("pubTypeList", {}).get("pubType", [])
        oa = item.get("isOpenAccess") == "Y"
        integrity_signals = {
            key: item[key] for key in ("isRetracted", "commentCorrectionList") if item.get(key)
        }
        requires_review = item.get("isRetracted") == "Y" or bool(item.get("commentCorrectionList"))
    else:
        try:
            source_id = _exact_doi(item.get("DOI"))
        except InvalidContract as exc:
            raise SourceError("malformed_response", "invalid deposited DOI") from exc
        title_values = item.get("title") or []
        title = title_values[0] if isinstance(title_values, list) and title_values else None
        abstract = _plain(item.get("abstract"))
        authors = [
            " ".join(filter(None, [a.get("given"), a.get("family")]))
            for a in item.get("author", [])
            if isinstance(a, dict)
        ]
        date_parts = item.get("published", {}).get("date-parts", [])
        year = date_parts[0][0] if date_parts and date_parts[0] else None
        identifiers = {"doi": source_id, "pmid": None, "pmcid": None}
        language = _language(item.get("language"))
        license_value = item.get("license", [])
        publication_type = [item["type"]] if item.get("type") else []
        oa = False
        integrity_signals = {
            key: item[key] for key in ("update-to", "relation", "update-policy") if item.get(key)
        }
        requires_review = bool(integrity_signals)
    if not source_id or source_id.endswith(":") or not isinstance(title, str) or not title.strip():
        raise SourceError("malformed_response", "record lacks source identifier or title")
    if year is not None:
        try:
            year = int(year)
        except (TypeError, ValueError):
            year = None
    paragraph_id = None
    if abstract:
        paragraph_id = register_artifact(
            root,
            abstract.encode("utf-8"),
            {"kind": "literature_abstract", "source": source, "source_id": source_id},
        )["artifact_id"]
    record_id = "r_" + hashlib.sha256((source + "\0" + source_id).encode("utf-8")).hexdigest()
    return {
        "record_id": record_id,
        "source": source,
        "source_id": source_id,
        "identifiers": identifiers,
        "title_original": title,
        "authors": authors,
        "year": year,
        "language": language,
        "retrieved_at": retrieved_at,
        "access_level": "abstract_only" if abstract else "metadata_only",
        "license": license_value,
        "integrity_status": "review_required" if requires_review else "unknown",
        "integrity_signals": integrity_signals,
        "raw_artifact_id": raw_id,
        "paragraph_artifact_id": paragraph_id,
        "publication_type": publication_type,
        "open_access": oa,
        "warnings": ([{"kind": "integrity_review_required"}] if requires_review else []),
        "source_records": [{"source": source, "source_id": source_id, "raw_artifact_id": raw_id}],
    }


def search_literature(root: Path, source: str, query: str, language: str, limit: int = 10) -> dict:
    if (
        source not in _ORIGINS
        or not isinstance(query, str)
        or not query.strip()
        or len(query) > 2000
    ):
        raise InvalidContract("invalid literature search")
    if language not in {"en", "zh", "ru"} or type(limit) is not int or not 1 <= limit <= 10:
        raise InvalidContract("invalid literature search language or limit")
    reserve_literature_search(root, source, query, language)
    if source == "europepmc":
        url = (
            _ORIGINS[source][1]
            + "/search?"
            + urllib.parse.urlencode(
                {"query": query, "format": "json", "resultType": "core", "pageSize": limit}
            )
        )
    else:
        url = (
            _ORIGINS[source][1]
            + "/works?"
            + urllib.parse.urlencode({"query.bibliographic": query, "rows": limit})
        )
    retrieved_at = datetime.now(UTC).isoformat()
    raw_id = None
    coverage = {}
    try:
        payload = _request(root, source, url, "application/json")
        raw_id = register_artifact(
            root,
            payload,
            {
                "kind": "source_response",
                "source": source,
                "query": query,
                "retrieved_at": retrieved_at,
            },
        )["artifact_id"]
        try:
            data = json.loads(payload.decode("utf-8"))
            if source == "europepmc":
                entries = data["resultList"]["result"]
                coverage = {
                    "hit_count": data.get("hitCount"),
                    "next_cursor": data.get("nextCursorMark"),
                }
            else:
                message = data["message"]
                entries = message["items"]
                coverage = {"hit_count": message.get("total-results"), "next_cursor": None}
            if not isinstance(entries, list) or len(entries) > limit:
                raise SourceError("malformed_response", "invalid results")
            normalized = [_record(root, source, item, raw_id, retrieved_at) for item in entries]
            records = [register_literature_record(root, item) for item in normalized]
        except (AttributeError, KeyError, TypeError, UnicodeError, json.JSONDecodeError) as exc:
            raise SourceError("malformed_response") from exc
        status = "ok" if records else "no_results"
        record_source_query(root, source, query, language, status, retrieved_at, raw_id, coverage)
        return {
            "status": status,
            "source": source,
            "query": query,
            "query_language": language,
            "retrieved_at": retrieved_at,
            "coverage": coverage,
            "records": records,
        }
    except SourceError as exc:
        if exc.retry_after is not None:
            coverage = {**coverage, "retry_after": exc.retry_after}
        if exc.error_code != "cancelled":
            record_source_query(
                root, source, query, language, exc.error_code, retrieved_at, raw_id, coverage
            )
        return {
            "status": exc.error_code,
            "source": source,
            "query": query,
            "query_language": language,
            "retrieved_at": retrieved_at,
            "coverage": coverage,
            "records": [],
            "retry_after": exc.retry_after,
        }


def _exact_doi(identifier: str) -> str:
    normalized = _doi(identifier)
    if (
        not normalized
        or len(normalized) > 2000
        or not re.fullmatch(r"10\.[0-9]{4,9}/\S+", normalized)
    ):
        raise InvalidContract("invalid DOI")
    return normalized


def resolve_citation(root: Path, identifier: str) -> dict:
    doi = _exact_doi(identifier)
    retrieved_at = datetime.now(UTC).isoformat()
    url = _ORIGINS["crossref"][1] + "/works/" + urllib.parse.quote(doi, safe="")
    try:
        payload = _request(root, "crossref", url, "application/json")
        raw_id = register_artifact(
            root,
            payload,
            {
                "kind": "source_response",
                "source": "crossref",
                "identifier": doi,
                "retrieved_at": retrieved_at,
            },
        )["artifact_id"]
        try:
            item = json.loads(payload.decode("utf-8"))["message"]
            if not isinstance(item, dict) or _doi(item.get("DOI")) != doi:
                raise ValueError("DOI mismatch")
            record = register_literature_record(
                root, _record(root, "crossref", item, raw_id, retrieved_at)
            )
        except (ValueError, TypeError, KeyError, UnicodeError) as exc:
            raise SourceError("malformed_response", "invalid DOI response") from exc
        return {"status": "ok", "record": record, "retrieved_at": retrieved_at}
    except SourceError as exc:
        return {"status": exc.error_code, "identifier": doi, "retry_after": exc.retry_after}


def _parse_full_text(payload: bytes) -> dict:
    if not payload:
        return {"paragraphs": [], "license": None, "integrity_signals": []}
    try:
        text = payload.decode("utf-8")
        if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", text, re.IGNORECASE):
            raise ValueError("XML declarations are not permitted")
        article = ElementTree.fromstring(text)
        if article.tag.split("}")[-1] != "article":
            raise ValueError("response is not article XML")
        paragraphs = []
        license_value = None
        signals = []
        for node in article.iter():
            tag = node.tag.split("}")[-1]
            if tag == "license" and license_value is None:
                license_value = {
                    "license_type": node.attrib.get("license-type"),
                    "text": "".join(node.itertext()).strip(),
                    "href": node.attrib.get("{http://www.w3.org/1999/xlink}href"),
                }
            if tag == "related-article":
                kind = node.attrib.get("related-article-type", "")
                if any(term in kind.lower() for term in ("retract", "correct", "errat")):
                    signals.append(
                        {
                            "kind": kind,
                            "href": node.attrib.get("{http://www.w3.org/1999/xlink}href"),
                        }
                    )
            if tag == "body":
                for paragraph in node.iter():
                    if paragraph.tag.split("}")[-1] == "p":
                        original = "".join(paragraph.itertext()).strip()
                        if original:
                            paragraphs.append({"id": f"p{len(paragraphs) + 1}", "text": original})
        return {"paragraphs": paragraphs, "license": license_value, "integrity_signals": signals}
    except (UnicodeError, ValueError, ElementTree.ParseError) as exc:
        raise SourceError("malformed_response", "invalid article XML") from exc


def fetch_literature(root: Path, record_id: str) -> dict:
    record = get_literature_record(root, record_id)
    reserve_evidence_document(root, record_id)
    if record["source"] == "user_supplied":
        return {"status": "ok", "record": record, "execution_kind": "replay"}
    if record["source"] == "crossref":
        resolved = resolve_citation(root, record["identifiers"]["doi"])
        if resolved["status"] != "ok":
            return resolved
        return {"status": "ok", "record": resolved["record"]}
    if record["source"] != "europepmc":
        raise InvalidContract("unsupported registered record source")
    parts = record["source_id"].split(":", 1)
    if (
        len(parts) != 2
        or not re.fullmatch(r"[A-Z]{2,8}", parts[0])
        or not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", parts[1])
    ):
        raise InvalidContract("invalid registered Europe PMC identity")
    exact = f"EXT_ID:{parts[1]} AND SRC:{parts[0]}"
    url = (
        _ORIGINS["europepmc"][1]
        + "/search?"
        + urllib.parse.urlencode(
            {"query": exact, "format": "json", "resultType": "core", "pageSize": 1}
        )
    )
    retrieved_at = datetime.now(UTC).isoformat()
    try:
        payload = _request(root, "europepmc", url, "application/json")
        raw_id = register_artifact(
            root,
            payload,
            {
                "kind": "source_response",
                "source": "europepmc",
                "source_id": record["source_id"],
                "retrieved_at": retrieved_at,
            },
        )["artifact_id"]
        try:
            results = json.loads(payload.decode("utf-8"))["resultList"]["result"]
            if (
                not isinstance(results, list)
                or len(results) != 1
                or results[0].get("source") != parts[0]
                or str(results[0].get("id")) != parts[1]
            ):
                raise ValueError("record identity mismatch")
            fresh = _record(root, "europepmc", results[0], raw_id, retrieved_at)
        except (ValueError, TypeError, KeyError, UnicodeError) as exc:
            raise SourceError("malformed_response", "invalid exact record response") from exc
        for key in (
            "title_original",
            "authors",
            "year",
            "language",
            "publication_type",
            "raw_artifact_id",
            "open_access",
            "retrieved_at",
        ):
            record[key] = fresh[key]
        if record["access_level"] not in {"user_supplied", "full_text"}:
            for key in ("license", "paragraph_artifact_id", "access_level"):
                record[key] = fresh[key]
        pmcid = fresh["identifiers"].get("pmcid")
        if fresh["open_access"] and isinstance(pmcid, str) and re.fullmatch(r"PMC[0-9]+", pmcid):
            full_url = _ORIGINS["europepmc"][1] + "/" + pmcid + "/fullTextXML"
            try:
                full_text = _request(root, "europepmc", full_url, "application/xml")
            except SourceError as exc:
                if exc.http_status in {403, 404}:
                    record["warnings"].append(
                        {"kind": "full_text_unavailable", "status": exc.error_code}
                    )
                    full_text = b""
                else:
                    raise
            if full_text:
                full_raw = register_artifact(
                    root,
                    full_text,
                    {"kind": "literature_full_text_xml", "source": "europepmc", "pmcid": pmcid},
                )["artifact_id"]
                parsed = _parse_full_text(full_text)
                paragraphs = parsed["paragraphs"]
                if parsed["license"]:
                    record["license"] = parsed["license"]
                if parsed["integrity_signals"]:
                    record["integrity_status"] = "review_required"
                    record["warnings"].append(
                        {
                            "kind": "integrity_review_required",
                            "signals": parsed["integrity_signals"],
                        }
                    )
                if paragraphs:
                    encoded = json.dumps({"paragraphs": paragraphs}, ensure_ascii=False).encode(
                        "utf-8"
                    )
                    record["paragraph_artifact_id"] = register_artifact(
                        root,
                        encoded,
                        {"kind": "literature_paragraphs", "source": "europepmc", "pmcid": pmcid},
                    )["artifact_id"]
                    record["full_text_raw_artifact_id"] = full_raw
                    record["access_level"] = "full_text"
        update_literature_record(root, record)
        return {"status": "ok", "record": record}
    except SourceError as exc:
        return {"status": exc.error_code, "record_id": record_id, "retry_after": exc.retry_after}


def import_document(root: Path, text_path: Path, metadata_path: Path) -> dict:
    text_path, metadata_path = Path(text_path), Path(metadata_path)
    if text_path.suffix.lower() != ".txt":
        raise InvalidContract("only UTF-8 .txt documents are supported")
    with text_path.open("rb") as stream:
        raw = stream.read(_MAX_RESPONSE + 1)
    if len(raw) > _MAX_RESPONSE:
        raise InvalidContract("document exceeds byte limit")
    with metadata_path.open("rb") as stream:
        metadata_raw = stream.read(65537)
    if len(metadata_raw) > 65536:
        raise InvalidContract("metadata exceeds byte limit")
    try:
        original = raw.decode("utf-8")
        metadata = json.loads(metadata_raw.decode("utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise InvalidContract("invalid UTF-8 document or metadata") from exc
    required = {
        "schema_version",
        "title_original",
        "authors",
        "year",
        "language",
        "rights_assertion",
        "supplied_by",
    }
    allowed = required | {"source_url", "source_identifier", "doi"}
    if (
        not isinstance(metadata, dict)
        or not required <= set(metadata)
        or set(metadata) - allowed
        or type(metadata["schema_version"]) is not int
        or metadata["schema_version"] != 1
        or metadata["supplied_by"] != "researcher"
        or metadata["language"] not in {"en", "zh", "ru", "und"}
        or type(metadata["year"]) is not int
        or not 1 <= metadata["year"] <= 9999
        or not isinstance(metadata["authors"], list)
        or not metadata["authors"]
        or any(not isinstance(author, str) or not author.strip() for author in metadata["authors"])
    ):
        raise InvalidContract("invalid import metadata")
    for key in ("title_original", "rights_assertion"):
        if not isinstance(metadata[key], str) or not metadata[key].strip():
            raise InvalidContract("missing import provenance")
    for key in ("source_url", "source_identifier"):
        if key in metadata and (not isinstance(metadata[key], str) or not metadata[key].strip()):
            raise InvalidContract("invalid import source")
    source_id = metadata.get("source_identifier") or metadata.get("source_url")
    if not source_id or not original.strip():
        raise InvalidContract("document and source identifier are required")
    if "source_url" in metadata:
        url = urllib.parse.urlsplit(metadata["source_url"])
        if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password:
            raise InvalidContract("invalid provenance URL")
    doi = _exact_doi(metadata["doi"]) if "doi" in metadata else None
    retrieved_at = datetime.now(UTC).isoformat()
    raw_id = register_artifact(
        root,
        raw,
        {"kind": "user_document", "supplied_by": "researcher", "source_identifier": source_id},
    )["artifact_id"]
    metadata_id = register_artifact(
        root, metadata_raw, {"kind": "user_document_metadata", "supplied_by": "researcher"}
    )["artifact_id"]
    paragraphs = [
        {"id": f"p{i}", "text": part}
        for i, part in enumerate(
            (part for part in re.split(r"\n[\t ]*\n+", original) if part.strip()), 1
        )
    ]
    encoded = json.dumps({"paragraphs": paragraphs}, ensure_ascii=False).encode("utf-8")
    paragraph_id = register_artifact(
        root, encoded, {"kind": "literature_paragraphs", "source": "user_supplied"}
    )["artifact_id"]
    record_id = "r_" + hashlib.sha256(("user_supplied\0" + source_id).encode("utf-8")).hexdigest()
    record = {
        "record_id": record_id,
        "source": "user_supplied",
        "source_id": source_id,
        "identifiers": {"doi": doi, "pmid": None, "pmcid": None},
        "title_original": metadata["title_original"],
        "authors": metadata["authors"],
        "year": metadata["year"],
        "language": metadata["language"],
        "retrieved_at": retrieved_at,
        "access_level": "user_supplied",
        "license": metadata["rights_assertion"],
        "integrity_status": "unknown",
        "raw_artifact_id": raw_id,
        "paragraph_artifact_id": paragraph_id,
        "metadata_artifact_id": metadata_id,
        "publication_type": [],
        "open_access": False,
        "warnings": [],
        "source_records": [
            {"source": "user_supplied", "source_id": source_id, "raw_artifact_id": raw_id}
        ],
        "provenance": {
            "supplied_by": "researcher",
            "rights_assertion": metadata["rights_assertion"],
            "source_url": metadata.get("source_url"),
            "source_identifier": metadata.get("source_identifier"),
        },
    }
    stored = register_literature_record(root, record, select_document=True)
    return {"status": "ok", "record": stored}
