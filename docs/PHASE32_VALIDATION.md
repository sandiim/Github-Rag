# Phase 3.2 live validation

This record covers the local run on 2026-12-05. It uses the existing Ollama models, PostgreSQL/pgvector, FastAPI, and the local MCP server. It does not publish data or change the public API.

## Reproduce

From the repository root, with the private `.env` already configured:

```powershell
docker compose up -d postgres
cd backend
alembic upgrade head
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

In another terminal, from `backend`, run `python -m app.worker`. Enqueue the two public repositories through `POST /repositories` using `{"url":"https://github.com/pallets/itsdangerous"}` and `{"url":"https://github.com/pallets/markupsafe"}`. Wait until both ingestion jobs report `completed`. Start MCP from `backend` with the UUIDs returned by the API:

```powershell
python -m app.mcp.server 04a7c692-7228-4137-b95c-8cc67b131a81 42677f09-e734-463a-8e60-7fb814fab676
```

The UUIDs above are from this local database; use the IDs returned by your own API on a fresh database. Then run:

```powershell
python -m scripts.phase32_live_probe <itsdangerous-uuid> 672971d66a2ef9f85151e53283113f33d642dabd
python -m scripts.phase32_concurrency_probe <itsdangerous-uuid> <markupsafe-uuid>
python -m scripts.phase32_concurrency_probe <itsdangerous-uuid> <markupsafe-uuid> --case agent_chat_same
python -m pytest -q
ruff check app/services/agent.py app/rag/tool_planning.py app/services/chat.py tests/services/test_agent.py tests/services/test_chat.py tests/rag/test_tool_planning.py scripts/phase32_live_probe.py scripts/phase32_concurrency_probe.py
ruff check . --output-format concise
git diff --check
```

The concurrency probe sends at most two requests at once. It checks response status, message deltas, contiguous sequence numbers, repository-scoped citation paths and commit URLs, and PostgreSQL sessions idle in a transaction. It exits nonzero when a check fails. The live probe checks every citation URL's HTTP status and compares its indexed line slice with the raw file at the pinned commit. It does not score answer relevance automatically.

## Repositories and observations

| Repository | Pinned commit | Active files | Active chunks |
| --- | --- | ---: | ---: |
| `pallets/itsdangerous` | `672971d66a2ef9f85151e53283113f33d642dabd` | 28 | 46 |
| `pallets/markupsafe` | `4e111271b1494995708a9e878a10829b5e10c7ba` | 26 | 37 |

The five `itsdangerous` question runs all returned HTTP 200 with `rag_fallback`: structure 21.957 s, `Signer.sign` 12.474 s, dependencies 10.432 s, two-source explanation 11.807 s, and absent Kubernetes manifests 22.015 s. Each returned citation used the pinned commit; GitHub and raw source requests returned 200; cited indexed line slices matched the raw files. A separate successful real-repository agent citation to `src/itsdangerous/signer.py` lines 71-150 also returned GitHub/raw HTTP 200 and matched remote lines.

Observed safe agent events showed distinct fallback causes. One structure request selected `list_directory` repeatedly, reached four calls with zero citable spans, then fell back. Other requests logged `planner_invalid_arguments`, including one after `search_code` had found six spans. These are confirmed causes for the new runs; the exact cause of the uninstrumented 83.107-second Phase 3.1 request remains unknown. The event stream records request UUID, repository UUID, commit and index, each planner/answer/fallback-answer LLM duration, decisions, tool names/status/duration, evidence count, final citation count, fallback reason, mode, and total duration. It excludes prompts, source content, credentials, and tool arguments.

The dependency answer was incorrect: it called `pypy311`, `style`, `typing`, and `docs` runtime dependencies, while the pinned `[project]` metadata has no `dependencies` field. The absent-manifests answer listed unrelated repository features and did not answer that no Kubernetes manifests were found. Citation validity alone did not make these answers relevant or factual. No prompt or model change was made from these five samples.

## Two-request overlap

| Case | First run | Result |
| --- | ---: | --- |
| Traditional + traditional, same conversation | 17.703 s | Both 200; four new messages, contiguous sequences, valid citations; zero idle transactions. |
| Agent + traditional, same conversation | 189.900 s | Agent 200 via `rag_fallback`; traditional 500 after Ollama `ReadTimeout`; two new messages. |
| Agent + agent, same conversation | 25.048 s | Both 200 in `agent` mode; four new messages, contiguous sequences, valid citations; zero idle transactions. |
| Agent + traditional, different conversations | 30.676 s | Both 200; each repository gained one turn; citations stayed within their own repository. |

The mixed pair's planner timed out at about 60 s after two successful `search_code` calls; traditional completion timed out at about 180 s. This is a shared local Ollama resource/timeout limitation, not evidence of a message-sequence collision. The first mixed run briefly showed one session idle in a transaction. A deterministic regression confirmed `ChatService.ask` held its read transaction during model generation. It now rolls back that read transaction before completion and rechecks the pinned commit/index under a repository row lock before persisting. The focused mixed rerun still had the Ollama timeout (188.367 s, agent 200/fallback, traditional 500), but showed **zero** idle transactions. Traditional + traditional passed again after the fix in 13.240 s with contiguous sequences and zero idle transactions.

These are small local observations, not throughput benchmarks or proof that sequence allocation is safe under every interleaving. The real GitHub indexes remain in the local Docker volume for follow-up work.
