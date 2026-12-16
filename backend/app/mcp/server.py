"""Local Streamable HTTP MCP adapter over RepositoryToolService."""

from __future__ import annotations

import sys
import uuid
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Annotated

import anyio
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field
from sqlalchemy.orm import Session

from app.core.settings import Settings
from app.persistence.models import Repository
from app.persistence.session import create_session_factory
from app.rag.ollama import EmbeddingClient
from app.rag.retrieval import RetrievalService
from app.services.repository_tools import (
    ChunkRetriever,
    DependenciesResult,
    DirectoryResult,
    FileResult,
    RepositoryToolService,
    SearchResult,
)

SessionFactory = Callable[[], AbstractContextManager[Session]]
RetrieverFactory = Callable[[Session], ChunkRetriever]


@dataclass(frozen=True)
class SearchResults:
    results: list[SearchResult]


def create_mcp_server(
    allowed_repository_ids: frozenset[uuid.UUID],
    session_factory: SessionFactory,
    retriever_factory: RetrieverFactory,
    *, indexed_allowlist: bool = False,
) -> MCPServer:
    """Expose only explicitly authorized repositories through read-only tools."""

    if not allowed_repository_ids and not indexed_allowlist:
        raise ValueError("At least one authorized repository ID is required")
    server = MCPServer("github-repository-rag", instructions="Read indexed repository sources only.")

    def listed(repository_id: uuid.UUID) -> bool:
        return repository_id in allowed_repository_ids or (indexed_allowlist and not allowed_repository_ids)

    def indexed(session: Session, repository_id: uuid.UUID) -> bool:
        repo = session.get(Repository, repository_id)
        return bool(repo and repo.active_index_version and repo.active_commit_sha)

    def run(repository_id: uuid.UUID, operation: Callable[[RepositoryToolService], object]) -> object:
        if not listed(repository_id):
            raise ToolError("Repository is not available")
        with session_factory() as session:
            if indexed_allowlist and not indexed(session, repository_id):
                raise ToolError("Repository is not available")
            service = RepositoryToolService(session, retriever_factory(session))
            try:
                return operation(service)
            except LookupError as error:
                raise ToolError("Indexed source or repository is not available") from error
            except ValueError as error:
                raise ToolError("Invalid tool arguments or repository is not ready") from error

    @server.resource("repository://availability/{repository_id}")
    async def repository_availability(repository_id: str) -> str:
        selected = uuid.UUID(repository_id)
        if not listed(selected):
            return "denied"
        if not indexed_allowlist:
            return "allowed"

        def check() -> bool:
            with session_factory() as session:
                return indexed(session, selected)

        return "allowed" if await anyio.to_thread.run_sync(check) else "denied"

    @server.tool(structured_output=True)
    async def search_code(
        repository_id: uuid.UUID,
        query: Annotated[str, Field(min_length=1, max_length=512)],
        limit: Annotated[int, Field(ge=1, le=6)] = 6,
    ) -> SearchResults:
        """Search code in the repository's active index with canonical source spans."""
        results = await anyio.to_thread.run_sync(
            lambda: run(repository_id, lambda service: service.search_code(repository_id, query, limit))
        )
        return SearchResults(results)

    @server.tool(structured_output=True)
    async def read_file(
        repository_id: uuid.UUID,
        path: Annotated[str, Field(min_length=1, max_length=2048)],
        start_line: Annotated[int, Field(ge=1)] = 1,
        end_line: Annotated[int | None, Field(ge=1)] = None,
    ) -> FileResult:
        """Read bounded lines from one active indexed source file."""
        result = await anyio.to_thread.run_sync(
            lambda: run(repository_id, lambda service: service.read_file(
                repository_id, path, start_line, end_line,
            ))
        )
        return result

    @server.tool(structured_output=True)
    async def list_directory(
        repository_id: uuid.UUID,
        path: Annotated[str, Field(max_length=2048)] = "",
    ) -> DirectoryResult:
        """List immediate files and directories from active indexed paths."""
        result = await anyio.to_thread.run_sync(
            lambda: run(repository_id, lambda service: service.list_directory(repository_id, path, report_missing=True))
        )
        return result

    @server.tool(structured_output=True)
    async def get_dependencies(repository_id: uuid.UUID) -> DependenciesResult:
        """Summarize indexed dependency manifests and report unavailable ones."""
        result = await anyio.to_thread.run_sync(
            lambda: run(repository_id, lambda service: service.get_dependencies(repository_id))
        )
        return result

    return server


def main(repository_ids: Sequence[str] = ()) -> None:
    settings = Settings()
    values = repository_ids or settings.mcp_allowed_repository_ids.split(",")
    if not any(value.strip() for value in values):
        raise SystemExit(
            "Pass one or more repository UUIDs to this command or set "
            "MCP_ALLOWED_REPOSITORY_IDS. Find IDs via GET /repositories."
        )
    try:
        allowed = frozenset(uuid.UUID(value.strip()) for value in values)
    except ValueError:
        raise SystemExit(
            "Repository IDs must be valid repository UUIDs (comma-separated in "
            "MCP_ALLOWED_REPOSITORY_IDS)."
        ) from None
    factory = create_session_factory(settings.database_url)
    server = create_mcp_server(
        allowed, factory,
        lambda session: RetrievalService(
            session, EmbeddingClient(settings.ollama_base_url, settings.effective_embedding_model),
        ),
    )
    server.run(
        transport="streamable-http", host="127.0.0.1", port=settings.mcp_port,
        stateless_http=True, json_response=True,
    )


if __name__ == "__main__":
    main(sys.argv[1:])
