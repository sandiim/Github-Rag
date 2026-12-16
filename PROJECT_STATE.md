# Project State

## Current Milestone

The chat header now contains the RAG mode switcher and keeps model and connection status in a compact secondary row. The composer uses one outer focus effect and refits multiline drafts as its width changes. Headless Edge validated the desktop and 390 px mobile layouts with fixed API fixtures, including keyboard focus, mode switching, draft preservation, and a simulated MCP timeout and retry.

Traditional RAG now routes to `github-rag-llama3.1:8k`, Agentic RAG to `github-rag-qwen:8k`, and Traditional RAG fallback to Llama. The browser uses the existing mode switcher, checks installed models separately from MCP, and displays the configured routes. Invocation events identify which model was called. The existing Nomic embedding model and active repository indexes remain in place. [Model routing ADR](docs/decisions/0012-mode-specific-ollama-models.md) · [Live validation and startup](docs/DUAL_MODEL_VALIDATION.md)

Live MarkupSafe testing verified Qwen-only comparison synthesis, a deterministic inventory, and Qwen-to-Llama fallback after an Ollama CUDA load error and after insufficient agent evidence. Traditional streaming answered in 10.312 seconds. Qwen comparison took 106.938 seconds. Llama fallback answered the escape question and the core extension question, with a citation relevance caveat on the latter. Headless Edge displayed both modes and the saved cross-model timeline. Backend tests passed (202), as did frontend tests (47), TypeScript production build, focused Ruff, and `git diff --check`. The Ollama load error and the citation relevance caveat remain open.

The local Qwen trial uses `github-rag-qwen:8k` for planning and answer generation. The API requests non-thinking output for this alias and preserves the existing embedding model, index, and Llama rollback path. On the existing MarkupSafe index, Traditional RAG answered the purpose question in 67.348 seconds. Agentic RAG correctly handled inventory, purpose, the `escape()` versus `escape_silent()` comparison, and an out-of-scope Kubernetes question. The escape implementation question twice ended in a fallback read timeout. The C-extension question returned a fallback abstention despite available source. The laptop ran Qwen with 70% CPU placement, and a cold direct probe took 132.743 seconds.

Independent Ollama code, JSON, tool-selection, and sequential follow-up checks passed. The comparison-verifier adapter also passed a direct local check. All emitted MarkupSafe line citations matched pinned GitHub source. Verification passed with 194 backend tests, 46 frontend tests, the TypeScript production build, focused Ruff with the dependency module's existing findings excluded, and `git diff --check`. Full backend Ruff still reports 35 findings. Restart the browser-facing API for interactive Qwen UAT. Keep Llama available for routine testing and resolve the implementation-question failures before Phase 4. [Qwen validation and startup commands](docs/QWEN_MODEL_VALIDATION.md)

General agent planning now records validated tool attempts and evidence separately, offers one bounded host recovery, reuses a recent same-snapshot user topic, and requires cited coverage of explicit code entities. The usual port-8000 API was older than the structural update during this diagnosis. Fresh isolated runs completed grounded purpose, function, class, and follow-up requests with MCP. The explicit unknown answer still abstained. Repetition and local Ollama timeouts remain observable.

The comparison UAT uncovered a contradiction that passed the entity coverage check and added a bounded cited-source verifier to agent and fallback comparisons. The previously interrupted backend verification passed in the Qwen trial with 194 tests. [Planning traces, commands, and historical results](docs/UAT_AGENT_PLANNING.md)

The structural evidence UAT fix lets Agentic RAG answer indexed directory and file-existence questions directly from verified MCP metadata. It emits commit-pinned GitHub tree and blob links without line citations. Implementation and dependency claims continue to use source or manifest evidence.

Phase 3.4.1 makes MCP an API-managed service by default and separates composer editing from Agentic RAG availability. Ready indexes enter the trusted managed allowlist automatically. A configured operator UUID list narrows access. Traditional RAG stays available during an MCP outage, and the browser preserves the draft when switching modes or retrying. The standalone MCP CLI remains available for debugging. See [Phase 3.4.1 validation](docs/PHASE341_VALIDATION.md) for startup and verification. Multi-source answer completeness and Ollama timeout diagnosis remain open before Phase 4.

The frontend redesign is underway, transitioning the application to a professional "Dark Developer Tool" aesthetic. The redesign focuses on establishing a focused developer workspace with a clear hierarchy, improved readability, and responsive behavior.

### Structural evidence UAT

