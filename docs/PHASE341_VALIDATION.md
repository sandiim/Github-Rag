# Phase 3.4.1 MCP lifecycle and availability

The pre-change frontend test reproduced the reported behavior. Selecting Agentic RAG while MCP was offline disabled the entire composer, including its textarea. Traditional RAG already skipped the agent availability check once selected. The fix keeps drafts editable and blocks only submission in an unavailable Agentic RAG session. The mode control preserves the draft. The user can select Traditional RAG while an agent request drains, with that request retaining its original mode.

The browser distinguishes a repository without an active index, a temporary availability check, a missing repository, an explicit policy denial, an MCP connection failure, and an MCP timeout. Retry Connection opens a fresh check. Switching repository or mode refreshes the relevant status. A fallback caused by a connection failure during an agent run remains visible in that run's report.

## Start the local app

Keep the existing private .env settings for PostgreSQL, GitHub, and Ollama. Run the following from Windows PowerShell. Use a terminal for each long-running process.

```powershell
# Terminal 1, repository root
Set-Location 'C:\Users\user\Desktop\Github_RAG'
docker compose up -d --wait postgres
ollama list
# If Ollama is stopped, start it in its own terminal with ollama serve.

# Terminal 2, API
Set-Location 'C:\Users\user\Desktop\Github_RAG\backend'
python -m alembic upgrade head
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --log-level info

# Terminal 3, indexing worker
Set-Location 'C:\Users\user\Desktop\Github_RAG\backend'
python -m app.worker

# Terminal 4, browser frontend
Set-Location 'C:\Users\user\Desktop\Github_RAG\frontend'
npm.cmd run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Use [React](http://127.0.0.1:5173) to add a repository and wait for Ready. Choose Agentic RAG and ask a repository question. The default managed mode requires no MCP terminal or UUID setup. Existing migration 0005_message_execution is still required. This phase adds no migration.

The API liveness URL is [health](http://127.0.0.1:8000/health). For the selected repository, GET /repositories/{id}/agent/availability checks MCP session setup and current authorization. API logs and execution reports show tool calls, durations, completion, and fallback codes.

In the optional external debugging mode, set MCP_MODE=external before launching the API. In another backend terminal, run python -m app.mcp.server with the explicit UUIDs allowed in the CLI. Restart the CLI and use Retry Connection to see reconnection. Leave MCP_MODE unset or set it to managed for ordinary UAT. If a deliberate operator UUID restriction is configured, a newly indexed repository outside that list remains denied.

See [ADR 0011](decisions/0011-api-managed-mcp.md) for the lifecycle comparison and policy. Managed MCP runs inside the single-user API. It has no independent listener or restart manager. A browser retry can recover from a failed SDK session. A failed API process still requires restarting the API.

## Live browser verification

Headless Edge ran the production frontend against an isolated pgvector database, the existing ingestion worker, and local Ollama. FastAPI started with an empty repository library. The managed service was initialized before ingestion. Both public test repositories were imported without changing the process or supplying repository IDs to managed MCP.

| Scenario | Observation |
| --- | --- |
| Fresh managed index | itsdangerous became authorized after ingestion. The browser completed an Agentic RAG response with live MCP tool activity and a citation. Reload restored the execution report. |
| External MCP offline | The browser displayed the connection issue. The textarea accepted a draft and Agentic Send was blocked. Switching to Traditional RAG retained the draft and sent it successfully. |
| External MCP restart | Starting the optional CLI and choosing Retry Connection enabled Agentic RAG. Stopping it and retrying blocked Agentic Send again. Restarting it and retrying restored Agentic Send and preserved the draft. |
| External allowlist denial | A ready MarkupSafe index outside the CLI allowlist had a distinct denied message. The direct agent route returned 403 and stored no turn. |

The temporary database and test processes were isolated from the regular application. Existing cancellation and stream behavior are covered by deterministic regression tests. A physical-device or visual audit was outside this validation.

## Automated verification

Backend: python -m pytest -q passed 176 tests. Frontend: npm.cmd test -- --run passed 45 tests. npm.cmd exec -- tsc -b, npm.cmd run build, and git diff --check passed. Focused Ruff passed on the MCP, agent, app lifecycle, settings, completion clients, and related regression tests. Repository-wide Ruff still reports the same 35 findings. The frontend build retains the existing bundle-size warning.
