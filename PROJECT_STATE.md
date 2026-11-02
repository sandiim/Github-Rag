# Project State

## Current Milestone

The frontend redesign is underway, transitioning the application to a professional "Dark Developer Tool" aesthetic. The redesign focuses on establishing a focused developer workspace with a clear hierarchy, improved readability, and responsive behavior.

### Completed UI/UX Improvements:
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
- Use an app-specific Ollama `github-rag-llama3.1:8k` alias for answers and `nomic-embed-text:latest` for embeddings.
- Keep one persistent conversation per repository, titled from the repository name.
- Offer a visible manual rebuild action; compare default-branch commit SHAs and fully rebuild when the commit or file-selection policy version changes.
- Use a curated text-file allowlist and exclude dependencies, generated output, lockfiles, binaries, minified files, and oversized files.
- Link citations to exact GitHub commit, path, and inclusive line range.

## Completed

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
