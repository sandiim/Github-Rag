"""Validated async client for the local repository MCP server."""

from __future__ import annotations

import asyncio
import uuid
from types import TracebackType
from typing import Any, Self

from mcp import Client
from mcp.server import MCPServer
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator


class MCPConnectionError(Exception):
    """The MCP server could not be reached or negotiated."""


class MCPRequestTimeout(Exception):
    """An MCP operation exceeded its deadline."""


class MCPArgumentsError(ValueError):
    """Arguments do not match a supported repository tool."""


class MCPToolFailure(Exception):
    """An MCP tool returned a structured failure result."""

    def __init__(self, tool_name: str, message: str) -> None:
        self.tool_name = tool_name
        self.message = message
        super().__init__(f"{tool_name}: {message}")


class ToolArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")
    repository_id: uuid.UUID


class SearchArguments(ToolArguments):
    query: str = Field(min_length=1, max_length=512)
    limit: int = Field(default=6, ge=1, le=6)


class ReadArguments(ToolArguments):
    path: str = Field(min_length=1, max_length=2048)
    start_line: int = Field(default=1, ge=1)
    end_line: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def bounded_lines(self) -> Self:
        if self.end_line is not None and (
            self.end_line < self.start_line or self.end_line - self.start_line + 1 > 200
        ):
            raise ValueError("Invalid line range")
        return self


class DirectoryArguments(ToolArguments):
    path: str = Field(default="", max_length=2048)


ARGUMENT_MODELS: dict[str, type[ToolArguments]] = {
    "search_code": SearchArguments,
    "read_file": ReadArguments,
    "list_directory": DirectoryArguments,
    "get_dependencies": ToolArguments,
}


class RepositoryMCPClient:
    """Own one MCP connection and validate calls before they cross the wire."""

    def __init__(
        self, server: str | MCPServer, timeout_seconds: float = 10.0,
        *, repository_id: uuid.UUID | None = None,
    ) -> None:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        self._server = server
        self._repository_id = repository_id
        self._timeout = timeout_seconds
        self._client: Client | None = None
        self.closed = True

    async def __aenter__(self) -> Self:
        try:
            client = Client(self._server, read_timeout_seconds=self._timeout)
            self._client = await asyncio.wait_for(client.__aenter__(), timeout=self._timeout)
        except TimeoutError as error:
            raise MCPRequestTimeout("MCP connection timed out") from error
        except Exception as error:
            raise MCPConnectionError("Could not connect to the MCP server") from error
        self.closed = False
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        try:
            if self._client is not None:
                await self._client.__aexit__(None, None, None)
        finally:
            self._client = None
            self.closed = True

    def _connected(self) -> Client:
        if self._client is None:
            raise MCPConnectionError("MCP client is not connected")
        return self._client

    async def repository_allowed(self, repository_id: uuid.UUID) -> bool:
        """Check only the selected repository against the server-owned allowlist."""
        if self._repository_id is not None and repository_id != self._repository_id:
            return False
        try:
            result = await asyncio.wait_for(
                self._connected().read_resource(f"repository://availability/{repository_id}"),
                timeout=self._timeout,
            )
        except TimeoutError as error:
            raise MCPRequestTimeout("MCP availability check timed out") from error
        except Exception as error:
            raise MCPConnectionError("Could not check MCP availability") from error
        decision = getattr(result.contents[0], "text", None) if result.contents else None
        if decision not in ("allowed", "denied"):
            raise MCPConnectionError("Invalid MCP availability response")
        return decision == "allowed"

    async def discover_tools(self) -> dict[str, dict[str, Any]]:
        """Return all advertised tool names and JSON input schemas."""
        client = self._connected()
        schemas = {}
        cursor = None
        try:
            while True:
                page = await asyncio.wait_for(
                    client.list_tools(cursor=cursor), timeout=self._timeout,
                )
                schemas.update({tool.name: tool.input_schema for tool in page.tools})
                cursor = page.next_cursor
                if cursor is None:
                    return schemas
        except TimeoutError as error:
            raise MCPRequestTimeout("MCP tool discovery timed out") from error
        except Exception as error:
            raise MCPConnectionError("Could not discover MCP tools") from error

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Invoke one known tool with validated arguments and structured output."""
        client = self._connected()
        model = ARGUMENT_MODELS.get(name)
        if model is None:
            raise MCPArgumentsError("Unknown repository tool")
        try:
            validated = model.model_validate(arguments)
        except ValidationError as error:
            raise MCPArgumentsError("Invalid repository tool arguments") from error
        if self._repository_id is not None and validated.repository_id != self._repository_id:
            raise MCPArgumentsError("Tool repository does not match the agent run")
        try:
            result = await asyncio.wait_for(
                client.call_tool(name, validated.model_dump(mode="json", exclude_none=True)),
                timeout=self._timeout,
            )
        except TimeoutError as error:
            raise MCPRequestTimeout(f"MCP tool {name} timed out") from error
        except Exception as error:
            raise MCPConnectionError(f"MCP tool {name} could not be reached") from error
        if result.is_error:
            message = " ".join(getattr(item, "text", "") for item in result.content).strip()
            raise MCPToolFailure(name, message or "Tool call failed")
        if not isinstance(result.structured_content, dict):
            raise MCPToolFailure(name, "Tool returned no structured result")
        return result.structured_content
