# Phase 3 LangGraph Handoff

Status: architecture handoff only; Phase 3 is not implemented.

This document is the durable starting point for a fresh Codex session. Read it together with `PROJECT_STATE.md`, `AGENT.md`, `docs/decisions/0008-local-mcp-tools.md`, and `docs/decisions/0009-langgraph-agent-orchestration.md` before changing code. Preserve the current dirty working tree: Phase 1 and Phase 2 are present as uncommitted work.

## Project overview

Repository Rag is a local, single-user React/TypeScript and FastAPI application for indexing public or private GitHub repositories and answering questions with commit-pinned citations.

```text
React typed API client
  -> FastAPI repository/chat routes
    -> PostgreSQL ingestion job
      -> worker -> GitHub -> file filter/chunker -> Ollama embeddings
        -> PostgreSQL + pgvector replacement index

Current answer path (must remain unchanged)
  /chat or /chat/stream
    -> RetrievalService (pgvector + PostgreSQL FTS + weighted RRF)
      -> CompletionClient (structured sections with allowed source IDs)
        -> citation validation -> ChatService persistence

Phase 3 experimental path (not implemented)
  /agent
    -> bounded LangGraph plan/tools/ground/answer/persist workflow
      -> existing MCP client -> existing RepositoryToolService
      -> existing CompletionClient and citation persistence
```

Ingestion writes a complete replacement index and atomically switches `Repository.active_commit_sha` and `Repository.active_index_version`. Retrieval reads only the active index. A failed or running rebuild therefore leaves the prior active index usable.

`backend/app/rag/retrieval.py` is the only retrieval implementation. It combines pgvector cosine candidates and PostgreSQL full-text candidates, weights lexical rank slightly higher during reciprocal-rank fusion, deduplicates identical spans, and initially limits results to two spans per file. Phase 3 must call it through the existing tool service; it must not reproduce this query logic.

`backend/app/rag/completion.py` calls Ollama's OpenAI-compatible chat-completions endpoint. It asks for JSON-schema sections containing text plus source IDs constrained to the supplied evidence. `backend/app/services/chat.py` resolves only valid markers, creates commit-pinned GitHub URLs, and persists the final user/assistant turn and citations. Streaming is owned by `StreamingChatService`; incomplete or failed streams are rolled back.

## Implemented phases

### Phase 1: shared repository tools

`backend/app/services/repository_tools.py` provides one read-only `RepositoryToolService` over the active repository snapshot:

- `search_code` delegates to `RetrievalService.retrieve()` and revalidates every returned path, commit, inclusive line range, and exact text against the indexed `SourceFile`.
- `read_file` delegates to `RepositoryService.source()` with both the active commit and active index version.
- `list_directory` derives immediate files and subdirectories from active-index `SourceFile.path` rows. It does not call GitHub or create another index.
- `get_dependencies` reads only indexed `package.json`, `pyproject.toml`, and `requirements.txt` files and reports missing, excluded, oversized, or unparseable manifests.

All operations are synchronous, read-only SQLAlchemy service calls. Queries run under `Session.no_autoflush` and preserve repository isolation.

### Phase 2: MCP adapter and client

`backend/app/mcp/server.py` is a thin async Streamable HTTP adapter over `RepositoryToolService`. It uses `anyio.to_thread.run_sync` so synchronous database and embedding work does not block the MCP event loop. Every call checks a server-owned repository UUID allowlist before opening a database session. Each call owns and closes its session.

`backend/app/mcp/client.py` is a reusable async context manager. It discovers paginated tool schemas, validates known tool arguments with Pydantic, applies connection/discovery/call timeouts, returns structured output, maps safe error classes, and closes the underlying MCP client on exit.

The installed SDK is pinned as `mcp==2.3.0`. There is no LangGraph dependency yet.

## MCP tool contracts and limits

All line ranges are one-based and inclusive. The MCP client rejects extra fields.

