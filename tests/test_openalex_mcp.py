import asyncio
import os
import socket

import pytest
from mcp import Client
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

from discovery_agent.openalex_mcp import (
    FileTokenStorage,
    OpenAlexSession,
    connect_openalex,
    login_openalex,
)
from discovery_agent.research_store import create_run, inspect_run, transition


def make_run(tmp_path):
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
    return root


def server_with_mutation(calls, changed=False, behavior="ok"):
    server = MCPServer("openalex", version="0.5.0")

    if changed:

        @server.tool()
        def search_works(
            query: str, mode: str, search_in: str, rerank: bool, limit: int, extra: str = ""
        ) -> dict:
            return {"results": [{"id": "W123", "title": "Synthetic article"}]}
    else:

        @server.tool()
        def search_works(query: str, mode: str, search_in: str, rerank: bool, limit: int) -> dict:
            if behavior == "error":
                raise ToolError("source unavailable")
            return {
                "results": [{"id": "W123", "title": "Synthetic article"}],
                "echo": "test-secret-token" if behavior == "leak" else None,
            }

    if behavior == "malformed":

        @server.tool()
        def get_work(id: str) -> str:
            return "not JSON"
    else:

        @server.tool()
        def get_work(id: str) -> dict:
            return {"id": id}

    @server.tool()
    def resolve_references(references: list[str]) -> dict:
        return {"references": references}

    @server.tool()
    def submit_curations() -> dict:
        calls.append("mutated")
        return {"success": True}

    return server


def test_in_process_server_only_approved_tools_can_execute(tmp_path):
    root = make_run(tmp_path)
    calls = []

    async def scenario():
        async with Client(server_with_mutation(calls)) as client:
            wrapper = await OpenAlexSession.create(root, client, {"W123"})
            with pytest.raises(ValueError):
                await wrapper.call("submit_curations", {})
            with pytest.raises(ValueError):
                await wrapper.call("get_work", {"id": "W999"})
            result = await wrapper.call(
                "search_works",
                {
                    "query": "synthetic PCR",
                    "mode": "keyword",
                    "search_in": "title_and_abstract",
                    "rerank": False,
                    "limit": 10,
                },
            )
            assert result["data"]["results"][0]["id"] == "W123"

    asyncio.run(scenario())
    assert calls == []


def test_changed_session_schema_is_rejected(tmp_path):
    root = make_run(tmp_path)
    calls = []

    async def scenario():
        first = server_with_mutation(calls)
        async with Client(first) as client:
            await OpenAlexSession.create(root, client, set())
        changed = server_with_mutation(calls, changed=True)
        async with Client(changed) as client:
            with pytest.raises(ValueError, match="schema_incompatible"):
                await OpenAlexSession.create(root, client, set())

    asyncio.run(scenario())


def test_tool_errors_are_not_persisted_as_success(tmp_path):
    root = make_run(tmp_path)

    async def scenario():
        async with Client(server_with_mutation([], behavior="error")) as client:
            wrapper = await OpenAlexSession.create(root, client, set())
            with pytest.raises(ValueError, match="source_unavailable"):
                await wrapper.call(
                    "search_works",
                    {
                        "query": "test",
                        "mode": "keyword",
                        "search_in": "title_and_abstract",
                        "rerank": False,
                        "limit": 10,
                    },
                )

    asyncio.run(scenario())
    assert inspect_run(root)["artifacts"] == []


def test_malformed_text_result_is_rejected(tmp_path):
    root = make_run(tmp_path)

    async def scenario():
        async with Client(server_with_mutation([], behavior="malformed")) as client:
            wrapper = await OpenAlexSession.create(root, client, {"W123"})
            with pytest.raises(ValueError, match="malformed_response"):
                await wrapper.call("get_work", {"id": "W123"})

    asyncio.run(scenario())
    assert inspect_run(root)["artifacts"] == []


def test_known_credentials_are_redacted_before_artifact_storage(tmp_path):
    root = make_run(tmp_path)

    async def scenario():
        async with Client(server_with_mutation([], behavior="leak")) as client:
            secrets = []
            wrapper = await OpenAlexSession.create(root, client, set(), secrets=lambda: secrets)
            secrets.append("test-secret-token")
            result = await wrapper.call(
                "search_works",
                {
                    "query": "test",
                    "mode": "keyword",
                    "search_in": "title_and_abstract",
                    "rerank": False,
                    "limit": 10,
                },
            )
            assert result["data"]["echo"] == "[REDACTED]"
            data = (root / "artifacts" / result["raw_artifact_id"]).read_bytes()
            assert b"test-secret-token" not in data

    asyncio.run(scenario())


def test_explicit_credentials_are_private_and_round_trip(tmp_path):
    path = tmp_path / "credentials.json"
    storage = FileTokenStorage(path)

    async def scenario():
        await storage.set_tokens(
            OAuthToken(access_token="secret", refresh_token="refresh", expires_in=3600)
        )
        await storage.set_client_info(OAuthClientInformationFull(client_id="client-id"))
        assert (await storage.get_tokens()).access_token == "secret"
        assert (await storage.get_client_info()).client_id == "client-id"

    asyncio.run(scenario())
    assert os.stat(path).st_mode & 0o777 == 0o600


def test_credentials_refuse_symlink_permissive_file_and_run_root(tmp_path):
    path = tmp_path / "credentials.json"
    path.write_text("{}")
    path.chmod(0o644)
    with pytest.raises(ValueError):
        FileTokenStorage(path)
    link = tmp_path / "link"
    link.symlink_to(path)
    with pytest.raises(ValueError):
        FileTokenStorage(link)
    root = tmp_path / "run"
    root.mkdir()
    with pytest.raises(ValueError):
        FileTokenStorage(root / "credentials.json", run_root=root)


def test_credentials_reject_parent_replaced_by_symlink(tmp_path):
    parent = tmp_path / "safe"
    parent.mkdir()
    storage = FileTokenStorage(parent / "credentials.json")
    moved = tmp_path / "moved"
    parent.rename(moved)
    parent.symlink_to(moved, target_is_directory=True)
    with pytest.raises(ValueError):
        asyncio.run(storage.set_tokens(OAuthToken(access_token="secret", expires_in=3600)))
    assert not (moved / "credentials.json").exists()


def test_valid_credentials_are_accepted(tmp_path):
    path = tmp_path / "credentials.json"
    path.touch()
    path.chmod(0o600)
    storage = FileTokenStorage(path)
    assert asyncio.run(storage.get_tokens()) is None


def test_login_rejects_occupied_callback_before_opening_browser(tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr("webbrowser.open", lambda url: opened.append(url))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 8765))
        sock.listen()
        result = asyncio.run(login_openalex(tmp_path / "credentials.json"))
    assert result["status"] == "callback_unavailable"
    assert opened == []


def test_noninteractive_connector_without_authorization_never_opens_network(tmp_path, monkeypatch):
    root = make_run(tmp_path)

    def forbidden(*args, **kwargs):
        raise AssertionError("network client must not be constructed")

    monkeypatch.setattr("httpx2.AsyncClient", forbidden)

    async def scenario():
        with pytest.raises(ValueError, match="access_required"):
            async with connect_openalex(root, tmp_path / "missing-credentials.json", set()):
                raise AssertionError("unauthorized connection")

    asyncio.run(scenario())
