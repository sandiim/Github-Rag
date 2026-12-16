# Local Qwen validation

This report describes the earlier single-model trial. The current app uses separate model settings. For current startup and rollback commands, use [dual-model validation](DUAL_MODEL_VALIDATION.md).

The installed base model is `qwen3.8:27b` (`aaee06c39dcf`). Ollama 0.40.19 describes it as 27.3B parameters, Q4_K_M, with a native context limit of 262,144 and support for native tools and thinking. The application alias is `github-rag-qwen:8k` (`b63ce19c50c2`). Its Modelfile uses the installed weights, retains the native renderer and tool parser, and sets `num_ctx 8192`, `temperature 0`, and `seed 42`. Creation reused existing layers.

The RTX 4060 Laptop GPU reported 8,188 MiB total. The machine had about 31.7 GiB of physical RAM, with 12.1 GiB initially free. At 8K, `ollama ps` reported 70% CPU and 30% GPU placement. Ollama offloaded 17 of 66 layers and allocated 4,656 MiB of CUDA model buffers and 11,365 MiB of host model buffers. Observed GPU usage reached 6,794 MiB. Available RAM dropped to about 537 MiB while Qwen and the embedding model were resident. The first 27-input-token, 2-output-token code probe took 132.743 seconds, including model load. A cold start can exceed the 60-second planner deadline. Keep one generation model active during comparisons and start with one browser request at a time.