- Before the fix, persisted request c2d9b906-a1ce-4084-8634-70e9e6c4b096 on MarkupSafe at 4e111271b1494995708a9e878a10829b5e10c7ba successfully listed 11 entries in 115.2 ms. The planner received the directory payload, but only search and source reads counted toward answer grounding. The successful result therefore produced zero source evidence spans, the planner repeated the call, and bounded duplicate correction ended in repeated_tool_call. Traditional fallback retrieved six spans in 2,969.1 ms and reported insufficient evidence. The 0.7 ms completion event timed the adapter, including its ability to reject unrelated context locally before any Ollama POST. A pre-fix regression with the same duplicate sequence returned rag_fallback and failed the new agent-answer assertion.
- The updated agent recognizes scoped inventory requests, validates directory provenance against the pinned repository, commit, and index, and renders the verified paths deterministically. It stops after enough listings, retains bounded duplicate handling for model-selected calls, and uses the existing four-tool graph budget. It can group explicit subdirectories. A complete index listing can support absence from the active index only. A truncated listing cannot prove absence and is labeled as truncated.
- Parsed manifests use the existing index-scoped dependency parser and cite manifest lines. Source fallback can reuse relevant verified spans only when the repository snapshot matches. An inventory failure produces explicit abstention and a fallback reason without vector retrieval. The execution report distinguishes source spans, directory results, manifest evidence, deterministic formatting, and local model skips.
- Live isolated MarkupSafe verification used the same pinned commit. The six structural prompts completed in agent mode with one MCP tool and zero LLM calls each. Wall times in order were 0.973 s for “Could you list the files?”, 0.340 s for structure, 0.232 s for root, 0.214 s for subdirectory, 0.211 s for an existing file, and 0.208 s for a missing file. The escape implementation question took 28.164 s and returned one line citation after four tools and five model invocations. Runtime dependencies took 0.176 s, used deterministic manifest parsing, and returned one manifest citation. All eight reports persisted.
- Headless Edge verified the persisted structural answer before and after reload, including commit-pinned tree links, the Agentic RAG label, and the explicit absence of line citations. Verification passed with 185 backend tests, 46 frontend tests, TypeScript, the production build, focused Ruff, and git diff --check.
- The scope is the indexed inventory, so ignored files and empty directories can be absent from the results. Open-ended or mixed structural and implementation requests still use the source-grounded planner. Existing standalone MCP processes need a restart to supply the updated directory result metadata. This fix needs no database migration.

## Completed UI/UX Improvements:
- **Compact Citation Chips:** Inline citations and fallback source lists now share the compact `[n] filename Lx-y` treatment, with a blue index, monospace filename, muted line range, full-path tooltip/accessibility text, and the existing source-preview or external-link behavior.
- **Clickable Product Brand:** The sidebar icon and “Repository Rag” label now form one accessible home button. It returns to the existing welcome screen, closes mobile navigation and citation state, and safely stops active streaming without discarding repository or persisted conversation data.
- **Welcome Layout Corrections:** Removed the redundant focused-input outline so the repository search uses one wrapper-owned accent border. Added short-viewport spacing and single-scroll-surface rules so standard desktop welcome screens fit the application frame while smaller laptop and mobile layouts scroll naturally without a nested repository-list scrollbar.
- **Welcome Workspace:** Replaced the old repository-empty placeholder with a centered, responsive developer workspace. It reuses the existing repository data, selection flow, and Add Repository modal; includes local search with status-aware options; handles loading, error, empty, and populated states; and presents three honest informational capability cards without inventing recent-history behavior.
- **Premium Repository Navigation:** Reworked the sidebar into a compact developer-tool layout with Lucide icons, a primary modal-based Add Repository flow, local search, selected-row accent treatment, status indicators, and an accessible rebuild-only context menu. No Recent Chats section was added because the application exposes one persistent conversation per repository and no conversation-list capability.
- **Sidebar Toggle:** Added an accessible icon button in the repository header that fully collapses the desktop sidebar and places the open button at the main area's top-left. The 230 ms grid transition expands the chat, while the previous resize width and conversation state remain intact; mobile retains its overlay behavior.
- **Responsive Repository Sidebar:** Its scrollable content now shrinks with the resize handle, clips long repository names and status labels cleanly, and keeps the add form within the sidebar. Repository names have native tooltips, while narrow viewports use the existing overlay layout.
- **Adjustable Sidebars:** Added draggable, keyboard-accessible width handles to the repository sidebar and citation source preview on desktop. Widths are bounded against the viewport so the chat remains usable; narrow screens retain overlay navigation.
- **Core Palette & Layout:** Implemented a restrained dark theme using CSS custom properties for surfaces, accents, and status colors.
- **Workspace Hierarchy:** 
    - Established a structured sidebar with product headers, section titles, and a dedicated index status area.
    - Constrained the chat workspace width (760px) and implemented a sticky composer for improved reading comfort.
- **Responsive Navigation:**
    - Implemented a mobile-first off-canvas sidebar with a fixed toggle button.
    - Added automatic sidebar closure upon repository selection on narrow screens.
- **Chat Polish:** 
    - Styled "user" vs "assistant" turns with distinct backgrounds and alignment.
    - Refined citation rendering into a "pill" based system with subtle backgrounds and borders.
- **Composer Ergonomics:** 
    - Added auto-expanding textarea that grows with content.
    - Implemented `Cmd/Ctrl+Enter` for sending messages, keeping `Enter` for new lines.
    - Immediate input clearing upon send with a restoration mechanism on failure.
- **Motion & Fluidity:**
    - Added slide-up fade-in animations for new messages.
    - Refined transition curves for sidebar navigation.

## Approved Decisions

- Build a single-user React and TypeScript web application with a Python/FastAPI backend.
- Support public and private GitHub repositories using the configured server-side GitHub token.
- Use PostgreSQL with pgvector in Docker for persistent repository, index, and chat data.
- Use an app-specific 8K Ollama generation alias and `nomic-embed-text:latest` for embeddings. The local model trial selects `github-rag-qwen:8k`, with `github-rag-llama3.1:8k` available for rollback.
- Keep one persistent conversation per repository, titled from the repository name.
- Offer a visible manual rebuild action; compare default-branch commit SHAs and fully rebuild when the commit or file-selection policy version changes.
- Use a curated text-file allowlist and exclude dependencies, generated output, lockfiles, binaries, minified files, and oversized files.
- Link citations to exact GitHub commit, path, and inclusive line range.

