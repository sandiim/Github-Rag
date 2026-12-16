# Phase 3.3 validation (2026-12-05)

Phase 3.3 keeps the experimental `/agent` route and existing chat API. No model, embedding model, MCP tool, tool-call budget, or frontend flow changed. The working tree remains uncommitted.

## Reproduce locally

Use the private `.env` from the existing setup; do not print it. From the repository root and then `backend`:

```powershell
docker compose up -d postgres
cd backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

In another `backend` terminal, start the allowlisted MCP server:

```powershell
python -m app.mcp.server 04a7c692-7228-4137-b95c-8cc67b131a81 42677f09-e734-463a-8e60-7fb814fab676
```

The UUIDs above belong to the existing local Docker volume. On a fresh database, ingest `pallets/itsdangerous` and `pallets/markupsafe` as described in `PHASE32_VALIDATION.md`, then use the new IDs. The pinned `itsdangerous` commit is `672971d66a2ef9f85151e53283113f33d642dabd` (index version `d5ef7197-6abe-4916-996f-4b37b6fd05f5`); `markupsafe` is `4e111271b1494995708a9e878a10829b5e10c7ba`.

```powershell
python -m scripts.phase32_live_probe 04a7c692-7228-4137-b95c-8cc67b131a81 672971d66a2ef9f85151e53283113f33d642dabd
python -m scripts.phase32_live_probe 04a7c692-7228-4137-b95c-8cc67b131a81 672971d66a2ef9f85151e53283113f33d642dabd --case function
python -m scripts.phase32_live_probe 04a7c692-7228-4137-b95c-8cc67b131a81 672971d66a2ef9f85151e53283113f33d642dabd --case development_dependencies
python -m scripts.phase32_concurrency_probe 04a7c692-7228-4137-b95c-8cc67b131a81 42677f09-e734-463a-8e60-7fb814fab676 --case agent_chat_same
python -m scripts.phase32_concurrency_probe 04a7c692-7228-4137-b95c-8cc67b131a81 42677f09-e734-463a-8e60-7fb814fab676
python -m scripts.phase32_concurrency_probe 04a7c692-7228-4137-b95c-8cc67b131a81 42677f09-e734-463a-8e60-7fb814fab676 --case agent_chat_same
python -m pytest -q
python -m ruff check app/rag/grounding.py app/rag/completion.py app/rag/tool_planning.py app/services/agent.py app/services/dependency_answer.py app/services/repository_tools.py app/services/chat.py app/services/chat_stream.py tests/rag/test_completion.py tests/rag/test_tool_planning.py tests/services/test_agent.py tests/services/test_repository_tools.py tests/services/test_chat.py tests/services/test_chat_stream.py scripts/phase32_live_probe.py scripts/phase32_concurrency_probe.py
python -m ruff check . --output-format concise
git diff --check
```

## Confirmed causes and changes

| Finding | Evidence | Change |
| --- | --- | --- |
| Planner repeated `list_directory` after a successful directory read. | First live structure trace: one directory call, then identical normalized selection; `repeated_tool_call` fallback after 7.59 s of agent execution. | Normalize and validate planner arguments against host MCP models; suppress identical completed reads. With no source evidence, allow one corrective decision before fallback. Distinct arguments can still be used. Four MCP calls remain the limit. |
| Planner produced invalid arguments. | Live traces included `planner_invalid_arguments`, including a retry that remained invalid. The exact rejected argument is deliberately absent from logs. | One bounded retry with schema guidance for recoverable malformed output; unsupported tools remain rejected. Repository ID always comes from the route. |
| Dependency answer mislabeled Hatch environment names as runtime packages. | Phase 3.2 answer contradicted pinned `pyproject.toml`: `[project]` has no `dependencies` field. | Parse runtime, development, optional, and build requirements separately. For dependency questions, synthesize from complete indexed manifests and cite those manifests. Distinguish no declaration, explicitly empty, and unavailable/unparseable. |
| Unrelated retrieval was treated as enough evidence for an absent-feature answer. | Phase 3.2 Kubernetes answer described unrelated repository features. | Require question-specific terms in retrieved source before completion, instruct the model to require explicit source evidence for absence, and return the existing insufficient-evidence text without citations when the gate fails. Apply this to ordinary and streamed chat and agent completion. |
| A multi-source answer cited only `tests/test_itsdangerous/test_url_safe.py:1-24` while claiming behavior of `TimestampSigner`. | The pinned cited span names URL-safe serializers but does not mention `TimestampSigner`; the valid URL did not support that claim. | Reject paragraphs whose named code identifiers are absent from their cited spans, and reject final answers that omit code identifiers named in the question. Safe fallback occurs before agent persistence. |
| Agent could persist an insufficient answer although fresh retrieval could find the function. | Updated live function run returned agent mode, no citations, and insufficient text at 4.29 s. | Before persistence, route that result through existing traditional RAG. Final retest returned the `Signer.sign` implementation with a valid citation at 10.87 s. |

These are conservative controls, not a semantic proof checker. A source with matching terms can still be irrelevant, and a paraphrased relevant source can be rejected. Prompt compliance is model dependent. An explicit source statement of absence is accepted in a deterministic regression; the live Kubernetes question has no such statement and returns insufficient evidence.

## Live real-repository results

The first five-case run used the modified planner and grounding code before the final insufficient-agent fallback. A later targeted run validated that last fix. The live probe checks each returned citation against a pinned indexed `SourceFile`, requests its GitHub URL and raw file, and compares the cited line slice. Every returned citation in these runs had the expected commit URL, GitHub/raw HTTP 200, and matching indexed and remote lines.

| Scenario | Result | Time | Answer and citation observation |
| --- | --- | ---: | --- |
| Structure | PASS | 18.914 s | HTTP 200, RAG fallback, five valid citations; listed `serializer.py`, `signer.py`, and `url_safe.py`. |
| Function (first run) | FAIL | 4.287 s | HTTP 200 agent mode but insufficient answer and no citation despite indexed `Signer.sign` source. |
| Function (after fix) | PASS | 10.866 s | HTTP 200 RAG fallback, cited `src/itsdangerous/signer.py:71-150`; described signature derivation and append. |
| Runtime dependencies | PASS | 3.950 s | Correctly stated no runtime declaration in pinned `pyproject.toml`; cited lines 1-205. |
| Development dependencies | PASS | 4.260 s | Listed Hatch development requirements (including `ruff`, `tox`, `pytest`) and cited `pyproject.toml:1-205`. |
| Multiple sources (initial) | FAIL | 20.927 s | Answer claimed `TimestampSigner` behavior but cited only `tests/test_itsdangerous/test_url_safe.py:1-24`, which does not mention it. |
| Multiple sources (identifier check) | FAIL | 29.875 s | Fallback answered only the URL-safe serializer part, with one citation; it omitted the requested `TimestampSigner` contribution. |
| Multiple sources (final) | PASS for grounding, FAIL for completeness | 28.700 s | HTTP 200 fallback, insufficient-evidence text, zero citations. The unsupported claim is blocked, but the two-source question remains unanswered. |
| Kubernetes manifests absent | PASS | 12.424 s | HTTP 200 fallback, canonical insufficient-evidence text, zero citations. It did not assert absence without source proof. |

## Controlled Ollama overlap

Ollama served `github-rag-llama3.1:8k` (8B, Q4_K_M, `num_ctx 8192`, tool capable) and `nomic-embed-text:latest` on the RTX 4060 Laptop GPU. `ollama ps` reported about 5.8 GB and 335 MB loaded, both 100% GPU. `nvidia-smi` showed 8188 MiB total VRAM, 6106 MiB used during the probe; Windows reported about 8.9 GB free of 33.3 GB physical RAM at one sample. These are snapshots, not peak utilization.

Invocation paths: planner uses a fresh async HTTPX client per decision (60 s read timeout); completions use a persistent sync HTTPX client (180 s read timeout); streaming holds an HTTPX stream with the same 180 s read timeout; embedding uses a persistent sync HTTPX client (120 s read timeout). API and MCP processes each create their own embedding client; the worker has another. The API runs synchronous chat in FastAPI's threadpool and agent planning asynchronously. The chat read transaction is released before any model wait; the existing concurrency probe checks for idle transactions.

| Overlap case | Wall time | Outcome |
| --- | ---: | --- |
| Agent + chat, same conversation, run 1 | 9.754 s | Both 200; agent 9.754 s, chat 2.344 s; four ordered messages, valid citations, zero idle transactions. |
| Chat + chat, same conversation | 8.586 s | Both 200; four ordered messages, valid citations, zero idle transactions. |
| Agent + chat, same conversation, run 2 | 16.965 s | Both 200; agent 16.965 s, chat 2.304 s; four ordered messages, valid citations, zero idle transactions. |
| Agent + agent, same conversation | 5.423 s | Both 200; four ordered messages, valid citations, zero idle transactions. |
| Agent + chat, different conversations/repositories | 15.742 s | Both 200; each repository gained one turn, citations stayed repository scoped, zero idle transactions. |
| Agent + chat, same conversation, run 3 after final fix | 9.591 s | Both 200; agent 9.591 s, chat 2.248 s; four ordered messages, valid citations, zero idle transactions. |

No new 500 or timeout occurred in these small, controlled runs. The earlier Phase 3.2 mixed-request 180 s timeout and HTTP 500 remain recorded in `PHASE32_VALIDATION.md`; no root cause has been confirmed. There is no application queue or semaphore, so application queue wait was zero by design in these runs. Observed planner/completion request duration includes any Ollama internal queue wait and inference; the OpenAI-compatible responses used here do not expose separate queue and inference timing. The observed 200 responses and model placements do not justify adding a process-local gate now, especially since API, MCP, and worker would still need cross-process coordination. A controlled stress test with Ollama server-side timing would be needed to attribute the old timeout.

## Verification and next work

The final backend suite passed: 164 tests, one upstream Starlette deprecation warning. Focused Ruff passed. Repository-wide Ruff reported 35 remaining findings outside the focused changed files (previous Phase 3.2 count was 38). `git diff --check` passed. No commit was made.

Keep Phase 4 benchmarking and frontend agent opt-in pending. First improve multi-source retrieval and answer coverage using a small evaluation set with claim-level citation review; the final live multi-source question remains unanswered. Then capture Ollama server-side timing and repeat mixed overlaps under larger but bounded load. A valid URL alone is not proof that a sentence is supported.