The planner, buffered and streaming completion, and comparison verifier use the OpenAI-compatible chat endpoint. The exact Qwen alias enables `reasoning_effort: "none"` on these requests. Model decisions come from the validated `tool_calls` field and answers from `content`. The streaming parser consumes only `delta.content`. The change preserves the existing schemas, grounding checks, timeouts, and tool budget. [Ollama OpenAI compatibility](https://docs.ollama.com/api/openai-compatibility)

## Switch models

From the repository root in PowerShell, create the Qwen alias if needed and start PostgreSQL. Start the Ollama application if its API is offline.

```powershell
ollama list
ollama create github-rag-qwen:8k -f .\ollama\Modelfile.qwen
docker compose up -d postgres
Invoke-RestMethod http://127.0.0.1:11434/api/version
```

Stop the previous FastAPI instance with Ctrl+C in its terminal. Run one of the following launcher blocks from the repository root. The current local `.env` selects Qwen, so the process-scoped override is optional for Qwen and allows rollback without editing the file. Agentic RAG uses the existing API-managed MCP service.

```powershell
# Qwen
$env:LLM_MODEL = 'github-rag-qwen:8k'
Set-Location .\backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

```powershell
# Llama rollback from the repository root
ollama stop github-rag-qwen:8k
$env:LLM_MODEL = 'github-rag-llama3.1:8k'
Set-Location .\backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

For a persistent rollback, restore just `LLM_MODEL=github-rag-llama3.1:8k` in `.env`, clear any PowerShell override with `Remove-Item Env:LLM_MODEL -ErrorAction SilentlyContinue`, and restart FastAPI. Keep `nomic-embed-text:latest` and use the existing index.

In a separate PowerShell terminal from the repository root, run:

```powershell
Set-Location .\frontend
npm run dev
```

Open [the frontend](http://localhost:5173), select MarkupSafe, and choose Traditional RAG or Agentic RAG. Open an answer's execution report to check its model, actual mode, duration, and tool activity. FastAPI docs are at [port 8000](http://127.0.0.1:8000/docs). The worker is only needed for ingestion jobs such as adding another repository. Start it from `backend` with `python -m app.worker`.

## Live checks

The validation API used port 8019 and the existing MarkupSafe index at commit `4e111271b1494995708a9e878a10829b5e10c7ba`, index `49b4fd8d-d881-4aa8-b9d4-6cb349271315`. Both streaming API routes are the routes the browser uses. The existing Vite frontend returned HTTP 200 and its proxied conversation endpoint exposed the saved Qwen reports. Interactive browser testing remains open. To reproduce, substitute 8000 when the browser-facing API has been restarted.

```powershell
$repo = 'http://127.0.0.1:8019/repositories/d6ae7aca-c832-47e3-b2a7-038dd131dc5e'
Invoke-RestMethod "$repo/agent/availability"
$body = @{ question = 'What is the main purpose of MarkupSafe?' } | ConvertTo-Json -Compress
Invoke-RestMethod "$repo/agent/stream" -Method Post -ContentType 'application/json' -Body $body
Invoke-RestMethod "$repo/chat/stream" -Method Post -ContentType 'application/json' -Body $body
ollama ps
nvidia-smi --query-gpu=memory.total,memory.used,memory.free --format=csv
```

Wall time below includes the HTTP stream through its terminal event. Token counts sum reported chat invocations across planning, retries, generation, and verification when used. Counts exclude embedding calls. The deterministic inventory made zero model requests.

| Question | Requested → actual | Wall time | Input / output tokens | MCP sequence | Retry / invalid / repeated | Result and citations |
| --- | --- | ---: | ---: | --- | --- | --- |
| Could you list the files? | Agent → agent | 0.254 s | 0 / 0 | `list_directory` | 0 / 0 / 0 | PASS. Eleven indexed root entries with commit-pinned tree and blob links. |
| What is the main purpose of MarkupSafe? | Traditional → traditional | 67.348 s | 3,519 / 98 | None | 0 / 0 / 0 | PASS. Explained HTML/XML escaping and cited `README.md:1–50`. The stream emitted 59 deltas, one checkpoint, and one complete event. |
| What is the main purpose of MarkupSafe? | Agent → agent | 174.529 s | 10,165 / 340 | `search_code → read_file → search_code` | 1 / 0 / 3 | PASS for answer and citation. The host rejected three repeated reads and performed one recovery search. |
| Explain how the escape() function works. | Agent → fallback attempted, stream error | 300.232 s | — | Four successful tool executions | One correction observed | FAIL. The agent recorded `insufficient_agent_evidence`. Its traditional fallback ended in a model `ReadTimeout` and an NDJSON error event. There was no saved answer, citation, or final execution report. |
| Explain how the escape() function works. (retry) | Agent → fallback attempted, stream error | 293.732 s | 7,223 / 207 reported | `search_code × 3 → read_file` | 1 / 0 / 1 | FAIL. The agent's evidence gate skipped generation. Traditional fallback timed out after 182.049 s and returned no model usage. There was no saved answer or citation. |
| Does MarkupSafe use a C extension? What happens when it is unavailable? | Agent → `rag_fallback` | 323.869 s | 11,926 / 685 | `search_code → read_file → read_file` | 0 / 0 / 1 | FAIL for completeness. Generation completed twice, but the final answer abstained with `insufficient_agent_evidence` and no citations. |
| What is the difference between escape() and escape_silent()? | Agent → agent | 86.274 s | 3,514 / 202 | `search_code` | 0 / 0 / 0 | PASS. Correctly distinguished `Markup('None')` from `Markup('')` and explained delegation for other inputs. It cited `src/markupsafe/__init__.py:1–79` and `tests/test_markupsafe.py:141–208`. |
| How does this repository deploy Kubernetes pods? | Agent → `rag_fallback` | 85.823 s | 6,871 / 176 | `list_directory → search_code × 3` | 1 / 0 / 2 | PASS for abstention. `insufficient_agent_evidence`. Both answer-generation paths skipped the LLM after the evidence gate rejected unrelated sources. No citations. |

All emitted line-citation URLs and their pinned raw files returned HTTP 200. The inclusive spans matched the indexed source. Conversation history contained six complete user–assistant pairs from this run, with the Qwen alias on every assistant report. The two timed-out requests persisted no messages. The comparison used two relevant source spans and was checked manually. The current comparison guard's symbol extractor recognizes `escape_silent` in this wording while omitting the plain `escape()` name. The trace therefore exercised the normal grounded completion path without a comparison-verifier invocation. Automated adapter tests cover the verifier's Qwen request format.

The pinned source confirms that MarkupSafe declares a C extension and imports the pure Python implementation if importing the extension raises `ImportError`. The C-extension abstention is scored as a missed answer. The report's fallback reason does not distinguish a model draft that abstained from a draft rejected by the local grounding checks. [Pinned setup.py](https://github.com/pallets/markupsafe/blob/4e111271b1494995708a9e878a10829b5e10c7ba/setup.py#L12) · [Pinned fallback branch](https://github.com/pallets/markupsafe/blob/4e111271b1494995708a9e878a10829b5e10c7ba/src/markupsafe/__init__.py#L8-L10)

The earlier Llama UAT reported a grounded escape implementation answer in 28.164 seconds and an incorrect cited comparison in 12.20 seconds with different wording. Qwen got the comparison in this sweep right and missed two implementation questions on the first pass. These live observations use different request histories and are insufficient to establish that Qwen improves planning or overall answer quality on this hardware. Keep Llama available for routine local testing. [Prior project state](../PROJECT_STATE.md) · [Prior Llama planning UAT](UAT_AGENT_PLANNING.md)

To repeat the initial direct code probe without printing reasoning, run this from PowerShell while the Ollama API is available.

```powershell
$body = @{
    model = 'github-rag-qwen:8k'
    reasoning_effort = 'none'
    max_tokens = 40
    messages = @(@{ role = 'user'; content = 'Return only the integer returned by len(set([1,1,2])).' })
} | ConvertTo-Json -Depth 5 -Compress
$timer = [Diagnostics.Stopwatch]::StartNew()
$result = Invoke-RestMethod http://127.0.0.1:11434/v1/chat/completions -Method Post -ContentType 'application/json' -Body $body
$timer.Stop()
$message = $result.choices[0].message
[pscustomobject]@{
    Correct = $message.content.Trim() -eq '2'
    ReasoningPresent = [bool]($message.reasoning -or $message.reasoning_content)
    InputTokens = $result.usage.prompt_tokens
    OutputTokens = $result.usage.completion_tokens
    Seconds = $timer.Elapsed.TotalSeconds
}
```

The independent tests ran sequentially against the same alias and OpenAI-compatible endpoint. The direct chat probes detected no reasoning output with `reasoning_effort: "none"`.

| Probe | Result | Wall time | Input / output tokens |
| --- | --- | ---: | ---: |
| Basic code understanding | PASS. Returned the expected Python result. Cold load was included. | 132.743 s | 27 / 2 |
| Strict JSON schema | PASS. Returned the expected typed values. | 12.317 s | 29 / 20 |
| Tool selection and arguments | PASS. Selected `list_directory` with the expected path. | 10.253 s | 400 / 25 |
| Tool follow-up | PASS. Used the synthetic listing result to select `read_file` with the expected path and inclusive line range. | 16.789 s | 450 / 51 |
| Application comparison-verifier adapter | PASS. Accepted a supported synthetic claim within its existing 25-second deadline. | 5.156 s | 128 / 6 |

## Checks run

```powershell
# From backend
python -m pytest -q
ruff check app/core/settings.py app/rag/completion.py app/rag/tool_planning.py tests/rag/test_completion.py tests/rag/test_tool_planning.py
ruff check --ignore B008,UP043 app/api/dependencies.py
ruff check . --statistics

# From frontend
npm test -- --run
npm run build

# From the repository root
git diff --check
```

Backend verification passed 194 tests with one upstream Starlette warning. Frontend verification passed 46 tests and the TypeScript production build. Vite reported its existing oversized-chunk warning. Ruff passed on the model settings, adapters, and tests. Dependency wiring passed with existing `B008` and `UP043` findings excluded. Repository-wide backend Ruff reported 35 findings. `git diff --check` passed.