## Completed

- Phase 3.4.1: reproduced the pre-change offline composer lock in the frontend suite. Split editing from Agentic RAG submission, added connection retry, and adopted API-owned in-memory MCP sessions with a database-derived allowlist and per-request UUID scope. In isolated live browser UAT, newly indexed itsdangerous used managed MCP before any standalone service started. External-mode testing confirmed traditional chat during an outage, draft preservation through CLI restart, and denial of an excluded MarkupSafe repository. See ADR 0011.

- Phase 3.4 (2026-12-16): added the Agentic RAG browser mode, a streamed transport over the existing graph, MCP availability checks, and durable execution reports. Headless Edge verified both modes, live tool events, a visible cited fallback, history reload, and the 390 px layout against a separate local PostgreSQL database and two public GitHub indexes. ADR 0010 records the transport and persistence decisions.

- Phase 3.3 (2026-12-05): validated planner selections against host MCP argument models, retained trusted repository-ID injection and four-call bound, gave malformed or repeated no-evidence decisions one corrective attempt, and stopped duplicate successful calls. Parsed manifest runtime/development/optional/build declarations separately; dependency answers now cite complete indexed manifests. Added a conservative source-term evidence gate and explicit absence guidance for chat, stream, and agent; an insufficient agent answer now retries traditional RAG before persistence. A claim-level live check exposed an unsupported `TimestampSigner` citation; code-identifier citation and question-coverage checks now reject it, but the two-source question remains unanswered. Final real-repository function answer, runtime and development dependency answers, and Kubernetes insufficient-evidence response were verified against pinned GitHub source. Three mixed agent/chat overlaps returned both HTTP 200 with ordered persistence, repository-scoped citations, and no idle transactions. `cd backend; python -m pytest -q` passed (164 tests); focused Ruff passed; repository-wide Ruff reported 35 remaining findings; `git diff --check` passed. Detailed traces, timings, limits, and commands are in `docs/PHASE33_VALIDATION.md`. No commit was made.
- Phase 3.2 (2026-12-05): added structured agent events with a per-request UUID, trusted repository/commit/index identifiers, planner and answer invocation timings, decisions, tool names/status/timings, evidence/citation counts, fallback reason, response mode, and total duration. Events omit prompt text, source content, credentials, and tool arguments. Fallback reasons now distinguish no verified evidence, planner validation failures, MCP/LLM timeout or connection errors, tool failure bounds, invalid/mixed/conflicting evidence, snapshot changes, and persistence failure. A no-tool planner decision is a separate event from the fallback reason.
- Indexed public `pallets/itsdangerous` at `672971d66a2ef9f85151e53283113f33d642dabd` (28 files, 46 chunks) and `pallets/markupsafe` at `4e111271b1494995708a9e878a10829b5e10c7ba` (26 files, 37 chunks) using the existing API, GitHub adapter, worker, and Ollama embeddings. Five natural-language `itsdangerous` agent requests returned HTTP 200 via `rag_fallback` in 10.432–22.015 s. Every returned citation URL and raw source request returned GitHub HTTP 200, and cited indexed lines matched the pinned remote files. A successful agent turn's `src/itsdangerous/signer.py` lines 71-150 citation passed the same check.
- Live traces reproduced two fallback paths: repeated `list_directory` decisions exhausted four calls without citable evidence; other requests produced `planner_invalid_arguments`, sometimes after a successful search. The exact cause of the earlier uninstrumented 83.107-second fallback is still unknown. The dependency answer incorrectly treated `pyproject.toml` development settings as runtime dependencies; the absent Kubernetes-manifests answer listed unrelated features instead of stating insufficient evidence. Valid citations did not guarantee answer relevance.
- Added a repeatable two-request concurrency probe. Traditional+traditional, agent+agent, and different-conversation pairs passed with contiguous message sequences, repository-scoped citations, and no idle DB transactions. Agent+traditional on one conversation failed twice under local Ollama contention: planner `ReadTimeout` at about 60 s, traditional completion `ReadTimeout` at about 180 s and HTTP 500; only the agent fallback turn persisted. A deterministic regression confirmed traditional chat held a read transaction during model generation. `ChatService.ask` now releases it before completion and rechecks the pinned commit/index under a repository lock before saving. The mixed rerun showed zero idle transactions, but the Ollama timeout remains. See [`docs/PHASE32_VALIDATION.md`](docs/PHASE32_VALIDATION.md) for commands and exact timings.
- Phase 3.2 verification: `cd backend; python -m pytest -q` passed (149 tests, one upstream Starlette warning); focused Ruff and `git diff --check` passed. Repository-wide Ruff still reports 38 existing findings, separately. No commit was made.
- Phase 3.1 live validation (2026-12-05): PostgreSQL/pgvector, Ollama, FastAPI, and the allowlisted MCP server ran locally. Four direct MCP calls passed against a four-file synthetic indexed repository: `list_directory` 0.367 s, `get_dependencies` 0.035 s, `read_file` 0.027 s, and `search_code` 3.579 s. Search and read returned the pinned synthetic commit and valid inclusive lines.
- A real Ollama-driven LangGraph request selected `search_code → read_file → read_file → search_code` in order, stayed within the four-call bound, returned one grounded citation, and persisted exactly one turn in 17.772 s. A live HTTP `/agent` call returned `mode: agent` with the same commit-pinned source span in 18.679 s. An earlier natural-language request used `rag_fallback` with no observed MCP calls in 83.107 s; its reason was not instrumented, and it persisted one cited traditional RAG turn.
- Existing `/chat/stream` produced status, delta, checkpoint, and complete events in 18.195 s; the complete text matched the persisted assistant message. The agent endpoint itself remains non-streaming by ADR 0009. Two overlapping `/chat` calls completed with HTTP 200 in 10.103 s wall time (8.111 s and 10.102 s individually) and saved four messages with consecutive sequence numbers. A second synthetic repository had a separate conversation and citation; MCP rejected its UUID because it was outside the allowlist. PostgreSQL showed zero sessions idle in a transaction at the final snapshot. These are single live observations, not concurrency stress guarantees.
- No integration code bug was confirmed in the Phase 3.1 probe. Temporary fixture rows and scripts were removed after validation; no application code was changed. The fixture used synthetic commit SHAs and repository names, so its GitHub citation URLs were checked for structure and persistence, not external reachability.
- Implemented the bounded `plan → tools → ground → answer → persist` LangGraph path behind `POST /repositories/{repository_id}/agent`. It uses the existing MCP client, trusted route repository identity, canonical source spans, structured completion, and chat persistence. Safe pre-persistence failures start a fresh traditional RAG request and identify it with `mode: rag_fallback`; persistence failures do not retry.
- Added repository snapshot locking and expected commit/index checks to agent persistence while retaining the existing chat callers. Added deterministic planner, agent, endpoint, and snapshot tests.
- Phase 3 verification on 2026-12-05: `cd backend && python -m pytest -q` passed (135 tests); focused Ruff checks on the new MCP and agent modules/tests passed; `git diff --check` passed. Repository-wide `ruff check .` reported 38 existing style/lint findings outside the new agent code (including existing FastAPI `Depends` defaults). The later Phase 3.2 live run is recorded above.