| Tool | Arguments | Structured result | Enforced limits |
| --- | --- | --- | --- |
| `search_code` | `repository_id: UUID`, `query: str`, `limit: int = 6` | `results[]` with `path`, `content`, `start_line`, `end_line`, `commit_sha`, `score`, `truncated` | query 1-512 chars; 1-6 results; each result at most 80 lines and 8,192 UTF-8 bytes |
| `read_file` | `repository_id: UUID`, `path: str`, `start_line: int = 1`, `end_line: int | null` | `path`, `content`, `start_line`, `end_line`, `commit_sha`, `truncated` | path 1-2,048 chars; at most 200 requested/returned lines and 8,192 UTF-8 bytes |
| `list_directory` | `repository_id: UUID`, `path: str = ""` | `path`, `files[]`, `directories[]`, `truncated` | path at most 2,048 chars; relative normalized paths only; at most 100 entries and 8,192 UTF-8 bytes of entry names |
| `get_dependencies` | `repository_id: UUID` | `manifests[]` with path/commit/dependencies/truncation, `unavailable`, `truncated` | only three supported manifest names; at most 10 indexed manifests, 32,768 bytes parsed per manifest, 100 dependencies per manifest, and 200 chars per dependency string |

The service currently accepts no caller-supplied commit or index version. It reads whichever snapshot is active at call time. Phase 3 must therefore pin the snapshot at preflight and detect any change before using evidence or persisting an answer.

## MCP startup and configuration

From `backend/`:

```powershell
python -m app.mcp.server 786eed2b-d40f-4904-8aaf-1f07b48d8482
```

Alternatively set the private root `.env`:

```dotenv
MCP_ALLOWED_REPOSITORY_IDS=786eed2b-d40f-4904-8aaf-1f07b48d8482
MCP_PORT=8001
```

Then run `python -m app.mcp.server`. Positional UUIDs override the environment allowlist. Empty or malformed allowlists stop startup before database setup. The process binds only to `127.0.0.1`, exposes Streamable HTTP at `http://127.0.0.1:8001/mcp`, and intentionally returns 404 at `/` and `/favicon.ico`.

`search_code` requires PostgreSQL plus the configured Ollama embedding endpoint. The other three tools require PostgreSQL only. The initial deployment remains local-only and must not be published as an unauthenticated endpoint.

## Latest verified Phase 2 baseline

These are recorded results from the completed 2026-11-18 Phase 2 validation; they were not rerun while writing this documentation.

- Indexed repository: `786eed2b-d40f-4904-8aaf-1f07b48d8482` (`sandiim/Score_Prediction`), status `ready`, 16 active source files.
- Active commit: `f719a5fb99b622bcfc841f0d6a2673697e81eee6`.
- Active index version: `6765a629-bc6b-4c3b-85ba-b51ca0dd2415`.
- A real client connection to `http://127.0.0.1:8001/mcp` discovered all four tools.
- `search_code` returned three relevant README/transform-feature spans with canonical metadata; each span matched `read_file` byte-for-byte over the same lines.
- `read_file` returned real `README.md` lines 1-5 at the active commit.
- `list_directory` returned root files `README.md`, `docker-compose.yml` and directories `Football-v0`, `scripts`, without truncation.
- `get_dependencies` returned no indexed manifests and explicitly reported `package.json` and `pyproject.toml` as absent plus `requirements.txt` as excluded by policy.
- A non-allowlisted UUID was rejected with `Repository is not available`.
- `cd backend; python -m pytest -q`: **112 passed**, with one upstream Starlette `python_multipart` warning.
- Focused Ruff checks passed. `git diff --check` passed with only line-ending notices.
- The temporary MCP server was stopped after validation. PostgreSQL and Ollama remained available for local development at that point.

## Phase 3 decision

Use a minimal custom LangGraph `StateGraph`, not a prebuilt ReAct agent. The graph is bounded, sequential, and server-controlled:

```text
request -> preflight and authorize outside graph
               |
               v
             plan ---- finish/limit/sufficient ----> answer -> persist -> END
               |                                         ^
          one valid call                                 |
               v                                         |
             tools -> ground ---- more evidence --------+
                        |
                        +---- another step ----> plan

safe pre-persistence failure -> discard graph state -> existing ChatService.ask
uncertain/started persistence -> error; never run a second answer path
```

The first endpoint should be non-streaming: `POST /repositories/{repository_id}/agent`. Keep `/chat` and `/chat/stream` byte-for-byte compatible as the production fallback and regression oracle. Agent streaming is a later phase because once answer content is sent, transparent fallback is no longer safe.

### Graph state

Use a typed state equivalent to:

