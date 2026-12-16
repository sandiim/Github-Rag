# Dual-model validation

| Route | Configured model |
| --- | --- |
| Traditional RAG and Agentic RAG fallback | `github-rag-llama3.1:8k` |
| Agentic planning, generation, and comparison verification | `github-rag-qwen:8k` |
| Embeddings | `nomic-embed-text:latest` |

Set `OLLAMA_CHAT_MODEL`, `OLLAMA_AGENT_MODEL`, and `OLLAMA_EMBEDDING_MODEL` in the root `.env`. Per-role values take precedence over `LLM_MODEL` and `EMBEDDING_MODEL`. For a legacy single-model deployment, remove both generation overrides, supply `LLM_MODEL`, and restart FastAPI. To use Llama for both modes with the new configuration, set both generation variables to `github-rag-llama3.1:8k`. Neither switch requires reindexing.

## Start and test in the browser

From the repository root, ensure Ollama is running, list installed models, and start PostgreSQL.

```powershell
ollama list
docker compose up -d postgres
```

Restart an older API from its own terminal before starting this version on the frontend's configured port. In a PowerShell terminal from the repository root:

```powershell
Set-Location .\backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

In another PowerShell terminal from the repository root:

```powershell
Set-Location .\frontend
npm run dev
```

Open [Vite](http://localhost:5173), select MarkupSafe, and switch between Traditional RAG and Agentic RAG. The composer shows the configured model for the selected mode, and the agent mode includes fallback availability and a Qwen latency note. Open a saved answer's report to see the requested and actual routes, configured roles, and the model, duration and reported tokens of each invocation. The API docs are at [port 8000](http://127.0.0.1:8000/docs). The ingestion worker is needed only for new ingestion jobs.

## Ollama lifecycle

The application delegates residency to Ollama. Availability means the model is installed on the configured generation server. Native timing below came from `POST /api/chat` with a short reply, `stream: false`, a six-token limit, and Ollama's existing lifetime settings. Before and after lists came from `/api/ps`. The earlier hardware check found Qwen at 70% CPU and 30% GPU placement on an RTX 4060 Laptop GPU with 8 GiB VRAM.

| Switch or reuse | Wall time | Ollama load duration |
| --- | ---: | ---: |
| Warm Llama | 0.389 s, 0.089 s | 0.008 s, 0.010 s |
| Llama → cold Qwen | 31.284 s | 26.589 s |
| Warm Qwen | 2.575 s | 0.013 s |
| Qwen → cold Llama | 7.876 s | 7.738 s |
| Warm Llama after switch | 0.077 s | 0.008 s |

Ollama evicted the preceding generation model on both measured cold switches. The application issued no unload request. The Ollama log also confirmed a Qwen CUDA initialization failure on a later application request, even though the model was installed and the earlier native load succeeded. The report recorded `llm_http_error` and Llama generated the cited fallback. This observation does not establish the underlying CUDA cause.

## Pinned MarkupSafe validation

The live HTTP sweep used the existing index `49b4fd8d-d881-4aa8-b9d4-6cb349271315` at commit `4e111271b1494995708a9e878a10829b5e10c7ba`. It ran on an isolated API at port 8021 using ordinary conversation persistence. The following commands work against a restarted API on port 8000. Both model checks and agent MCP availability can be inspected without inference.

```powershell
$api = 'http://127.0.0.1:8000/repositories'
$repo = "$api/d6ae7aca-c832-47e3-b2a7-038dd131dc5e"
Invoke-RestMethod "$api/model-availability"
Invoke-RestMethod "$repo/agent/availability"
$body = @{ question = 'What is the main purpose of MarkupSafe?' } | ConvertTo-Json -Compress
Invoke-RestMethod "$repo/chat/stream" -Method Post -ContentType 'application/json' -Body $body
Invoke-RestMethod "$repo/agent/stream" -Method Post -ContentType 'application/json' -Body $body
```

| Question | Requested → actual | Model invocations and reported tokens | MCP tools | Result |
| --- | --- | --- | --- | --- |
| List the files. | Agent → agent | None | `list_directory` | PASS. 0.191 s. Eleven indexed root entries with pinned links. |
| What is the main purpose of MarkupSafe? | Traditional → traditional | Llama 3,279 / 134 | None | PASS. 10.312 s. Correct purpose and verified README citation. |
| What is the main purpose of MarkupSafe? | Agent → `rag_fallback` | Qwen planner failed at 41.108 s, no tokens reported. Llama answer took 13.945 s, 3,279 / 134 tokens. | None | PASS for cross-model fallback. 59.645 s. `llm_http_error`, correct purpose and verified README citation. |
| Explain how escape() works. | Agent → `rag_fallback` | Qwen planner 7,209 / 207. Llama answer 2,690 / 230 in 22.070 s. | `search_code × 3 → read_file` | PASS through fallback. 144.896 s. The agent's evidence gate skipped Qwen synthesis and recorded `insufficient_agent_evidence`. Llama explained the fast path, `__html__`, and escape mappings with three verified citations. |
| Does MarkupSafe use a C extension? What happens when it is unavailable? | Agent → `rag_fallback` | Qwen planner and answer 8,207 / 391. Llama answer 3,446 / 62 in 18.586 s. | `search_code → read_file → read_file` | Core answer correct at 200.416 s. `insufficient_agent_evidence`. `setup.py` supports the Python fallback. The additional README citation does not explain the extension, and “other operations” is unsupported. |
| What is the difference between escape() and escape_silent()? | Agent → agent | Qwen planner and answer 3,514 / 202 | `search_code` | PASS. 106.938 s. Correct `None` distinction and two verified source spans. The existing comparison classifier did not trigger the optional verifier for this wording. |
| How does this repository deploy Kubernetes pods? | Agent → `rag_fallback` | Qwen planner 7,038 / 179. Llama skipped locally. | `list_directory → search_code × 3` | PASS for abstention. 75.044 s. `insufficient_agent_evidence`, no citations, and no generation after both evidence gates rejected unrelated source. |

The inputs and outputs above are provider-reported token counts, summed by model. All nine emitted line citations across the sweep returned GitHub HTTP 200 and matched the indexed inclusive ranges at the pinned commit. A matched citation confirms provenance. The C-extension answer still illustrates why claim relevance requires separate evaluation.

Headless Edge opened the real frontend against the validation API, switched modes, and confirmed the normal model labels, context, fallback label, and visible saved timeline with both aliases. The Traditional and Agentic submission routes were exercised through live HTTP. The missing-Qwen browser regression confirmed that the draft survives switching and can still be submitted to Traditional RAG.

## Verification commands

```powershell
# From backend
python -m pytest -q
ruff check app/core/settings.py app/rag/ollama.py app/rag/completion.py app/services/agent.py app/services/execution.py app/services/chat.py app/services/chat_stream.py app/services/agent_stream.py app/api/schemas.py tests/test_settings.py tests/services/test_agent.py tests/rag/test_completion.py tests/rag/test_ollama.py tests/mcp/test_server.py
ruff check --ignore B008,UP043,LOG015 app/api/dependencies.py app/api/repositories.py app/mcp/server.py app/worker.py

# From frontend
npm test -- --run
npm run build

# From the repository root
git diff --check
```

The overlap regression put both completion adapters in flight together and asserted that their outgoing model names and thinking policies stayed isolated. The native residency probes and live streaming sweep were deliberately sequential. A supplemental overlapping HTTP test used the buffered `/agent` inventory and `/chat` purpose routes in the same MarkupSafe conversation. Both returned HTTP 200 in 0.920 s and 23.258 s, respectively. They saved two contiguous turns. The inventory invoked neither model, and the Traditional answer recorded a Llama invocation and returned one citation. This overlap does not measure simultaneous Qwen and Llama generation.

Verification passed with 202 backend tests, 47 frontend tests, the TypeScript production build, focused Ruff, and `git diff --check`. The targeted wiring-file Ruff run excluded existing `B008`, `UP043`, and `LOG015` findings. Full backend Ruff reported 35 existing findings. The upstream Starlette warning and Vite chunk-size warning remain.