- Created the durable Phase 3 architecture handoff in [`docs/PHASE3_HANDOFF.md`](docs/PHASE3_HANDOFF.md), recorded the implemented local MCP boundary in [`docs/decisions/0008-local-mcp-tools.md`](docs/decisions/0008-local-mcp-tools.md), and recorded the bounded LangGraph workflow in [`docs/decisions/0009-langgraph-agent-orchestration.md`](docs/decisions/0009-langgraph-agent-orchestration.md). These documents preceded the implementation recorded above.
- Completed live Phase 2 validation through the Streamable HTTP MCP boundary against indexed repository `786eed2b-d40f-4904-8aaf-1f07b48d8482`. All four tools returned active-index data at commit `f719a5fb99b622bcfc841f0d6a2673697e81eee6`; search spans matched bounded file reads exactly, and an unauthorized repository UUID was rejected server-side.
- The local MCP entry point accepts one or more positional repository UUIDs as an explicit server allowlist, with `MCP_ALLOWED_REPOSITORY_IDS` as the fallback. The selected IDs are still checked server-side for every tool call.
- Documented the optional local MCP startup configuration and made empty or invalid repository allowlists fail with actionable messages before opening a database session. MCP access remains restricted to explicitly listed repository IDs.
- Added a read-only `RepositoryToolService` for bounded code search, active-index file reads, immediate directory listings, and dependency manifests. Search delegates to the existing hybrid retriever; file reads reuse `RepositoryService.source` with an optional active-index-version filter that leaves historical citation previews unchanged. Tool results retain canonical commit and line metadata; no MCP, LangGraph, or frontend behavior was changed.
- Unified citation presentation across structured inline answers and older fallback source lists. Citation chips display the basename for compactness while retaining the full indexed path in their tooltip and accessible name; clicking continues to use the existing in-app source preview for inline citations and commit-pinned GitHub link for fallback citations.
- Made the sidebar product brand an accessible welcome-navigation control and standardized its visible name to “Repository Rag”. Navigation reuses the existing selected-repository state and does not add a router or duplicate application state.
- Corrected the welcome-screen search focus treatment and vertical sizing without changing its structure or behavior. The input now delegates focus indication entirely to its `:focus-within` wrapper; compact height-aware spacing keeps populated desktop states in-frame, while short and narrow layouts use the welcome area as their sole natural scroll surface.
- Redesigned the main no-repository workspace with the "Understand any codebase." hero, a searchable repository quick selector, status indicators, the existing modal-based GitHub connection flow, and responsive architecture/code/citation feature cards. Repository state and selection remain owned by `App`; no recent-repository feature was fabricated because no access-history source exists.
- Investigated an "Open on GitHub" 404 for an existing `sandiim/Score_Prediction` citation: unauthenticated requests returned 404, but the user confirmed the same link opens when signed into GitHub. Fixed a separate URL-construction defect by percent-encoding reserved characters in newly generated citation file paths.
- Added an indexed-source API lookup by repository, commit SHA, and path so the citation side preview works for private repositories and older saved citations after a rebuild. The preview now uses the typed client, caches fetched file content in memory, highlights and scrolls to the cited lines, and preserves the commit-pinned "Open on GitHub" link. Scoped the mobile sidebar CSS so it no longer hides the source viewer.
- Fixed the frontend dependency manifest: pinned every frontend package to a real version, moved `react-markdown`, `react-syntax-highlighter`, and `remark-gfm` from a stray root `package.json` into `frontend/package.json`, added `@types/react-syntax-highlighter`, and deleted the root manifest, lockfile, and `node_modules`. A fresh clone can now `npm install` and build inside `frontend/` alone.
- Repaired the frontend after the redesign commit shipped without a passing build: fixed the `ChatPanel` missing `Citation` import and stale `conversationLoading` prop pass, fixed the `App` `onRebuild` return type, added an `aria-label` to the icon-only Send button (accessibility regression), and updated stale component tests to the redesigned numbered-citation rendering, including a new test that inline citation clicks open the source viewer.
- Removed the committed junk files `App.tsx`` and `MessageList.tsx`` (backtick-named duplicates), removed the `*.md` gitignore rule that silently ignored new documentation, and added an MIT `LICENSE`.
- Added a streaming chat endpoint and a generator-owned database session; the original JSON chat endpoint remains available.
- Added incremental structured-answer parsing, readable text deltas, paragraph citation checkpoints, and final-only persistence with rollback on failure or interruption.
- Added a streaming frontend reader, optimistic answer display, wait animation with reduced-motion support, abort-on-repository-switch, and retryable error handling that keeps the question in the composer.
- Added PostgreSQL full-text candidates alongside pgvector results, with normalized file paths, path weighting, reciprocal-rank fusion, and per-file diversity before the six-chunk answer context.
- Added deterministic ranking and query-scope tests; no migration or reindex is required for this query-only retrieval change.
- Switched new completion responses from free-form citation-marker instructions to single-call JSON-schema sections with validated source IDs. Answers with no valid cited section no longer receive a trailing list of every retrieved chunk.
- Reproduced the citation issue with the R Markdown repository: a six-chunk free-form answer omitted markers; a structured completion over the same six chunks returned cited sections.
- Added numbered source markers to the answer prompt, resolved valid markers to stable file-line spans before saving, and rendered verified links inline instead of as a trailing list. Older unmarked answers retain their existing source list.
- Allowed R Markdown (`.rmd`/`.Rmd`) source files and raised the selection policy to version 3 so a manual rebuild can reindex an unchanged repository.
- Added `ollama/Modelfile` with `num_ctx 8192`, created the local answer-model alias, and pointed the private `.env` and setup example at it and Ollama's local OpenAI-compatible endpoint.
- Documented the local model setup and the context-window tradeoff in decision 0004.
- Added durable queued/running/completed/failed ingestion jobs, a separate worker with leases and one automatic recovery attempt, and retryable safe errors.
- Changed repository creation/rebuild to HTTP 202 enqueueing; the UI polls progress and keeps an existing active index chat-ready during rebuild.
- Versioned the file-selection policy and excluded `data/` and `datasets/` before blob download.
- Added an API-to-worker deterministic integration test and worker/job regression tests.
- Removed the previous implementation and initialized a new Git repository on `feat/github-rag-mvp`.
- Approved the architecture design and implementation plan.
- Verified local tooling: Python 3.13.12, Node 24.20.0, Docker 29.1.2, Ollama 0.34.4, `llama3.1:latest`, and `nomic-embed-text:latest`.
- Committed project contract and local PostgreSQL/pgvector configuration as `23ab91a`.
- Added typed environment settings and a FastAPI application factory with `GET /health`.
- Added SQLAlchemy models for repositories, conversations, source files, chunks, messages, citations, and rebuild records.
- Added the PostgreSQL session factory and an initial Alembic migration with pgvector support.
- Added authenticated GitHub repository parsing, default-branch/commit resolution, and recursive text-blob discovery.
- Added an allowlist filter that excludes dependencies, generated output, lockfiles, binaries, minified files, and oversized content.
- Added line-preserving chunks with configurable overlap and inclusive source-line ranges.
- Added a local Ollama embedding adapter for `nomic-embed-text: latest`.
- Added replacement index versions with atomic activation only after filtered files, chunks, and embeddings persist successfully.
- Added unchanged-commit skipping and failed-rebuild protection that retains the previous active index.
- Added active-index-only vector retrieval and OpenAI-compatible grounded completion generation.
- Added durable user and assistant messages with a repository's single persistent conversation.
- Added commit-pinned GitHub citation URLs and persisted citation records for retrieved source chunks.
- Added typed repository creation, listing, detail, rebuild, conversation, and chat API endpoints.
- Added dependency injection for database, GitHub, Ollama embedding, retrieval, and completion services.
- Added safe API error mapping for invalid URLs, missing repositories, and repositories without an active index.
- Added deterministic per-conversation message sequence numbers and a migration so chat history always resumes in send order.
- Added a Vite React and TypeScript web application with a typed backend API client.
- Added repository library selection, GitHub URL submission, manual rebuild action, durable chat display, and commit-pinned citation links.
- Added responsive two-pane styling and frontend component tests for repository selection and citation rendering.
- Documented the verified local startup sequence and configured Vite to proxy API requests to FastAPI during development.
- Recorded the PostgreSQL/pgvector and full-versioned-rebuild architecture decisions.
- Excluded committed `venv/` environments and `mlruns/` generated artifacts before GitHub blob downloads and chunking.
- Bounded GitHub blob download scheduling to batches of eight, stopping further batches on rate-limit failure.
- Mapped GitHub primary rate-limit responses to HTTP 429 with the reset time instead of an opaque 500.
- Narrowed HTTP 422 mapping to invalid repository URLs; other indexing `ValueError`s no longer masquerade as URL errors.
- Increased the local Ollama embedding read timeout and displayed import/validation errors in the web form.