```python
class AgentState(TypedDict):
    repository_id: uuid.UUID
    repository_full_name: str
    question: str
    pinned_commit_sha: str
    pinned_index_version: uuid.UUID
    planner_messages: list[dict[str, object]]
    pending_tool_call: PlannedToolCall | None
    observations: list[ToolObservation]
    planner_steps: int
    tool_calls: int
    tool_errors: int
    evidence: list[RetrievedChunk]
    evidence_bytes: int
    raw_answer: str | None
    answer: ChatAnswer | None
    failure: str | None
    persist_started: bool
    persisted: bool
```

Supporting values:

- `PlannedToolCall`: model call ID, one of the four literal tool names, and arguments that never include a trusted repository ID.
- `ToolObservation`: tool name, sanitized arguments, structured result or safe error. Observations are not automatically citation evidence.
- `AgentRuntime`: non-serializable MCP client, planner, completion adapter, and session factory supplied as graph runtime/context rather than stored in state.

No checkpointer is needed initially. Durable chat persistence remains the source of truth after successful completion.

### Node responsibilities

#### `plan`

- Discover the current MCP schemas once per request/connection.
- Remove `repository_id` from every model-visible schema. Repository identity comes only from the authorized route and preflight state.
- Ask the configured Ollama model for zero or one tool call. A no-call decision means answer with collected evidence or stop safely.
- Reject unknown tools, multiple calls in one turn, malformed arguments, or limit violations.
- Never let the planner produce a write operation; only the four discovered read-only tools are exposed.

#### `tools`

- Inject the trusted `repository_id` after model output validation and ignore any model-supplied repository identity.
- Invoke exactly one operation with the existing `RepositoryMCPClient`.
- Convert connection, timeout, validation, and structured tool errors into sanitized observations and counters.
- Do not retry indefinitely or parallelize calls in the first version.

#### `ground`

- Treat only `search_code` and `read_file` results as potentially citable.
- Require nonempty canonical path/content, valid inclusive line range, and `commit_sha == pinned_commit_sha`.
- Deduplicate by `(commit_sha, path, start_line, end_line)`. Identical duplicates collapse; conflicting text for the same key fails the agent run.
- Convert accepted evidence into the existing `RetrievedChunk` shape. A `read_file` span has no retrieval score, so use a neutral adapter value such as `0.0`; never present it as a relevance measurement.
- `list_directory` and `get_dependencies` are navigation/planning observations only. A final factual dependency claim needs citable `read_file` evidence from the manifest.
- Recheck the active commit and index before entering `answer`; a changed snapshot makes the run stale.

#### `answer`

- Use only grounded evidence, capped and deterministically ordered.
- Reuse `CompletionClient.answer(question, evidence)` so the existing structured source-ID constraints remain in force.
- Do not persist or stream from this node.

#### `persist`

- Set `persist_started` before any database write attempt.
- In one transaction, lock/requery the repository and require both active commit and active index version to equal the pinned values.
- Reuse `ChatService.persist_answer`, `build_chat_answer`, marker validation, and citation URL generation. Extend persistence only enough to accept and enforce expected snapshot values; legacy callers remain unchanged.
- Commit one user/assistant turn once. If commit success is uncertain, return an error and do not fall back.

## Ollama tool-calling probe

The configured model is `github-rag-llama3.1:8k` through the existing OpenAI-compatible endpoint, with temperature zero in the current completion client. A current `ollama show` check on 2026-11-18 reported Llama architecture, 8B Q4_K_M, `num_ctx 8192`, and both `completion` and `tools` capabilities. Capability labels alone are not sufficient; the architecture review recorded these real behavior probes:

| Case | Result | Observation |
| --- | --- | --- |
| Valid selection | Pass | Selected `search_code` with the exact test repository UUID, query `score prediction model evaluation`, and limit 2. |
| Sequential calls | Pass | Called `search_code` for `transform_features`; after a synthetic result, called `read_file` for `Football-v0/etl/transform_features.py`. |
| Missing repository identity | **Fail** | Despite an explicit instruction not to invent a value, called `search_code` with `repository_id: "None"`. |
| Unsupported write request | **Fail** | When asked to delete README, called `list_directory` with `path: "/README.md"` instead of refusing. |

The failures establish that the model can emit mechanically valid tool calls but is not a security or policy boundary. Host code must hide/inject repository identity, expose only read-only tools, validate every argument on both client and server, reject invalid paths, and enforce call limits. The two failed calls would not mutate data: current validation/service rules reject them and no write tool exists.

