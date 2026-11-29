"""Restricted OpenAlex MCP client; server tools never reach model contexts."""

import asyncio
import contextlib
import hashlib
import json
import os
import re
import stat
import tempfile
import time
import urllib.parse
import webbrowser
from pathlib import Path

from discovery_agent.contracts import InvalidContract
from discovery_agent.research_store import (
    pin_mcp_session,
    register_artifact,
    reserve_literature_search,
    reserve_source_request,
    run_status,
    source_response_limit,
)

_ALLOWED = {"search_works", "get_work", "resolve_references"}
_ENDPOINT = "https://mcp.openalex.org/mcp"
_EXACT = re.compile(r"(?:W[0-9]+|PMC[0-9]+|(?:PMID:)?[0-9]+|10\.[0-9]{4,9}/\S+)", re.I)


def _schema_checker(schemas):
    try:
        import jsonschema
    except ImportError as exc:
        raise ValueError("literature_mcp_extra_missing") from exc
    examples = {
        "search_works": (
            {
                "query": "PCR",
                "mode": "keyword",
                "search_in": "title_and_abstract",
                "rerank": False,
                "limit": 10,
            },
            {
                "query": "string",
                "mode": "string",
                "search_in": "string",
                "rerank": "boolean",
                "limit": "integer",
            },
        ),
        "get_work": ({"id": "W123"}, {"id": "string"}),
        "resolve_references": ({"references": ["10.1234/example"]}, {"references": "array"}),
    }
    for name, (example, properties) in examples.items():
        schema = schemas.get(name)
        if not isinstance(schema, dict) or schema.get("type") != "object":
            raise ValueError("schema_incompatible")
        actual = schema.get("properties", {})
        if not isinstance(actual, dict) or any(
            not isinstance(actual.get(key), dict) or actual[key].get("type") != expected
            for key, expected in properties.items()
        ):
            raise ValueError("schema_incompatible")
        try:
            validator = jsonschema.validators.validator_for(schema)
            validator.check_schema(schema)
            validator(schema).validate(example)
        except (jsonschema.exceptions.SchemaError, jsonschema.exceptions.ValidationError) as exc:
            raise ValueError("schema_incompatible") from exc


def _redact(value, secrets):
    if isinstance(value, str):
        for secret in secrets:
            if secret:
                value = value.replace(secret, "[REDACTED]")
        return value
    if isinstance(value, list):
        return [_redact(item, secrets) for item in value]
    if isinstance(value, dict):
        return {_redact(key, secrets): _redact(item, secrets) for key, item in value.items()}
    return value


async def _cancellable(root, awaitable, timeout=20.0):
    task = asyncio.ensure_future(awaitable)
    deadline = asyncio.get_running_loop().time() + timeout
    try:
        while True:
            if run_status(root) != "running":
                raise ValueError("cancelled")
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise ValueError("timeout")
            done, _ = await asyncio.wait({task}, timeout=min(0.25, remaining))
            if done:
                return task.result()
    finally:
        if not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task