## Next

- Improve multi-source retrieval and answer coverage with a small evaluation set and claim-level citation review; the `URLSafeSerializer`/`TimestampSigner` question currently returns insufficient evidence. Capture Ollama server-side queue and inference timing under bounded mixed load to diagnose the earlier 180-second timeout before Phase 4 benchmarking. The three Phase 3.3 mixed runs did not reproduce it.
- Inspect sidebar dragging in a real browser at desktop and tablet widths; automated interaction tests and the build pass, but visual sizing has not yet been checked in a browser.
- Verify the indexed citation preview in a running browser against a real repository at desktop and narrow widths, including private-repository access in the app and GitHub account access for the external link.
- Split the ~1 MB frontend bundle: `react-syntax-highlighter` bundles every language; lazy-load it or switch to the light build with registered languages.
- Add a CI workflow (GitHub Actions) running backend pytest/ruff and frontend test/build, with a status badge in the README.
- Rewrite the README for a portfolio audience: demo GIF of streaming cited answers, architecture diagram, and engineering highlights linking to the decision docs.
- Enhance navigation depth with an active-state accent bar for selected repositories and a "Clear Chat" action in the workspace header.
- Implement hover-previews (tooltips) for citations to allow source verification without leaving the chat.
- Verify the final redesign at desktop and narrow viewport sizes, including keyboard focus and reduced-motion behavior; run frontend tests and build and report actual results.
- Add deterministic browser-level end-to-end coverage for streaming, citations, and saved-conversation reload when practical; the user's positive browser report is not a formal test record.
- Profile streamed completion latency and connection behavior for long answers; keep an eye on the 8K context limit.
- Try code-symbol and repository-overview questions in the browser after restarting the API; inspect citation relevance and query latency on larger repositories.
- Add a measured context-token budget before increasing the number of returned chunks.
- Decide whether to replace one-blob-per-file GitHub fetching with an archive-based or partial-clone strategy for repositories with hundreds or thousands of useful source files.