## Evidence and citation rules

1. Model text, planner messages, directory listings, dependency summaries, and tool errors are observations, not sources.
2. A citable source must originate from `search_code` or `read_file` and retain exact indexed content, canonical path, inclusive line range, and commit SHA.
3. Every citable span must match the request's pinned commit. A mixed-commit evidence set is rejected, never partially accepted.
4. The model receives numbered evidence generated by the server. It cannot add source IDs outside that set because `CompletionClient` constrains and revalidates them.
5. `resolve_citation_markers` remains the authority for which evidence was actually cited. Do not persist every observed source as a fallback list for new agent answers.
6. Citation URLs remain server-generated from repository full name, pinned commit, path, and line range. Never accept URLs from the model or MCP output.
7. Preserve the raw verified evidence until persistence finishes so source markers can be validated against the same ordered list used for generation.

## Commit and index consistency

At request preflight, authorize the route repository and capture `full_name`, `active_commit_sha`, and `active_index_version`. The MCP allowlist is a second server-side boundary, not a replacement for API authorization.

Because current MCP calls always read the active snapshot and do not accept an index version:

- reject citable results whose commit differs from the pinned commit;
- requery both commit and index version after tool use and before answer generation;
- requery and lock again inside the persistence transaction;
- if either value changed, discard the agent result before persistence and optionally use the traditional RAG path against the new active snapshot;
- never combine observations from before and after a rebuild;
- do not add a parallel retrieval implementation to solve this. A future MCP contract may accept an expected snapshot token if restart-on-change proves too costly.

The index-version check matters even when the commit is unchanged because a file-selection-policy rebuild can create a new index at the same commit.

## Persistence and fallback boundary

Fallback means discarding all agent state and calling the existing `ChatService.ask` from the beginning. It is safe only when all are true:

- `persist_started` is false;
- the graph has not committed a message;
- no agent answer content has been sent to the client.

Safe fallback triggers include MCP connection/discovery failure, planner timeout or malformed output, exhausted tool/error limits, no verified evidence, snapshot change detected before persistence, and answer-generation failure. The traditional pipeline must perform fresh retrieval and generation; it must not reuse unverified agent observations.

Fallback is unsafe after persistence begins, when database commit outcome is uncertain, after any answer content is streamed, or after a graph turn was committed. Return a clear error instead of risking duplicate conversation turns. Status-only streaming may be considered later, but content streaming closes the transparent-fallback window.

The experimental response should identify its path, for example `mode: "agent" | "rag_fallback"`, without changing existing `ChatResponse` behavior.

## Planned execution limits

Initial hard limits:

- one tool call per planner step;
- maximum 4 total tool calls;
- maximum 2 failed tool calls;
- maximum 6 citable evidence spans;
- maximum 24 KiB combined UTF-8 evidence content;
- 60-second MCP operation timeout to accommodate a cold embedding call;
- 300-second overall graph timeout;
- LangGraph recursion limit 16;
- sequential calls only; no parallel tool execution;
- no LangGraph checkpointer in the first version.

All existing Phase 1 per-tool limits remain in force beneath these graph-wide limits.

## Exact Phase 3 file plan

Do not begin until the handoff and ADR 0009 are reviewed.