class OpenAlexSession:
    def __init__(self, root, client, schemas, registered_identifiers, secrets):
        self.root = Path(root)
        self.client = client
        self.schemas = schemas
        self.registered_identifiers = frozenset(registered_identifiers)
        self._secrets = secrets if callable(secrets) else lambda: secrets

    @classmethod
    async def create(cls, root: Path, client, registered_identifiers, secrets=()):
        info = client.server_info
        protocol = client.protocol_version
        if info is None or info.name != "openalex" or not info.version or not protocol:
            raise ValueError("schema_incompatible")
        listing = await asyncio.wait_for(client.list_tools(), timeout=20)
        tools = [tool for tool in listing.tools if tool.name in _ALLOWED]
        if len(tools) != len(_ALLOWED) or {tool.name for tool in tools} != _ALLOWED:
            raise ValueError("schema_incompatible")
        schemas = {tool.name: tool.input_schema for tool in tools}
        _schema_checker(schemas)
        digest = hashlib.sha256(
            json.dumps(schemas, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
                "utf-8"
            )
        ).hexdigest()
        pin_mcp_session(
            root,
            {
                "server_name": info.name,
                "server_version": info.version,
                "protocol_version": protocol,
                "schema_sha256": digest,
            },
        )
        return cls(root, client, schemas, registered_identifiers, secrets)

    def _validate_arguments(self, name, arguments):
        if name not in _ALLOWED or not isinstance(arguments, dict):
            raise InvalidContract("unapproved MCP operation")
        if name == "search_works":
            if (
                set(arguments) != {"query", "mode", "search_in", "rerank", "limit"}
                or not isinstance(arguments["query"], str)
                or not arguments["query"].strip()
                or len(arguments["query"]) > 2000
                or arguments["mode"] != "keyword"
                or arguments["search_in"] != "title_and_abstract"
                or arguments["rerank"] is not False
                or type(arguments["limit"]) is not int
                or arguments["limit"] != 10
            ):
                raise InvalidContract("invalid OpenAlex search arguments")
        else:
            if name == "get_work":
                if set(arguments) != {"id"}:
                    raise InvalidContract("invalid OpenAlex work arguments")
                identifiers = [arguments["id"]]
            else:
                if set(arguments) != {"references"} or not isinstance(
                    arguments["references"], list
                ):
                    raise InvalidContract("invalid OpenAlex reference arguments")
                identifiers = arguments["references"]
            if (
                not 1 <= len(identifiers) <= 25
                or any(
                    not isinstance(item, str)
                    or not _EXACT.fullmatch(item)
                    or item not in self.registered_identifiers
                    for item in identifiers
                )
                or len(set(identifiers)) != len(identifiers)
            ):
                raise InvalidContract("unregistered OpenAlex identifier")
        try:
            import jsonschema

            jsonschema.validate(arguments, self.schemas[name])
        except jsonschema.exceptions.ValidationError as exc:
            raise InvalidContract("MCP arguments fail server schema") from exc

    async def call(self, name: str, arguments: dict) -> dict:
        self._validate_arguments(name, arguments)
        if name == "search_works":
            reserve_literature_search(self.root, "openalex", arguments["query"], "und")
        scheduled = reserve_source_request(self.root, "openalex")
        while time.monotonic() < scheduled:
            if run_status(self.root) != "running":
                raise ValueError("cancelled")
            await asyncio.sleep(min(0.25, max(0, scheduled - time.monotonic())))
        try:
            response = await _cancellable(self.root, self.client.call_tool(name, arguments))
        except TimeoutError as exc:
            raise ValueError("timeout") from exc
        if response.is_error:
            raise ValueError("source_unavailable")
        blocks = response.content or []
        data = response.structured_content
        if data is None:
            if not blocks or getattr(blocks[0], "type", None) != "text":
                raise ValueError("malformed_response")
            try:
                data = json.loads(blocks[0].text)
            except (ValueError, TypeError) as exc:
                raise ValueError("malformed_response") from exc
        if not isinstance(data, dict):
            raise ValueError("malformed_response")
        if name == "get_work" and not isinstance(data.get("id"), str):
            raise ValueError("malformed_response")
        if name == "search_works" and not (
            isinstance(data.get("results"), list)
            or ("results" not in data and data.get("returned") == 0)
        ):
            raise ValueError("malformed_response")
        if name == "resolve_references" and not isinstance(data.get("results"), list):
            raise ValueError("malformed_response")
        warnings = []
        for block in blocks[1:9]:
            if getattr(block, "type", None) == "text":
                warnings.append(str(block.text)[:4096])
            else:
                warnings.append("non-text content omitted")
        secrets = tuple(secret for secret in self._secrets() if isinstance(secret, str) and secret)
        safe = _redact({"data": data, "warnings": warnings}, secrets)
        encoded = json.dumps(safe, ensure_ascii=False, sort_keys=True, allow_nan=False).encode(
            "utf-8"
        )
        if len(encoded) > source_response_limit(self.root):
            raise ValueError("malformed_response")
        artifact = register_artifact(
            self.root, encoded, {"kind": "source_response", "source": "openalex", "tool": name}
        )
        return {**safe, "raw_artifact_id": artifact["artifact_id"]}