## Known Risks

- The default MCP service runs inside the local API. The optional standalone CLI binds to loopback and uses an explicit allowlist. `search_code` additionally requires the configured Ollama embedding endpoint; the other three tools require PostgreSQL but do not call Ollama.
- Dependency discovery can only inspect parseable manifests present in the active index. The Phase 3.3 `pallets/itsdangerous` index contains `pyproject.toml`, which has no `[project].dependencies` declaration; development and build declarations are separate. Unsupported manifest formats and excluded files cannot establish that a repository has no dependencies.
- External GitHub citation links depend on the browser's GitHub account access, separate from the server-side token used to index repositories. An unauthenticated request may return 404 even while the indexed in-app preview works; the reported `sandiim/Score_Prediction` link works after signing in.
- Structured JSON starts with non-visible syntax tokens, so streaming improves perceived latency but does not make Ollama generate faster; a malformed or uncited provisional paragraph may be removed at its checkpoint.
- Full-text ranking currently computes across the active repository's chunks and paths without a dedicated combined search index; profile larger repositories before increasing candidate counts.
- Private-repository access depends on the permissions of the configured GitHub token.
- The 8K context reduces GPU memory use but can truncate long prompts; retrieved-context budgeting has not been implemented.
- The configured GitHub token returned `x-ratelimit-remaining: 0` for a blob request from `sandiim/Score_Prediction`; live import cannot succeed until quota resets. A valid `sandiim/Turbo_Fan_RUL_Prediction` URL currently returns HTTP 429 locally.
- The local Ollama endpoint was unreachable during an earlier ingestion diagnosis; it responded during the current answer-model smoke test. End-to-end repository embedding after this change has not been verified.
- The previously reported HTTP 422 for the Turbo_Fan URL was not reproduced from the plain URL in schema/parser tests; the exact browser request body remains unknown.
- Fetching each selected blob via GitHub REST still spends one API request per file; bounded batches limit waste but do not remove this scalability constraint.
- GitHub's truncated recursive tree response is rejected visibly rather than activated as an incomplete index; a different fetch method is needed for repositories that exceed this API limit.
- The worker downloads selected blobs one at a time to expose accurate progress; large repositories may still take some time.
- A stopped worker leaves imports queued; the UI will show “Waiting for worker” until it restarts. An expired running lease gets one automatic retry.
- `.env.example` documents the local database and embedding settings without exposing credentials.

## Verified Commands

Phase 3.2 real-repository and concurrency validation (2026-12-05):
- Exact startup, API enqueue, live-probe, and concurrency-probe commands, local repository UUIDs, commit SHAs, and observed timings are in [`docs/PHASE32_VALIDATION.md`](docs/PHASE32_VALIDATION.md). The reusable probe files are `backend/scripts/phase32_live_probe.py` and `backend/scripts/phase32_concurrency_probe.py`.
- `cd backend; python -m pytest -q` — 149 passed, one upstream Starlette warning. Focused `ruff check` on the changed agent/chat/planner files, tests, and probes — passed. `ruff check . --output-format concise` — 38 pre-existing findings. `git diff --check` — passed with line-ending notices only.

