# Expose read-only repository tools through local MCP

The default transport and allowlist source are updated by [ADR 0011](0011-api-managed-mcp.md). The explicit allowlist and loopback listener below still apply to the standalone CLI.

## Decision

Expose `search_code`, `read_file`, `list_directory`, and `get_dependencies` through a local Streamable HTTP MCP server. Keep `RepositoryToolService` as the shared implementation so MCP does not duplicate retrieval, database queries, repository access, or output limits. Pin the official Python SDK as `mcp==2.3.0` and provide a reusable async client for tool discovery, argument validation, invocation, timeouts, structured failures, and session cleanup.

Bind the initial server to `127.0.0.1` and require an explicit repository UUID allowlist supplied by command-line arguments or `MCP_ALLOWED_REPOSITORY_IDS`. Check that allowlist server-side before opening a database session. Run the synchronous SQLAlchemy and retrieval services from async handlers through a worker thread, with one scoped session per call.

## Rationale

MCP gives later orchestrators, including LangGraph, a standard tool boundary without replacing the existing RAG pipeline. Reusing the Phase 1 service preserves active-index isolation, canonical source metadata, citation-compatible line ranges, and the existing hybrid `RetrievalService.retrieve()` implementation. A local-only allowlist avoids treating model-generated repository IDs as authorization.

## Tradeoffs

The MCP server is a separately started local process. `search_code` needs PostgreSQL and the configured Ollama embedding endpoint; the other tools need PostgreSQL. Tools read the active snapshot at call time rather than accepting a pinned index version, so a future multi-step agent must detect commit or index changes. The endpoint has no public authentication and must not be exposed beyond the local machine in this phase.