class FileTokenStorage:
    """OAuth SDK storage in an explicitly selected, owner-only file."""

    def __init__(self, path: Path, run_root: Path | None = None):
        self.path = Path(path).absolute()
        if any(part.is_symlink() for part in (self.path, *self.path.parents)):
            raise ValueError("credentials_symlink_forbidden")
        if not self.path.parent.is_dir():
            raise ValueError("credentials_parent_missing")
        if run_root is not None:
            root = Path(run_root).absolute()
            if self.path == root or self.path.is_relative_to(root):
                raise ValueError("credentials_inside_run")
        self._secrets_seen = set()
        self._check_existing()

    def _check_existing(self):
        if any(part.is_symlink() for part in (self.path, *self.path.parents)):
            raise ValueError("credentials_symlink_forbidden")
        try:
            metadata = self.path.lstat()
        except FileNotFoundError:
            return
        if (
            not stat.S_ISREG(metadata.st_mode)
            or metadata.st_mode & 0o077
            or metadata.st_uid != os.getuid()
            or metadata.st_nlink != 1
        ):
            raise ValueError("credentials_permissions_invalid")

    def _load(self):
        self._check_existing()
        try:
            fd = os.open(self.path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        except FileNotFoundError:
            return {}
        except OSError as exc:
            raise ValueError("credentials_unavailable") from exc
        try:
            metadata = os.fstat(fd)
            if (
                not stat.S_ISREG(metadata.st_mode)
                or metadata.st_mode & 0o077
                or metadata.st_uid != os.getuid()
                or metadata.st_nlink != 1
            ):
                raise ValueError("credentials_permissions_invalid")
            with os.fdopen(fd, "rb", closefd=False) as stream:
                raw = stream.read(65537)
        finally:
            os.close(fd)
        if len(raw) > 65536:
            raise ValueError("credentials_invalid")
        try:
            value = json.loads(raw.decode("utf-8")) if raw.strip() else {}
        except (UnicodeError, ValueError):
            raise ValueError("credentials_invalid") from None
        if not isinstance(value, dict) or set(value) - {"tokens", "client_info", "expires_at"}:
            raise ValueError("credentials_invalid")
        self._remember(value)
        return value

    def _remember(self, value):
        if isinstance(value, dict):
            for key, item in value.items():
                if isinstance(item, str) and any(
                    word in key for word in ("token", "secret", "client_id")
                ):
                    self._secrets_seen.add(item)
                else:
                    self._remember(item)
        elif isinstance(value, list):
            for item in value:
                self._remember(item)

    def _write(self, value):
        self._check_existing()
        payload = json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")
        if len(payload) > 65536:
            raise ValueError("credentials_invalid")
        fd, name = tempfile.mkstemp(prefix=".openalex-", dir=self.path.parent)
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            self._check_existing()
            os.replace(name, self.path)
            directory = os.open(self.path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(name)
        self._remember(value)

    async def get_tokens(self):
        value = self._load().get("tokens")
        if value is None:
            return None
        try:
            from mcp.shared.auth import OAuthToken

            return OAuthToken.model_validate(value)
        except (ImportError, ValueError):
            raise ValueError("credentials_invalid") from None

    async def set_tokens(self, tokens):
        data = self._load()
        data["tokens"] = tokens.model_dump(mode="json")
        data["expires_at"] = (
            time.time() + tokens.expires_in if tokens.expires_in is not None else None
        )
        self._write(data)

    async def get_client_info(self):
        value = self._load().get("client_info")
        if value is None:
            return None
        try:
            from mcp.shared.auth import OAuthClientInformationFull

            return OAuthClientInformationFull.model_validate(value)
        except (ImportError, ValueError):
            raise ValueError("credentials_invalid") from None

    async def set_client_info(self, client_info):
        data = self._load()
        data["client_info"] = client_info.model_dump(mode="json")
        self._write(data)

    def valid_noninteractive(self):
        data = self._load()
        expiry = data.get("expires_at")
        return bool(
            data.get("tokens")
            and data.get("client_info")
            and type(expiry) in (int, float)
            and expiry > time.time() + 60
        )

    def secrets(self):
        self._load()
        return tuple(self._secrets_seen)


async def login_openalex(credentials: Path) -> dict:
    """Run the SDK OAuth flow only after the operator invokes login explicitly."""
    try:
        import httpx2
        from mcp import Client
        from mcp.client.auth import AuthorizationCodeResult, OAuthClientProvider
        from mcp.client.streamable_http import streamable_http_client
        from mcp.shared.auth import OAuthClientMetadata
        from pydantic import AnyUrl
    except ImportError:
        return {"status": "literature_mcp_extra_missing"}
    storage = FileTokenStorage(credentials)
    loop = asyncio.get_running_loop()
    callback = loop.create_future()

    async def handle(reader, writer):
        try:
            line = await asyncio.wait_for(reader.readline(), timeout=3)
            if len(line) > 8192:
                raise ValueError("invalid callback")
            parts = line.decode("ascii").strip().split(" ")
            if len(parts) != 3 or parts[0] != "GET":
                raise ValueError("invalid callback")
            target = urllib.parse.urlsplit(parts[1])
            params = urllib.parse.parse_qs(target.query, keep_blank_values=True)
            if (
                target.path != "/callback"
                or any(len(params.get(key, [])) != 1 for key in ("code", "state"))
                or len(params.get("iss", [])) > 1
            ):
                raise ValueError("invalid callback")
            result = AuthorizationCodeResult(
                code=params["code"][0], state=params["state"][0], iss=params.get("iss", [None])[0]
            )
            if not callback.done():
                callback.set_result(result)
            writer.write(
                b"HTTP/1.1 200 OK\r\n"
                b"Content-Length: 22\r\n"
                b"Connection: close\r\n"
                b"\r\n"
                b"Authorization received"
            )
        except (ValueError, UnicodeError, TimeoutError):
            writer.write(
                b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
            )
        finally:
            with contextlib.suppress(OSError):
                await writer.drain()
            writer.close()
            with contextlib.suppress(OSError):
                await writer.wait_closed()

    try:
        server = await asyncio.start_server(handle, "127.0.0.1", 8765)
    except OSError:
        return {"status": "callback_unavailable"}
    try:

        async def redirect_handler(url):
            if not await asyncio.to_thread(webbrowser.open, url):
                raise ValueError("browser_unavailable")

        async def callback_handler():
            return await asyncio.wait_for(callback, timeout=120)

        oauth = OAuthClientProvider(
            server_url=_ENDPOINT,
            client_metadata=OAuthClientMetadata(
                client_name="Discovery Agent",
                redirect_uris=[AnyUrl("http://127.0.0.1:8765/callback")],
            ),
            storage=storage,
            redirect_handler=redirect_handler,
            callback_handler=callback_handler,
        )

        async def handshake():
            async with httpx2.AsyncClient(
                auth=oauth, trust_env=False, follow_redirects=False, timeout=httpx2.Timeout(20.0)
            ) as http:
                transport = streamable_http_client(_ENDPOINT, http_client=http)
                async with Client(transport) as client:
                    if client.server_info is None or client.server_info.name != "openalex":
                        raise ValueError("schema_incompatible")
                    listing = await client.list_tools()
                    schemas = {
                        tool.name: tool.input_schema
                        for tool in listing.tools
                        if tool.name in _ALLOWED
                    }
                    if set(schemas) != _ALLOWED:
                        raise ValueError("schema_incompatible")
                    _schema_checker(schemas)

        await asyncio.wait_for(handshake(), timeout=120)
        return {"status": "authorized"}
    except TimeoutError:
        return {"status": "timeout"}
    except Exception as exc:
        if str(exc) == "schema_incompatible":
            return {"status": "schema_incompatible"}
        if str(exc) == "browser_unavailable":
            return {"status": "browser_unavailable"}
        return {"status": "access_required"}
    finally:
        server.close()
        await server.wait_closed()


@contextlib.asynccontextmanager
async def connect_openalex(root: Path, credentials: Path | None, registered_identifiers):
    """Connect with existing operator credentials; never start interactive authorization."""
    try:
        import httpx2
        from mcp import Client
        from mcp.client.auth import OAuthClientProvider
        from mcp.client.streamable_http import streamable_http_client
        from mcp.shared.auth import OAuthClientMetadata
        from pydantic import AnyUrl
    except ImportError:
        raise ValueError("literature_mcp_extra_missing") from None
    if credentials is None:
        raise ValueError("access_required")
    storage = FileTokenStorage(credentials, run_root=root)
    if not storage.valid_noninteractive():
        raise ValueError("access_required")

    async def no_browser(*args):
        raise ValueError("access_required")

    oauth = OAuthClientProvider(
        server_url=_ENDPOINT,
        client_metadata=OAuthClientMetadata(
            client_name="Discovery Agent", redirect_uris=[AnyUrl("http://127.0.0.1:8765/callback")]
        ),
        storage=storage,
        redirect_handler=no_browser,
        callback_handler=no_browser,
    )
    stack = contextlib.AsyncExitStack()
    try:
        try:
            http = await stack.enter_async_context(
                httpx2.AsyncClient(
                    auth=oauth,
                    trust_env=False,
                    follow_redirects=False,
                    timeout=httpx2.Timeout(20.0),
                )
            )
            transport = streamable_http_client(
                _ENDPOINT, http_client=http, max_sse_event_size=source_response_limit(root)
            )
            client = await asyncio.wait_for(
                stack.enter_async_context(Client(transport)), timeout=20
            )
            session = await OpenAlexSession.create(
                root, client, registered_identifiers, secrets=storage.secrets
            )
        except TimeoutError:
            raise ValueError("timeout") from None
        except ValueError as exc:
            if str(exc) in {
                "access_required",
                "schema_incompatible",
                "literature_mcp_extra_missing",
            }:
                raise
            raise ValueError("source_unavailable") from None
        except Exception:
            raise ValueError("access_required") from None
        yield session
    finally:
        await stack.aclose()