Phase 3.1 live runtime validation (2026-12-05):
- `docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'`; `docker ps -a --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'`; `ollama list`; local TCP checks for ports 5432, 11434, 8000, and 8001 established the starting state.
- `docker compose up -d postgres`; `cd backend; alembic upgrade head`; `python .phase31_fixture.py` created the temporary four-file fixture with real Ollama embeddings. `python -m uvicorn app.main:app --host 127.0.0.1 --port 8000` and `python -m app.mcp.server c97bd197-880a-4e12-9f54-f593682ffef1` started local services.
- `cd backend; python .phase31_probe.py`; `python .phase31_agent_probe.py` (twice, with the second run logging planner decisions); `python .phase31_http_probe.py`; `python .phase31_isolation.py` produced the live observations above. These temporary scripts were removed after `python .phase31_cleanup.py` removed their two synthetic repositories and dependent rows.
- `cd backend; python -m pytest -q` — 135 passed, one upstream Starlette warning. `ruff check app/mcp app/rag/tool_planning.py app/services/agent.py app/services/repository_tools.py tests/api/test_agent.py tests/mcp tests/rag/test_tool_planning.py tests/services/test_agent.py tests/services/test_repository_tools.py` — passed. `git diff --check` — passed (line-ending notices only).
- The FastAPI and MCP processes and the PostgreSQL container started for this probe were stopped afterward. The new Docker volume and migrated empty database remain; no pre-existing container or volume was deleted.

Phase 2 live MCP validation (2026-11-18):
- Repository `786eed2b-d40f-4904-8aaf-1f07b48d8482` was `ready` with 16 active indexed files, commit `f719a5fb99b622bcfc841f0d6a2673697e81eee6`, and index version `6765a629-bc6b-4c3b-85ba-b51ca0dd2415`.
- A real `RepositoryMCPClient` connection to `http://127.0.0.1:8001/mcp` discovered `search_code`, `read_file`, `list_directory`, and `get_dependencies`.
- `search_code` returned three relevant results from `README.md` and `Football-v0/etl/transform_features.py`; every path, inclusive line range, and commit SHA was present, and each result's content matched a `read_file` call over the same span.
- `read_file` returned `README.md` lines 1-5 at the active commit. `list_directory` returned root files `README.md` and `docker-compose.yml` plus directories `Football-v0` and `scripts`, without truncation.
- `get_dependencies` returned no indexed manifests and explicitly reported `package.json` and `pyproject.toml` as not present plus `requirements.txt` as excluded by the indexing policy. A non-allowlisted UUID was rejected with `Repository is not available`.
- `cd backend; python -m pytest -q` — 112 passed, one upstream Starlette warning.
- `cd backend; python -m ruff check app/core/settings.py app/services/repositories.py app/services/repository_tools.py app/mcp tests/services/test_repository_tools.py tests/mcp` — passed after applying Ruff's mechanical import and `datetime.UTC` fixes.
- `git diff --check` — passed; only CRLF conversion notices were emitted for two existing working-copy files.
- The live test required starting the existing PostgreSQL container and Ollama service. The temporary MCP server was stopped after validation; PostgreSQL and Ollama remain running for local development.

MCP positional startup IDs (2026-11-03):
- `cd backend; python -m pytest -q` — 112 passed, one upstream Starlette warning; positional IDs override configured IDs and malformed CLI IDs stop before database setup.
- `cd backend; python -m ruff check app/mcp tests/mcp` — passed.
- `git diff --check` — passed.

Local MCP startup configuration (2026-11-03):
- `cd backend; python -m pytest -q` — 110 passed, one upstream Starlette warning, including empty and malformed allowlist startup cases.
- `cd backend; python -m ruff check app/mcp tests/mcp` — passed.
- `git diff --check` — passed.
- Live MCP server with a real indexed repository remains to be checked locally.

Editable backend install repair (2026-11-03):
- `cd backend; python -m pip install -e .` — passed after restricting setuptools package discovery to `app*`; `alembic` remains migration code outside the installable application package.
- `cd backend; python -m pytest -q` — 107 passed, one upstream Starlette warning. MCP test collection required unique test module names, and MCP handlers now return typed structured results.
- `cd backend; python -m ruff check app/mcp tests/mcp` — passed.
- `git diff --check` — passed.

Repository-tool Phase 1 milestone (2026-11-03):
- `cd backend; python -m pytest tests/services/test_repository_tools.py -q` — 12 passed.
- `cd backend; python -m pytest -q` — 99 passed, one upstream Starlette warning.
- `git diff --check` — passed.
- `python -m ruff check app/services/repository_tools.py app/services/repositories.py tests/services/test_repository_tools.py` could not run: Ruff is not installed in the active Python environment.

Compact-citation milestone (2026-11-02):
- `cd frontend; npm test -- --run` — 42 passed across 9 files, including compact labels for inline and fallback citations and existing source-preview clicks.
- `cd frontend; npm run build` — passed with the existing large-chunk warning.
- Headless Edge visual check confirmed the compact `[1] stat.Rmd L1-80` treatment against the supplied reference; the temporary fixture was removed.
- `git diff --check` — passed.