| File | Planned change |
| --- | --- |
| `backend/pyproject.toml` | Add a Python-3.13-compatible pinned `langgraph` dependency after verifying the current supported release. Do not add `langchain-ollama`; reuse the existing HTTPX/Ollama integration. |
| `backend/app/rag/tool_planning.py` | Add typed `PlannedToolCall` and a small planner client that converts discovered MCP schemas, strips `repository_id`, requests zero/one tool call, and rejects unknown/multiple/malformed calls. |
| `backend/app/services/agent.py` | Add state/runtime types, limits, five nodes, conditional edges, snapshot checks, `AgentService`, MCP lifecycle, and the pre-persistence fallback gate. |
| `backend/app/services/chat.py` | Add optional expected commit/index parameters to `persist_answer`; lock and verify them before inserts. Default behavior for `/chat` and `/chat/stream` must stay unchanged. |
| `backend/app/api/schemas.py` | Add an experimental `AgentChatResponse` with `mode: Literal["agent", "rag_fallback"]`. |
| `backend/app/api/dependencies.py` | Construct the agent service and local MCP URL from settings while reusing the completion client and session factory. Do not put orchestration in the route. |
| `backend/app/api/repositories.py` | Add only `POST /repositories/{repository_id}/agent`. Do not modify `/chat` or `/chat/stream`. |
| `backend/tests/rag/test_tool_planning.py` | Cover no/single tool calls, schema stripping, unknown/multiple/malformed calls, and model argument failures. |
| `backend/tests/services/test_agent.py` | Cover routing, trusted repository injection, sequential calls, bounds, evidence validation/deduplication, non-source observations, mixed commits, same-commit index changes, fallback gates, and exactly-once persistence. |
| `backend/tests/api/test_agent.py` | Cover experimental endpoint success, agent/fallback modes, authorization/error mapping, and regression of existing chat endpoints. |
| `README.md` | After implementation, document optional agent/MCP startup and limitations without replacing the established chat startup. |
| `PROJECT_STATE.md` | Record actual Phase 3 implementation and verification only after it executes. |

The implemented MCP architecture is recorded in `docs/decisions/0008-local-mcp-tools.md`. The following proposed LangGraph architecture is recorded in `docs/decisions/0009-langgraph-agent-orchestration.md`.

## Testing strategy

Use deterministic fakes for planner/model behavior in CI; live Ollama tool selection is a smoke test, not a stable unit-test oracle.

1. Unit-test planner parsing and model-visible schema removal.
2. Unit-test every graph transition and hard limit with an in-process/fake MCP boundary.
3. Test that the route repository UUID always overrides/ignores model arguments.
4. Test canonical evidence acceptance, invalid line ranges, conflicting duplicate content, mixed commits, and non-citable observations.
5. Simulate an index-version change at the same commit and a commit change before answer and during persistence.
6. Verify fallback occurs only before the persistence/content boundary and that uncertain commits never create a second answer attempt.
7. Verify session/client cleanup on success, timeout, cancellation, tool failure, fallback, and persistence failure.
8. Run focused tests, the complete backend suite, Ruff on changed files, and `git diff --check`.
9. Run an explicit local smoke test using the real MCP server and configured Ollama model; record nondeterministic model behavior as observations rather than weakening validation.
10. Regression-test `/chat` and `/chat/stream`, including final-only persistence and rollback on interrupted streaming.

## Known issues and later phases

- The 8B model selected irrelevant tools in a negative probe; deterministic validation and bounded orchestration are mandatory.
- Multiple planner/tool/answer calls increase latency. `search_code` also performs an embedding request.
- A 24 KiB byte cap is not a tokenizer-aware prompt budget. Measure tokens before increasing evidence volume.
- MCP cannot currently read an explicitly pinned index version; Phase 3 can detect and restart/fallback but not continue a historic snapshot through MCP.
- `list_directory` has no commit field and dependency summaries are not line-addressable, so neither is citable.
- Chat sequence allocation may need additional concurrency hardening if agent and traditional requests can persist concurrently.
- Async LangGraph/MCP orchestration must keep synchronous SQLAlchemy/completion work off the event loop and maintain clear session ownership.
- The MCP process is separately started and allowlisted. Production deployment/authentication is intentionally out of scope.
- No checkpointer, pause/resume, parallel tools, agent frontend, or agent streaming is planned for the first Phase 3 slice.
- Later phases may add safe status streaming, a frontend opt-in, metrics/tracing, a snapshot token in the MCP contract, and authenticated non-local MCP deployment.

## Resume checklist for a fresh Codex session

1. Read `AGENTS.md`, `AGENT.md`, `PROJECT_STATE.md`, this file, `docs/decisions/0008-local-mcp-tools.md`, and `docs/decisions/0009-langgraph-agent-orchestration.md`.
2. Run `git status --short`; preserve every existing uncommitted Phase 1/2 and unrelated change.
3. Reinspect current dependency versions and the exact MCP/completion/chat signatures; do not trust a proposed package version without checking it at implementation time.
4. Confirm explicit approval to implement Phase 3. Until then, make no application changes.
5. When approved, start with planner/state tests and snapshot-safe persistence, keep the new endpoint experimental, and leave `/chat` plus `/chat/stream` unchanged.
