# Phase 3.4 validation

For current startup and connectivity guidance, see [Phase 3.4.1](PHASE341_VALIDATION.md). The procedure below records the original external MCP rollout.

## Manual UAT on Windows

Keep the existing private root .env. Run from the repository root in PowerShell.

```powershell
Set-Location 'C:\Users\user\Desktop\Github_RAG'
docker desktop status
# Run docker desktop start if needed.
docker compose up -d --wait postgres
ollama list
# Run ollama serve in its own terminal if the Ollama desktop server is stopped.
```

Run the migration and start the API in another terminal.

```powershell
Set-Location 'C:\Users\user\Desktop\Github_RAG\backend'
python -m alembic upgrade head
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --log-level info
```

Start the worker and React in separate terminals.

```powershell
Set-Location 'C:\Users\user\Desktop\Github_RAG\backend'
python -m app.worker
```

```powershell
Set-Location 'C:\Users\user\Desktop\Github_RAG\frontend'
npm.cmd run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Open [React](http://127.0.0.1:5173) and select a ready repository. If needed, use Add Repository to index https://github.com/pallets/itsdangerous and https://github.com/pallets/markupsafe. Wait for Ready. To start MCP, inspect the repository list and pass your actual UUIDs as positional arguments. The API returns display names such as itsdangerous and markupsafe.

```powershell
Set-Location 'C:\Users\user\Desktop\Github_RAG\backend'
Invoke-RestMethod http://127.0.0.1:8000/health
Invoke-RestMethod http://127.0.0.1:8000/repositories | Format-Table id,name,status
$repoIds = @('REPLACE-WITH-YOUR-REPOSITORY-UUID')
python -m app.mcp.server @repoIds
```

Start with Traditional RAG and ask how Signer.sign appends a signature. Switch to Agentic RAG and ask it to find and explain Signer.sign. Observe tool events, open the citations and execution report, and reload the browser to check history. Ask what runtime dependencies are declared in pyproject.toml to exercise the manifest-backed fallback. Stop generation during an agent tool call and check that no partial assistant message returns on reload. Select a ready repository outside the allowlist to check the unavailable state. Restart MCP with the desired explicit IDs and use Check again. Inspect the API terminal for the same structured agent event names and request IDs. [Swagger](http://127.0.0.1:8000/docs) lists both agent POST endpoints and the availability route.

## Wire contract and React components

| Route | Protocol |
| --- | --- |
| GET /repositories/{id}/agent/availability | JSON with available and reason. Known unavailable reasons include mcp_unavailable, repository_not_allowlisted, and repository_not_ready. |
| POST /repositories/{id}/agent/stream | NDJSON execution records followed by one complete or error record. No agent draft or checkpoint text. |
| POST /repositories/{id}/chat/stream | Existing NDJSON status, delta, checkpoint, complete, and error events. Optional execution metadata on complete. |
| POST /repositories/{id}/agent | Existing final JSON answer with citations and response mode. |
| GET /repositories/{id}/conversation | Each assistant message may include an execution report. Old messages keep their existing shape. |

An execution record contains type=execution and event. Event fields include event, request_id, and elapsed_ms, plus fields specific to the stage. Tool events include iteration, tool, and status=running, ok, or error. Completed calls report duration_ms where available. Eligible events carry bounded numeric argument summaries, evidence or result counts, or error categories. Source paths and model-produced query strings are omitted from tool telemetry. A complete record includes type=complete, text, citations, and execution. An error record has type=error and a safe message. Missing repositories and inactive indexes can fail preflight with HTTP 404 or 409.

App owns repository selection, mode preference, and the request abort controller. The typed ApiClient parses both streams. ChatPanel renders mode, availability, and stop controls. MessageList renders citation chips and the live or saved execution panels. The mode preference is local to the browser. Both modes save to the same backend conversation.

## Metrics and persistence

All server elapsed timings use a monotonic clock. The live server total measures from the start of service execution through persistence and response completion inside the service. It excludes network delivery and HTTP preflight. History retains the duration through citation resolution before commit. Per-operation timings are separate measurements. The UI does not add them into a wall-time estimate.

Planner calls, model adapters, individual MCP tools, fallback and traditional retrieval, evidence counts, retries, tool budget, and citation counts are recorded when those operations occur. Time to first event measures server event creation. Traditional first draft text is observable separately. The first actual model token is unavailable for buffered agent calls, and draft text latency is not a provider token timestamp.

The installed Ollama OpenAI-compatible endpoint returned prompt_tokens and completion_tokens for both the buffered call and the stream usage trailer. The report adds observed counters and shows coverage when some invocations omit usage. Model load, prompt evaluation, generation throughput, and internal queue time are unavailable through the response metadata used here. Missing data is displayed as Unavailable. A provider-supplied zero remains zero.

Migration 0005_message_execution adds one nullable JSON column. Existing messages require no backfill. Downgrading to 0004_background_ingestion removes execution reports while preserving messages, citations, repositories, and indexes. Browser disconnect cancels the producer and blocks writes that have not crossed the commit guard. SQL already committing can finish. The browser reconciles after Stop. Ollama work already running in a synchronous adapter may continue after the browser disconnects.

## Live observations

Headless Edge exercised the production frontend against isolated PostgreSQL/pgvector, the local Ollama models, the original worker, and the Streamable HTTP MCP server. Both repositories indexed at their Phase 3.3 commits. itsdangerous was at 672971d66a2ef9f85151e53283113f33d642dabd and MarkupSafe at 4e111271b1494995708a9e878a10829b5e10c7ba. The browser returned a cited traditional answer, displayed real tool events and a cited Agentic RAG answer in 11.94 s of browser wall time, and showed a distinct cited runtime dependency fallback. PostgreSQL contained one assistant record per request at sequence numbers 2, 4, and 6, each with a report and one citation. Reload restored the three reports and mode preference. The loaded page had no document-width overflow at 390 px. MarkupSafe returned repository_not_allowlisted when only itsdangerous was configured.

Manual visual review and keyboard checks remain separate from the headless exercise. Multi-source completeness still depends on available grounded evidence. Ollama queue diagnosis and Phase 4 benchmarking remain open.

The final API build repeated both requests against the same isolated stack. Traditional chat completed in 7.68 s with one citation and reported 3,511 input tokens and 86 output tokens. The agent completed in 10.33 s with one citation and three reported model invocations. A direct request for the excluded MarkupSafe repository ended with an error event and saved no turn.

## Automated verification

Run the backend commands from backend and the npm commands from frontend.

```powershell
python -m pytest -q
python -m ruff check app/services/agent.py app/services/agent_stream.py app/services/execution.py app/services/chat.py app/services/chat_stream.py app/services/repositories.py app/mcp app/rag/model_usage.py app/rag/completion.py app/rag/tool_planning.py app/api/schemas.py alembic/versions/0005_message_execution.py tests/services/test_agent.py tests/mcp/test_server.py tests/api/test_agent.py tests/rag/test_completion.py
python -m ruff check . --output-format concise
git diff --check
npm.cmd test -- --run
npm.cmd exec -- tsc -b
npm.cmd run build
```

The backend suite passed 174 tests. It covers ordered tool events, fallback reporting, request isolation, history persistence, HTTP disconnect, cancellation during fallback, access denial, and provider usage including zero. The frontend suite passed 44 tests. TypeScript and the production build passed with the existing large-chunk warning. Focused Ruff passed. Repository-wide Ruff reported the same 35 existing findings.