Clickable-brand milestone (2026-11-02):
- `cd frontend; npm test -- --run` — 42 passed across 9 files, including repository-to-welcome navigation through the “Repository Rag” brand.
- `cd frontend; npm run build` — passed with the existing large-chunk warning.
- `git diff --check` — passed.

Welcome-layout correction milestone (2026-11-02):
- Headless Edge populated-state probes at 1920×1080, 1440×900, 1366×768, and 1280×720 showed no document-level horizontal/vertical overflow and no welcome-area overflow. At 1366×768, the focused input had no border or outline while its wrapper resolved to the accent border color.
- Headless Edge probes at 1024×600 and the narrow mobile breakpoint showed natural welcome-area scrolling, no document overflow, and no nested repository-list scrollbar on genuinely short/narrow displays.
- `cd frontend; npm test -- --run` — 41 passed across 9 files.
- `cd frontend; npm run build` — passed with the existing large-chunk warning.
- `git diff --check` — passed.

Welcome-workspace milestone (2026-11-02):
- `cd frontend; npm test -- --run` — 41 passed across 9 files, including populated search/selection, Add Repository modal reuse, loading, error, and empty welcome states.
- `cd frontend; npm run build` — passed with the existing large-chunk warning.
- `git diff --check` — passed.

Premium repository-sidebar milestone (2026-11-02):
- `cd frontend; npm test -- --run` — 36 passed across 9 files, including modal add success/failure, Escape and focus restoration, local search, menu keyboard focus, rebuild success/failure behavior, repository selection, resize, collapse, mobile overlay, and overflow-list containment.
- `cd frontend; npm run build` — passed with the existing large-chunk warning.
- `cd frontend; npm audit --omit=dev --audit-level=high` — found 0 production dependency vulnerabilities.
- Headless Edge checks with representative long names and 30 repositories: 220, 320, and 480 px sidebar widths had no horizontal overflow; smaller widths truncated names, the list scrolled vertically, and the 280 px mobile overlay stayed within the narrow viewport. The modal and expanded sidebar were visually inspected. Temporary fixtures were removed.
- `git diff --check` — passed.

Sidebar-toggle milestone (2026-11-02):
- `cd frontend; npm test -- --run` — 29 passed across 9 files, including resize-then-collapse restoration, selected conversation retention, desktop repository switching, mobile overlay closure, and keyboard focus transfer.
- `cd frontend; npm run build` — passed with the existing large-chunk warning.
- Headless Edge layout check with the production stylesheet: a 380 px sidebar collapsed to 0 and reopened at 380 px; the main area expanded and contracted accordingly, without document-level horizontal scrolling. The temporary test fixture was removed.
- `git diff --check` — passed.

Responsive repository-sidebar milestone (2026-11-02):
- `cd frontend; npm test -- --run` — 26 passed across 9 files, including long repository names, status accessibility, overflow-list containment, and existing resize checks.
- `cd frontend; npm run build` — passed with the existing large-chunk warning.
- Headless Edge layout check with the production stylesheet and representative sidebar markup: 220, 320, and 480 px widths kept names, statuses, and form controls inside the sidebar, with no horizontal overflow; a 30-item list scrolled vertically inside the sidebar, while a 3-item list needed no scrollbar. The narrow viewport overlay also stayed within the viewport. The temporary test fixture was removed.
- `git diff --check` — passed after whitespace cleanup.

Resizable sidebars milestone (2026-11-02):
- `cd frontend; npm test -- --run` — 24 passed across 9 files, including keyboard, pointer, and viewport-width resizing checks.
- `cd frontend; npm run build` — passed with the existing ~1 MB bundle warning.
- `git diff --check` — passed.

GitHub citation link investigation (2026-11-02):
- `cd backend; python -m pytest -q` — 87 passed, one upstream Starlette warning after path-encoding regression test.
- `git diff --check` — passed.
- Direct unauthenticated GitHub requests returned HTTP 404 for both `sandiim/Score_Prediction` and the reported commit-pinned file; the user subsequently confirmed the same link works in a signed-in browser. The anonymous result did not establish that the repository was deleted or inaccessible to the user.

Indexed citation preview milestone (2026-11-02):
- `cd backend; python -m pytest -q` — 86 passed, one upstream Starlette warning.
- `cd frontend; npm test -- --run` — 21 passed across 9 files.
- `cd frontend; npm run build` — passed with the existing ~1 MB bundle warning.
- `git diff --check` — passed. `python -m ruff check app tests` could not run: Ruff is not installed in the active Python environment.

Repo-hygiene and build-repair milestone (2026-10-28):
- `cd frontend; npm install; npm test -- --run` — 17 passed across 8 files, on a fresh install with no root `node_modules`.
- `cd frontend; npm run build` — TypeScript and Vite build passed.
- `cd backend; python -m pytest -q` — 84 passed, one upstream Starlette warning.

Previous streamed-chat milestone:
- `cd backend; python -m pytest -q` — 84 passed, one upstream Starlette warning.
- `cd frontend; npm test -- --run` — 16 passed across 8 files.
- `cd frontend; npm run build` — TypeScript and Vite build passed.
- Read-only local Ollama structured stream smoke test: 10 draft deltas, one paragraph checkpoint, one complete event, and a valid source marker; no chat message was persisted.
