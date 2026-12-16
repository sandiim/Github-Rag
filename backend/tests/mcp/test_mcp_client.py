import asyncio
import uuid

import pytest
from mcp.server import MCPServer
from pydantic import BaseModel

from app.mcp.client import (
    MCPArgumentsError,
    MCPConnectionError,
    MCPRequestTimeout,
    MCPToolFailure,
    RepositoryMCPClient,
)


@pytest.fixture
def anyio_backend():
    return "asyncio"


class SearchOutput(BaseModel):
    results: list[dict[str, str | int]]


@pytest.mark.anyio
async def test_client_discovers_and_validates_calls() -> None:
    server = MCPServer("test")

    @server.tool(structured_output=True)
    def search_code(repository_id: str, query: str, limit: int = 6) -> SearchOutput:
        return SearchOutput(results=[{"path": "a.py", "commit_sha": "abc", "start_line": 1, "end_line": 1}])

    async with RepositoryMCPClient(server) as client:
        tools = await client.discover_tools()
        result = await client.call_tool("search_code", {
            "repository_id": str(uuid.uuid4()), "query": "hello", "limit": 1,
        })
        assert "query" in tools["search_code"]["properties"]
        assert result["results"][0]["commit_sha"] == "abc"
        with pytest.raises(MCPArgumentsError):
            await client.call_tool("search_code", {
                "repository_id": str(uuid.uuid4()), "query": "hello", "limit": 100,
            })


@pytest.mark.anyio
async def test_client_exposes_structured_tool_errors() -> None:
    server = MCPServer("test")

    @server.tool()
    def read_file(repository_id: str, path: str, start_line: int = 1) -> dict:
        from mcp.server.mcpserver.exceptions import ToolError
        raise ToolError("Source file is not available")

    async with RepositoryMCPClient(server) as client:
        with pytest.raises(MCPToolFailure) as error:
            await client.call_tool("read_file", {
                "repository_id": str(uuid.uuid4()), "path": "missing.py",
            })
    assert error.value.tool_name == "read_file"
    assert "Source file is not available" in error.value.message


@pytest.mark.anyio
async def test_client_reports_connection_failure(monkeypatch) -> None:
    class OfflineClient:
        def __init__(self, *_args, **_kwargs):
            pass

        async def __aenter__(self):
            raise ConnectionError("connection refused")

    monkeypatch.setattr("app.mcp.client.Client", OfflineClient)
    client = RepositoryMCPClient("http://127.0.0.1:8001/mcp")
    with pytest.raises(MCPConnectionError):
        async with client:
            pass
    assert client.closed


@pytest.mark.anyio
async def test_client_times_out_and_releases_connection() -> None:
    server = MCPServer("test")

    @server.tool()
    async def list_directory(repository_id: str, path: str = "") -> dict:
        await asyncio.sleep(0.2)
        return {"path": path, "files": [], "directories": []}

    client = RepositoryMCPClient(server, timeout_seconds=0.02)
    async with client:
        with pytest.raises(MCPRequestTimeout):
            await client.call_tool("list_directory", {"repository_id": str(uuid.uuid4())})
    assert client.closed
