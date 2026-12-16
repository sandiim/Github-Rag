# GitHub Repository RAG project lifecycle

This guide follows the application from a GitHub repository URL to a saved, cited answer. The code describes current behavior. The [project state](../PROJECT_STATE.md) and validation reports document what was observed during earlier runs. Timing figures in this guide are historical measurements.

**One-minute explanation:** The application reads selected files from a specific GitHub commit and builds a searchable local index. Traditional RAG finds relevant chunks in one retrieval pass and asks Llama to answer from them. Agentic RAG lets Qwen decide which read-only tools to call, within a fixed budget. Both modes save a supported answer with references back to the indexed commit. If the available evidence is insufficient, the app can decline to answer.

## 1. Project overview

### The problem and objectives

A developer joining a project may know what to ask without knowing which files contain the answer. Keyword search helps when the developer knows an exact symbol. A general-purpose language model can explain concepts, but it has no reliable view of the code and commit the developer is inspecting. The project combines search and generation so users can ask questions in natural language and inspect the source behind an answer.

**Retrieval-augmented generation (RAG)** means finding relevant information first and giving it to a language model along with the question. The model uses the supplied evidence during inference. This application does not train or fine-tune a model for each repository. The main objectives are to:

- Index public or authorized private GitHub repositories at a fixed commit.
- Answer from indexed material and let users inspect cited lines.
- Keep a conversation per repository, show progress, and retain completed answers.
- Run models and storage locally, and offer a bounded tool-assisted route for questions that benefit from multiple searches or reads.

### Global architecture

```mermaid
flowchart LR
    Browser["React and TypeScript browser app"]
    API["FastAPI routes and application services"]
    Worker["Separate Python ingestion worker"]
    GitHub["GitHub REST API"]
    DB[("PostgreSQL with pgvector")]
    Ollama["Local Ollama server"]
    Agent["LangGraph agent inside FastAPI"]
    MCP["Managed MCP client and server inside FastAPI"]
    Tools["Read-only RepositoryToolService"]

    Browser <-->|HTTP and NDJSON| API
    API -->|Queue jobs, retrieve evidence, save turns| DB
    Worker <-->|Claim jobs and activate indexes| DB
    Worker -->|Read commit tree and file blobs| GitHub
    Worker -->|Embed indexed chunks| Ollama
    API -->|Embed queries and generate Traditional answers| Ollama
    API --> Agent
    Agent -->|Plan or synthesize with Qwen| Ollama
    Agent --> MCP
    MCP --> Tools
    Tools -->|Read active indexed data| DB
    Tools -->|Embed search_code queries| Ollama
```

Docker Compose runs PostgreSQL. FastAPI, the worker, the Vite development server, and Ollama start separately in the usual local setup. The browser sends requests to FastAPI through the development proxy. Managed MCP shares the FastAPI process. The optional standalone MCP server uses loopback HTTP.

| Technology | Role and reason for using it |
| --- | --- |
| React, TypeScript and Vite | React renders repository selection, chat, streaming progress and citations. TypeScript describes the data received from the API. Vite runs the local frontend and proxies API calls. |
| Python, FastAPI and Pydantic | Python hosts the worker and model integrations. FastAPI exposes JSON and streaming routes. Pydantic validates request, configuration and tool data. |
| GitHub REST API and HTTPX | GitHub supplies repository metadata and source files at a specific commit. HTTPX connects to GitHub and the model endpoints. Private repository access depends on the configured GitHub token. |
| PostgreSQL, pgvector, SQLAlchemy and Alembic | PostgreSQL stores source, jobs and history together and supports safe transactions. pgvector compares embeddings in SQL. SQLAlchemy handles models and queries, and Alembic applies schema migrations. |
| Ollama and the local models | Ollama serves embeddings through its native API and generation through its OpenAI-compatible API. The default embedding model is Nomic. Llama 3.1 handles Traditional RAG and fallback. Qwen handles agent planning and source-based synthesis. |
| MCP and LangGraph | The Model Context Protocol gives the agent a standard client-server interface for tools. LangGraph controls the order of planning, execution, checking and saving. |

Start with the [README](../README.md) for setup, [App.tsx](../frontend/src/App.tsx) for browser orchestration, [API routes](../backend/app/api/repositories.py) for the endpoints, and [dependency wiring](../backend/app/api/dependencies.py) for the model and service choices.

## 2. Repository ingestion lifecycle

**Ingestion** prepares a searchable copy of part of the repository. A **Git commit SHA** identifies the exact Git revision. An **index version** is the application's identifier for one completed build of its searchable data. The same commit can have a new index version if the file-selection policy changes.

```mermaid
flowchart TD
    URL["Submit GitHub repository URL"] --> Queue["Persist repository and queued import job"]
    Queue --> HTTP["Return HTTP 202 to the browser"]
    Queue --> Claim["Worker claims a queued job"]
    Claim --> Resolve["Resolve default branch to commit SHA"]
    Resolve --> Same{"Commit and file policy unchanged?"}
    Same -->|Yes| Skip["Mark job skipped and keep active index"]
    Same -->|No| Build["Build source and chunks under a new index UUID"]
    Build --> Complete{"Build successful?"}
    Complete -->|Yes| Activate["Commit activation and job completion together"]
    Complete -->|No| Fail["Roll back candidate index and record a safe failure"]
    Fail --> Old["Keep any previous active index available"]
    Activate --> Ready["Repository ready for questions"]
    HTTP --> Poll["Browser polls job progress"]
```

### From URL to ready

1. **Accept the URL and queue work.** `ApiClient.addRepository()` sends `POST /repositories`. FastAPI validates the request, and `RepositoryService.create()` uses `parse_repository_url()` to accept an HTTPS GitHub repository URL. It looks up an existing owner/repository record first. For a new record it saves a pending repository and a queued import job in one transaction before the route returns HTTP 202. The HTTP request can finish while the worker is still waiting. [API client](../frontend/src/api-client/client.ts) · [Repository service](../backend/app/services/repositories.py) · [GitHub client](../backend/app/github/client.py)
2. **Claim the job.** The separate `python -m app.worker` process calls `IngestionRunner.run_once()`. `JobStore.claim_next()` selects the oldest queued job with a PostgreSQL row lock and `SKIP LOCKED`. A partial unique index permits only one queued or running job per repository. The five-minute lease is renewed by progress updates and by a heartbeat that runs every 30 seconds. The next worker pass can requeue an expired first attempt. A second expired attempt fails and needs manual retry. This is recovery for a stopped worker, while ordinary ingestion failures are recorded for manual retry. [Worker](../backend/app/worker.py) · [Ingestion runner](../backend/app/services/ingestion.py) · [JobStore](../backend/app/persistence/jobs.py)
3. **Pin the source revision.** `GitHubClient.resolve()` reads the repository metadata and gets the commit on its default branch. It uses that SHA to request the recursive tree and uses each selected blob SHA to fetch file content. This keeps the build tied to one revision even if the branch moves during ingestion. A truncated GitHub tree is treated as a failed build. The active worker path downloads selected blobs one at a time to report file-level progress. [GitHub client](../backend/app/github/client.py) · [Indexing service](../backend/app/services/indexing.py)
4. **Filter files and split them into chunks.** The tree pass filters by path and size before downloading. The downloaded text is checked again. `should_index()` includes selected text formats such as Python, JS/TS, Markdown, R Markdown, JSON, YAML, TOML and the file named `Dockerfile`. It excludes paths such as `node_modules` and `dist`, selected lockfiles, minified JS, text with NUL characters, and files larger than 500,000 bytes. `chunk_file()` uses windows of up to 80 lines with 10 lines of overlap. For example, lines 1–80 and 71–150 share a boundary region. Each chunk keeps its original one-based, inclusive line range. Chunk boundaries follow lines and sometimes cross a function boundary. [File filter](../backend/app/rag/file_filter.py) · [Chunker](../backend/app/rag/chunker.py)
5. **Create embeddings and write the candidate data.** An **embedding** is a list of numbers that represents text for similarity search. `EmbeddingClient.embed()` sends each included file's chunk texts as a batch to Ollama's `/api/embed` endpoint. The default model is `nomic-embed-text:latest`. `IndexingService._persist_file()` saves full indexed text in `source_files` and chunk text, line positions and 768-dimensional vectors in `chunks`. It checks that Ollama returned one vector for each chunk. PostgreSQL full-text search later uses the saved chunk text and paths. The combined full-text expression is computed at query time. The current schema has no dedicated combined GIN index or approximate vector index. [Ollama adapter](../backend/app/rag/ollama.py) · [Indexing service](../backend/app/services/indexing.py) · [Retrieval](../backend/app/rag/retrieval.py)
6. **Activate the new snapshot.** `IndexingService.rebuild()` skips a rebuild when both the resolved commit and the active policy version match. Otherwise it assigns a fresh index UUID to the new source files. The final transaction changes the repository's active commit, active index UUID, policy version and status, and completes the job. A failed candidate transaction is rolled back. The job's safe failure message is stored separately, while a previous ready index remains available. The browser polls `GET /repositories` while an ingestion job is active and displays progress and retry status. Older source versions remain stored, which supports historical previews and consumes disk space. [Ingestion runner](../backend/app/services/ingestion.py) · [Indexing service](../backend/app/services/indexing.py) · [Browser state](../frontend/src/App.tsx)

## 3. Traditional RAG request lifecycle

Traditional RAG uses a predictable pattern. It **retrieves once**, prepares a model prompt from that evidence, then renders and saves the answer. Hybrid retrieval combines **dense search**, which uses embeddings and can match related meanings, with **sparse search**, which uses words from indexed text and paths.

```mermaid
sequenceDiagram
    actor User
    participant UI as React and ApiClient
    participant API as FastAPI and StreamingChatService
    participant DB as PostgreSQL and pgvector
    participant Ollama
    User->>UI: Type a question and send
    UI->>API: POST chat stream for selected repository
    API->>DB: Check and capture active commit and index
    API-->>UI: status retrieving
    API->>Ollama: Embed question with Nomic
    Ollama-->>API: Query vector
    API->>DB: Find vector and full-text candidates
    DB-->>API: Ranked chunks for the active index
    Note over API: Fuse ranks and release the read transaction
    API-->>UI: status generating
    API->>Ollama: Ask Llama for sections with source IDs
    loop Model output arrives
        Ollama-->>API: JSON content fragments
        API-->>UI: delta draft or checkpoint with checked citations
    end
    API->>DB: Recheck snapshot and commit the complete turn
    API-->>UI: complete with final text and citations
```

The diagram shows a normal source question. Recognized dependency questions can use a deterministic manifest answer, and weak evidence can cause an early insufficient-evidence response without model generation.

### Request and conversation context

`ChatComposer` passes the draft to `App.tsx`, which uses `ApiClient.askStream()` to send the selected repository ID in the URL and the question in the body. For Traditional RAG the route is `POST /repositories/{repository_id}/chat/stream`. `stream_question()` performs a preflight check so an unknown repository or missing active index can fail before the stream starts. `StreamingChatService.stream()` owns its database session for the lifetime of the response. The buffered `POST /repositories/{repository_id}/chat` route uses `ChatService.ask()`.

The browser separately retrieves saved conversation history with `GET /repositories/{repository_id}/conversation`. A normal Traditional request sends only the current question. The prompt contains that question and fresh evidence from the active index. Earlier chat turns are displayed in the browser and are not included in ordinary Traditional retrieval or generation. The agent's narrow follow-up behavior is described in section 4. [Browser API client](../frontend/src/api-client/client.ts) · [API endpoints](../backend/app/api/repositories.py) · [Streaming chat](../backend/app/services/chat_stream.py) · [Buffered chat](../backend/app/services/chat.py)

### Retrieval and Reciprocal Rank Fusion

1. **Scope the candidate set.** `RetrievalService.retrieve()` filters both searches by the selected repository ID and active index UUID. This keeps results from other repositories or previous builds out of the answer context.
2. **Dense search.** Nomic embeds the question with the same model used at ingestion. pgvector sorts chunks by cosine distance, which compares the direction of two vectors. The default candidate pool has up to 24 results per search because `max(16, limit * 4)` is 24 for the usual limit of six.
3. **Sparse search.** The service takes up to 12 distinct terms from the question and forms an OR query with PostgreSQL's English full-text configuration. It normalizes separators and punctuation in paths and weights path tokens above chunk text. PostgreSQL's `ts_rank_cd` ranks matches. If no usable terms are extracted, the service fuses the vector list alone. Lexical matching helps with exact filenames and symbols, although tokenization still affects what matches.
4. **Fuse the lists.** Reciprocal Rank Fusion (RRF) gives higher-ranked hits more weight. It combines ranks without making cosine distance and text scores share a numeric scale. In `fuse_ranked_chunks()`, a hit receives `weight / (60 + rank)` per list in which it appears. Vector weight is 1.0 and keyword weight is 1.1. For example, rank 1 in both lists earns `1/61 + 1.1/61`. The service deduplicates by path, start line, end line and commit. It first selects at most two results per file, then fills remaining slots if there are too few distinct files. The usual final context has up to six chunks. [RetrievalService and RRF](../backend/app/rag/retrieval.py)

### From evidence to cited answer

**Grounding** means tying an answer to source evidence. In this project it combines prompt instructions and programmatic checks. It cannot prove every claim in generated prose.

1. **Check relevance before generation.** `has_direct_evidence()` filters out common words and requires up to two distinct meaningful question terms to appear in the source text or paths. If the gate fails, the completion client returns the insufficient-evidence response. This conservative rule can also reject a relevant result written with different terminology. [Grounding helpers](../backend/app/rag/grounding.py)
2. **Build the prompt.** `CompletionClient._payload()` numbers each source, presents its path, line range and text, and asks for JSON sections with paragraph text and supporting `source_ids`. The default Traditional configuration uses `github-rag-llama3.1:8k` through Ollama's OpenAI-compatible chat endpoint. The 8K settings belong to the model alias. The app currently limits chunk counts but does not calculate a full prompt token budget. [Completion client](../backend/app/rag/completion.py) · [Model settings](../backend/app/core/settings.py)
3. **Check the returned sections.** The client accepts a nonempty paragraph only with valid integer source IDs. It deduplicates IDs and applies checks for certain named code identifiers in the cited text. `build_chat_answer()` resolves numeric markers to `[path:start-end]` and creates a citation record only for a referenced chunk. The application makes the GitHub URL from repository, commit, path and line range instead of taking a URL supplied by the model. [Chat service](../backend/app/services/chat.py) · [Citation helpers](../backend/app/rag/citations.py)
4. **Publish progress and save the turn.** On the Traditional path, Ollama sends server-sent events containing fragments of the structured response. `SectionStream` reads those fragments, and the API sends newline-delimited JSON (NDJSON) to the browser. `status` describes progress, `delta` is provisional text, `checkpoint` contains checked paragraphs and citations, and `complete` follows a successful commit. An incomplete stream can return `error`. The database write rechecks the pinned active snapshot under a repository row lock and saves the user message, assistant message, citations and report in one transaction. [Section parser](../backend/app/rag/section_stream.py) · [Streaming chat](../backend/app/services/chat_stream.py)
5. **Render the answer and sources.** The browser replaces the draft with the final answer and renders its citation chips in `MessageList`. `SourceViewer` loads the indexed file by repository, commit and path, and highlights the cited lines. The external GitHub link uses the browser user's GitHub access, which can differ from the server token's access. Reloading history reads committed turns, including a turn whose final network event was missed. [MessageList](../frontend/src/features/chat/MessageList.tsx) · [SourceViewer](../frontend/src/features/chat/SourceViewer.tsx)

## 4. Agentic RAG request lifecycle

An **agent** can choose its next action from a list of tools. Here the model proposes a read-only action and the application owns the rules, authorization, execution and stopping conditions. **LangGraph** runs the steps and carries request state between them. **MCP** defines how the agent's client discovers and calls the server's tools.

### Entry point and managed MCP

The browser selects **Agentic RAG** and checks the model list and repository MCP availability separately. It sends the question to `POST /repositories/{repository_id}/agent/stream`. The buffered `/agent` route uses the same `AgentService.ask()`. The agent takes a snapshot of the selected repository's full name, active commit and active index version. It opens a request-scoped MCP session, checks the server's allowlist decision and discovers the tool schemas.

In managed mode, `get_agent_service()` creates shared service resources on first agent use. The MCP SDK client connects in memory to the server owned by the FastAPI process. A repository is eligible if it has both an active commit and active index. The operator can narrow eligibility with `MCP_ALLOWED_REPOSITORY_IDS`. The server checks eligibility again on tool calls. The app closes its shared agent resources at shutdown. Standalone mode is available for debugging on loopback HTTP with an explicit repository allowlist.

The planner's schemas omit `repository_id`. The agent discards any model-supplied ID, inserts the route UUID and binds the client to it. The client validates the tool name and arguments, then rejects a different UUID before dispatch. Each server call uses a scoped database session. This separation matters because the planner is a model and may produce invalid requests. [Agent service](../backend/app/services/agent.py) · [Dependency wiring](../backend/app/api/dependencies.py) · [MCP server](../backend/app/mcp/server.py) · [MCP client](../backend/app/mcp/client.py)

### LangGraph nodes and Qwen planning

```mermaid
flowchart TD
    Start["Start with pinned snapshot and authorized MCP session"] --> Plan["plan"]
    Plan -->|One validated action| Tools["tools"]
    Plan -->|Completion or deterministic answer| Answer["answer"]
    Tools --> Ground["ground"]
    Ground -->|Tool budget remains| Plan
    Ground -->|Tool budget exhausted| Answer
    Answer --> Persist["persist"]
    Persist --> Done["Return committed agent answer"]
    Plan -.->|Eligible failure| Fallback["Traditional fallback before persistence"]
    Ground -.->|Invalid or missing evidence| Fallback
    Answer -.->|Unsupported draft or model error| Fallback
    Persist -.->|Write failure| Error["Return error without a second answer attempt"]
```

`AgentState` contains repository identity and snapshot, question, past tool observations, directory listings, pending call, latest result, verified evidence, budgets and answer fields. It is built per request. There is no durable LangGraph checkpoint. Conversation history and execution reports are persisted separately.

| Node | What it does |
| --- | --- |
| `plan` | Checks for recognized inventory or dependency questions first. For ordinary source questions, `ToolPlanner.plan()` sends Qwen the original question, discovered read-only tool schemas and a compact record of prior tool activity. It can request one action or finish planning. The plan result is read from `tool_calls` and normalized against host-side schemas. |
| `tools` | Executes one call through `RepositoryMCPClient.call_tool()` and records success or failure. Calls are sequential so the next decision can use the latest observation. |
| `ground` | Validates tool observations. It separates path listings and manifest metadata from citable code evidence. It checks the code spans' commit, structure and line consistency and deduplicates them. |
| `answer` | Rechecks the active snapshot. It formats a verified inventory or manifest answer directly, or uses Qwen to generate a structured cited answer from verified source. |
| `persist` | Reuses `ChatService.persist_answer()` to check and lock the repository row and save the complete turn. |

If a source question looks like a follow-up, `_recent_topic()` looks at the latest eight stored messages for an adjacent user–assistant pair on the same repository, commit and index version. It can reuse up to 300 characters of one earlier user question as lookup context. Old assistant text is not source evidence. The UI still displays older turns from before rebuilds.

The default planner and agent answer model is `github-rag-qwen:8k`. Planning and answer synthesis use separate requests. The exact Qwen alias sends `reasoning_effort: "none"` to the Ollama chat endpoint. The application consumes tool calls and answer content through their separate fields. [ToolPlanner](../backend/app/rag/tool_planning.py) · [Planner context and recovery](../backend/app/services/agent_planning.py) · [Agent graph](../backend/app/services/agent.py)

### The four MCP tools

Every wire-level call includes a backend-supplied repository UUID. All four operations are read-only. They query the local active index. `search_code` also needs Ollama for the search embedding.

| Tool | Inputs apart from the repository UUID | Output and purpose |
| --- | --- | --- |
| `search_code` | A query of 1–512 characters and optional result limit from 1 to 6, default 6 | Hybrid search hits with path, bounded text, inclusive line range, commit, score and truncation flag. Finds implementation evidence when the relevant file or span is unknown. Each result is bounded to 80 lines and 8 KiB. |
| `read_file` | An indexed repository-relative path, optional start line defaulting to 1, and optional inclusive end line | Indexed text, path, actual line range, commit and truncation flag. Checks a known implementation directly. Each result is bounded to 200 lines and 8 KiB. |
| `list_directory` | An optional relative path. An empty string selects the root. | Immediate indexed files and directories, a presence flag, a truncation flag and repository/commit/index identity. Useful for navigation and inventory. It derives directories from indexed paths and caps output at 100 entries and 8 KiB of path bytes. |
| `get_dependencies` | No additional arguments | A summary of parseable indexed `package.json`, `pyproject.toml` and `requirements.txt` declarations, with missing or unavailable manifest information. Where the format supports them, categories include runtime, development, optional or peer, and build dependencies. At most 10 manifests are selected. This is a declaration summary rather than a resolved installation tree. |

`RepositoryToolService.search_code()` reuses the main hybrid retriever and compares each hit with its indexed file, commit and original lines before returning it. `read_file()` looks up an exact indexed path in the active snapshot. It reads stored content from PostgreSQL. A directory listing shows which paths are present in the index. Code behavior still requires source evidence, and an excluded path may exist on GitHub. The dependency answer path used for recognized dependency questions calls the shared service directly and builds citations from complete indexed manifests, so this path does not require a Qwen decision or an MCP tool round trip. The parser can read `requirements.txt` if it is present in indexed data, but the current file filter excludes plain `.txt` files from fresh builds. [Tool schemas](../backend/app/mcp/client.py) · [RepositoryToolService](../backend/app/services/repository_tools.py) · [Deterministic dependency answers](../backend/app/services/dependency_answer.py)

### Evidence, stopping conditions and fallback

- **Duplicate prevention.** The planner and host track a normalized tool name and arguments for attempted actions. Repeating the same read is rejected. A distinct query or line range may still be useful. For selected plan errors or repeated actions, the planner can make one corrective attempt in that planning step within a shared budget. The host can choose one alternative recovery action for the run, such as reading a relevant path found in a listing or searching for a missing named entity. Recovery cannot expand the tool budget.
- **Execution bounds.** There are at most four tool calls, including failed dispatches, and the graph stops after two tool failures. The ordinary planning loop allows at most eight planner calls within those steps. The source evidence budget is six spans and 24 KiB. The graph invocation has a 300-second timeout and a recursion limit of 16. The wired MCP operation timeout is 60 seconds, the planner uses a 60-second HTTPX timeout with a 10-second connect timeout, and normal completion uses 180 seconds with a 10-second connect timeout. These are adapter limits, not a universal request deadline. Fallback can take additional time after the graph ends.
- **Evidence checks.** Source spans must have a valid path and line range and match the pinned commit. Duplicate spans collapse, while conflicting content for the same span is rejected. Directory results include the repository ID, commit and index version and must match the requested directory and snapshot. Source-tool output does not carry the index UUID for each span, so the agent also checks the active snapshot again before answering and during the save. This catches a rebuild that activated a different version during the run.
- **Synthesis and verification.** Recognized inventory questions use validated listing metadata and produce pinned path links. For source questions, the agent checks that the evidence and then the cited spans cover the recognized requested symbols. It asks Qwen to synthesize using the same section-and-source-ID format as Traditional RAG. Recognized multi-entity comparisons can get an additional model verdict over the cited spans on a 25-second adapter timeout. This applies through a pattern-based classifier and is not a universal claim checker.
- **Cross-model fallback.** Before persistence starts, eligible errors such as model timeout, MCP failure, inadequate evidence or failed verification can trigger a fresh Traditional RAG attempt. It uses the configured chat model, Llama by default, and can keep up to two relevant verified spans when commit and index still match. It can also abstain without generation. For a failed inventory lookup, fallback records that the paths could not be verified. It does not try to replace a directory listing with vector search. An explicit authorization denial, invalid preflight or uncertain persistence outcome does not start another answer attempt. [Agent control flow and fallback](../backend/app/services/agent.py) · [Recovery and coverage checks](../backend/app/services/agent_planning.py)

### Timeline and performance reporting

`stream_agent()` sends NDJSON `execution` events through the open browser response. These report the request ID, pinned snapshot, decision, invocation model, status, observed durations, tool outcomes, evidence and citation counts, and fallback reasons. Token counts are available when supplied by the model provider. The agent returns answer text in `complete` after saving. The browser can display progress during the run without receiving draft answer text from the agent. Logs and reports avoid raw prompts, tool query strings and private reasoning.

`Execution.snapshot()` stores the requested and actual modes, configured model roles, repository, snapshot and pre-commit metrics in the assistant's JSON report. The live response can include a post-commit duration that was not yet available when the report was saved. A fallback model field by itself does not prove invocation. An `agent_llm_invocation` event identifies an attempted model call, while a completion-skipped event shows that generation was bypassed. Report timings include time spent waiting on the model service. They do not by themselves split queue, cold load and token generation time. [Agent streaming](../backend/app/services/agent_stream.py) · [Execution reports](../backend/app/services/execution.py) · [Timeline UI](../frontend/src/features/chat/ExecutionDetails.tsx)

## 5. Database architecture

A **transaction** groups changes so they commit together or roll back together. A **foreign key** links a row to its parent. The schema stores both the source evidence and the chat that refers to it. Most IDs are UUIDs. Alembic enables pgvector and evolves the schema through migrations.

```mermaid
erDiagram
    REPOSITORIES ||--o{ INGESTION_JOBS : queues
    REPOSITORIES ||--o{ SOURCE_FILES : indexes
    SOURCE_FILES ||--o{ CHUNKS : contains
    REPOSITORIES ||--o| CONVERSATIONS : has
    CONVERSATIONS ||--o{ MESSAGES : orders
    MESSAGES ||--o{ CITATIONS : cites
```

| Table | What it stores and how it is used |
| --- | --- |
| `repositories` | Unique GitHub URL and full name, default branch, readiness status, active commit SHA, active index UUID and file-policy version. The active fields identify the current searchable snapshot. |
| `ingestion_jobs` | Repository reference, import or rebuild kind, state, stage, file counts, error, lease expiry, attempt count and optional resulting index UUID. A partial unique index limits each repository to one queued or running job. |
| `source_files` | Repository reference, index UUID, commit, path and full indexed file content. Keeping full text supports file reads, dependency parsing, citation previews and historical versions. |
| `chunks` | Source file reference, chunk text, first and last lines, and the pgvector embedding. The repository, commit and index UUID come from the parent source file. |
| `conversations` | At most one conversation per repository, with a title and creation time. Created on the first successful saved turn. |
| `messages` | Conversation, role, text and sequence. The unique conversation/sequence pair enforces order without requiring distinct timestamps. The assistant can have a nullable JSON `execution` report. |
| `citations` | Message reference, path, inclusive lines and pinned URL. The commit is part of the URL. The row does not carry a source-file foreign key. |

An index version is a shared value on repository, source and job records. It is not a separate table. Retrieval uses the repository's active index UUID and historical previews ask by repository, commit and path. An earlier migration used the name `rebuild_records`. The ingestion migration renamed it to `ingestion_jobs`.

The app releases the chat read transaction before waiting on answer generation. During the final write it locks the repository, rechecks commit and version, chooses the next sequence, and saves both messages and citations together. This keeps overlapping saves for the same repository ordered and avoids storing a result based on an index that is no longer active. It does not make concurrent model inference fast. Agent cancellation tries to prevent commitment before the commit guard. A write already past that guard can finish, and the browser may need to reload history to see it. [SQLAlchemy models](../backend/app/persistence/models.py) · [Ingestion migration](../backend/alembic/versions/0004_background_ingestion.py) · [Execution report migration](../backend/alembic/versions/0005_message_execution.py) · [Transactional save](../backend/app/services/chat.py)

## 6. Architectural decisions and tradeoffs

An **ADR** records a design choice and its consequences. Earlier ADRs describe the system at the time of the decision. ADR 0010 adds agent streaming, ADR 0011 changes the default MCP transport, and ADR 0012 changes model routing. The table distinguishes recorded choices from alternatives that could be discussed in a defense.

| Decision | Why this design fits | Alternative and tradeoff |
| --- | --- | --- |
| [0001 · PostgreSQL and pgvector](decisions/0001-local-postgres-pgvector.md) | One local database supports relational integrity, jobs, vectors, and text search, with one Docker service to start. | A dedicated vector database may offer more specialized search features. It would add a second data store and another consistency boundary. |
| [0002 · Full versioned rebuilds](decisions/0002-full-versioned-rebuilds.md) | A complete replacement is simple to reason about and leaves the last working index available during failure. | Incremental indexing can save time and space, but must handle renames, deletions, outdated chunks and activation consistently. |
| [0003 · Durable background ingestion](decisions/0003-durable-background-ingestion.md) | Jobs survive an HTTP disconnect and use the PostgreSQL service already required by the project. Progress can be polled. | Synchronous ingestion makes a long user request wait. A separate broker and workers can scale further but add deployment and operations work. |
| [0004 · Local 8K Ollama aliases](decisions/0004-local-ollama-context.md) | Ollama runs models locally, and aliases let the app choose a smaller context without changing the base model. ADR 0012 describes the current two-model routing. | A larger context can accommodate more evidence but consumes more memory. A hosted model can shift inference away from the laptop and introduces a remote service, with cost and data-handling implications. |
| [0005 · Structured sections and citations](decisions/0005-structured-inline-citations.md) | Numeric source IDs are easier to validate than free-form links and place references beside the relevant paragraph. | Free-form responses are simple to display but may omit or invent references. A separate claim checker adds latency and still needs evaluation. |
| [0006 · Hybrid retrieval](decisions/0006-hybrid-retrieval.md) | Dense search helps with meaning, while lexical search helps with identifiers and paths. RRF combines the ranks cheaply. | Dense-only retrieval is simpler but can miss exact terms. A reranker could improve ordering at additional latency and resource cost. |
| [0007 · NDJSON Traditional streaming](decisions/0007-streamed-cited-chat.md) | The browser can send a question with POST and parse status, draft, citation checkpoints and the final answer on one response. | A buffered response simplifies state but leaves the user waiting. WebSockets add a bidirectional connection that this one-way response flow does not require. |
| [0008 · Read-only repository MCP tools](decisions/0008-local-mcp-tools.md) | Standard schemas and a client-server boundary let the agent reuse the same bounded repository service. | Direct function calls would remove protocol overhead but provide less standard discovery and transport. The standalone transport remains available. |
| [0009 · Bounded LangGraph agent](decisions/0009-langgraph-agent-orchestration.md) | Explicit nodes and limits make tool calls, evidence validation and fallback easier to trace. | A hand-written loop can work for a small workflow but must enforce the same state transitions and stopping rules. Parallel tools might reduce latency for independent reads but complicate the evidence flow and consume more resources. |
| [0010 · Agent streaming and reports](decisions/0010-agent-streaming-and-execution-reports.md) | Users see tool and planning events during long requests and can inspect a saved report after reload. | A buffered response or logs alone are simpler to serve but provide less progress and less usable history in the browser. |
| [0011 · API-managed MCP](decisions/0011-api-managed-mcp.md) | The SDK transport runs in memory and uses the API's repository scope. Normal setup needs no separate MCP process or listener. | A Compose service or subprocess provides a separate process boundary but adds network, authorization and lifecycle management. |
| [0012 · Mode-specific models](decisions/0012-mode-specific-ollama-models.md) | Qwen can handle tool planning and structured agent answers, while the lighter Llama serves Traditional RAG and provides a fallback. The embedding model stays fixed. | One generation model avoids cold switches but couples tool planning and simple answer generation to the same model choice and performance profile. |

### Implemented limits and possible improvements

- **Retrieval and answer quality.** Valid citations can support only part of an answer, and a conservative gate can reject genuinely relevant sources. The current ranking uses no learned reranker. Multi-source evaluation, claim-level review and a measured prompt-token budget remain useful future work. The English full-text configuration and simple symbol heuristics have limits across languages and coding styles.
- **Indexing scale.** Each selected file costs a GitHub blob request. Repository filtering, large files, rate limits and truncated trees restrict coverage. Full rebuilds and retained old source versions use time and storage. A different fetch strategy or an incremental index would require new design and testing.
- **Local runtime.** Qwen can be slow or fail to load. Model availability means installed, not guaranteed to load or answer before a deadline. In the dual-model MarkupSafe trial, one cold switch to Qwen took 31.284 seconds and one switch back to Llama took 7.876 seconds. Another Qwen request hit a CUDA initialization error and fell back to Llama. These are observations from one setup, not throughput estimates. Mixed-load performance and Phase 4 benchmarking remain evaluation work. [Dual-model validation](DUAL_MODEL_VALIDATION.md)
- **Security scope.** The app is local and single-user. Managed MCP eligibility is a backend policy for the indexed repositories, not a multi-tenant entitlement system. Private source is stored locally and passed to the configured model service. Read-only tools and validation reduce the impact of untrusted repository text but do not make a model immune to prompt injection. Public deployment would need a separate authentication, authorization and secret-management design.
- **Operational scope.** Background jobs and saved chat turns are durable. An unfinished LangGraph run has no checkpoint to resume. Cold model loads, real concurrency, and larger repositories need further profiling. See the [project state](../PROJECT_STATE.md) for the current open work and historical validation milestones.

For a defense, pair live measurements with repeatable tests. [Job claiming tests](../backend/tests/persistence/test_job_claims.py) cover ownership and lease recovery. [Retrieval tests](../backend/tests/rag/test_retrieval.py) cover rank fusion. [Chat streaming tests](../backend/tests/services/test_chat_stream.py) cover state and persistence, and [agent service tests](../backend/tests/services/test_agent.py) exercise bounds, grounding and fallback with controlled inputs. These tests answer different questions from a live run against real GitHub, PostgreSQL and Ollama.

## 7. Worked examples

### Example A — “List the files.”

Choose **Agentic RAG** for an indexed MarkupSafe repository.

1. The API pins the active commit and index, checks MCP eligibility, and discovers tools.
2. `structure_request()` recognizes an inventory-only question. The graph's `plan` node selects `list_directory` with an empty root path. No Qwen planning call is needed.
3. The `tools` node passes the trusted repository UUID to MCP. The server derives immediate root entries from indexed file paths.
4. `verify_directory()` checks that the result belongs to the requested root, repository, commit and index and that its entries are well formed.
5. `format_structure()` creates a list and links to the exact GitHub commit. The graph saves the answer and report. An inventory contains pinned path links and has no code-line citations.
6. The browser displays the saved list and the timeline shows the one tool call. Files excluded by policy and empty directories may be missing from the list.

The [dual-model trial](DUAL_MODEL_VALIDATION.md) observed 11 indexed root entries, one `list_directory` call and zero generation calls at MarkupSafe commit `4e111271b1494995708a9e878a10829b5e10c7ba`. [Structure recognition and rendering](../backend/app/services/structural_evidence.py)

### Example B — “Explain how the escape function works.”

Choose **Traditional RAG** on MarkupSafe. This is an illustrative trace of the current Traditional path. The exact ranking and wording depend on the snapshot and the question.

1. The browser sends the current question to `/chat/stream`. The stream captures the selected active snapshot and announces retrieval.
2. Nomic embeds the question. Dense search can find descriptions of escaping, while the lexical side can find mentions of `escape`. When both lists contain the same definition, RRF raises its score. The diversity pass can bring in other files, such as tests or the Python helper, if they rank well.
3. A useful span from `src/markupsafe/__init__.py` contains the function's behavior. It has a fast path for an exact string, checks for an `__html__` method, and otherwise converts the input to a string and escapes it. An additional helper span can support claims about which characters are replaced. Each returned chunk receives a temporary source number.
4. Llama generates a plain-language explanation with source numbers. If the context contains the definition but lacks a helper implementation, the answer can explain the observed branches without guessing how the helper is implemented. Weak evidence can lead to an insufficient-evidence response.
5. The API validates and converts the referenced source numbers into file/line citations. The browser shows the draft, updates it with checked paragraphs, and receives the final answer after commit. Clicking the definition citation opens that source range.

In a recorded run, Llama did produce an explanation of these branches with three citations when the agent fell back to the shared Traditional pipeline. The live Traditional streaming run on MarkupSafe asked about the library's main purpose and returned a cited README answer. These were separate observations. [Dual-model validation](DUAL_MODEL_VALIDATION.md)

### Example C — “How do URLSafeSerializer and TimestampSigner contribute to timed URL-safe tokens?”

Choose **Agentic RAG** on an indexed `pallets/itsdangerous` repository. A useful answer needs evidence for URL-safe encoding, time-aware signing and how the timed serializer connects them. A nearby test that mentions only a URL-safe serializer cannot support all three claims.

1. The agent pins the active repository snapshot. The planner sees the question, two named entities and the available tool schemas.
2. An illustrative plan is a `search_code` for the URL-safe serializer, followed by `read_file` around the relevant definition in `src/itsdangerous/url_safe.py`. To cover the signing behavior, it might search for `TimestampSigner` and read its definition in `src/itsdangerous/timed.py`. The budget permits four calls. This sequence illustrates possible decisions, not a recorded tool trace.
3. After each call, the host checks the evidence, rejects identical normalized actions, and sends compact observations back to Qwen. If one entity is still missing, the agent can use an unused relevant recovery action when the remaining budget allows it.
4. If the collected sources support the answer, Qwen writes cited sections. The host checks that the cited spans cover the named entities. If they do not, or the draft cannot be supported, the agent can fall back before persistence. Llama receives fresh hybrid results and can reuse relevant verified spans only if the snapshot still matches. It can still return insufficient evidence.
5. The report tells the examiner whether the request ended in Agentic RAG or `rag_fallback`, which model calls occurred and why. The saved answer is separate from the planner's proposed actions.

**Observed limitation:** At itsdangerous commit `672971d66a2ef9f85151e53283113f33d642dabd`, an early trial produced a valid link to a test that did not support a `TimestampSigner` claim. Later checks blocked such an answer. The final targeted trial reported insufficient evidence with no citations. That is a pass for avoiding the unsupported claim and a failure to answer the multi-source question completely. A newer dual-model run on MarkupSafe records an actual Qwen-to-Llama fallback with a cited answer. [Phase 3.3 multi-source validation](PHASE33_VALIDATION.md) · [Dual-model fallback validation](DUAL_MODEL_VALIDATION.md)

## 8. Professor's potential questions

### Architecture and ingestion

| Question | Short answer |
| --- | --- |
| 1. What problem does the project solve? | It helps developers ask questions about a GitHub repository and inspect the exact source behind the answer. |
| 2. What are the main runtime components? | A browser UI, a FastAPI backend, a separate ingestion worker, PostgreSQL with pgvector, Ollama, and GitHub's API. The default MCP server and LangGraph agent run inside the backend. |
| 3. What is RAG? | Retrieve relevant material first and give it to a model when asking for an answer. The repository remains in the index and the model weights stay fixed. |
| 4. Why use FastAPI and React? | FastAPI supports typed validation and streaming routes in Python. React tracks asynchronous progress, chat state and citations. TypeScript describes the frontend data contracts. |
| 5. Why return HTTP 202 after submission? | The API has queued work. The worker may need many GitHub and embedding calls before the repository is ready. |
| 6. Why pin a Git commit? | The branch can move. One SHA keeps retrieval and citations tied to a reproducible revision. |
| 7. What is the difference between a commit SHA, index UUID and policy version? | The SHA identifies Git source. The UUID identifies one build of the local search data. The policy version identifies the file-selection rules used for the build. |
| 8. How does the worker recover if it stops? | Jobs are stored in PostgreSQL. A lease expires if the worker stops renewing it. The first expired attempt can be requeued and a second fails for manual retry. |
| 9. Why split source files into chunks? | Shorter passages are easier to retrieve and send to the model. Overlap retains some context near boundaries, and inclusive line ranges preserve citations. |
| 10. What happens if a rebuild fails? | The incomplete replacement rolls back. A previous active index still answers questions, and the job stores a safe error. |

### Retrieval, embeddings and citations

| Question | Short answer |
| --- | --- |
| 11. What is an embedding? | A numerical vector representing text so a search can compare the query with source chunks. This schema stores 768 values per chunk. |
| 12. Why embed queries and chunks with the same model? | Their vectors need compatible dimensions and a shared meaning space. Changing the embedding model can require rebuilding the repository indexes. |
| 13. What is cosine distance? | It measures how different two vector directions are. In the dense search, a smaller distance means a closer match. |
| 14. Why add sparse search? | Exact filenames and symbols can be strong lexical clues even when embeddings miss them. Path terms receive a higher full-text weight than chunk text. |
| 15. What does RRF do? | It gives a hit more credit when it ranks near the top, then adds credit from both search lists. It does not directly compare raw vector and text scores. |
| 16. Why favor several files in the final context? | A second file can show a test or related definition. The first selection pass accepts at most two chunks per file, then fills leftover slots if needed. |
| 17. Does Traditional RAG send the whole conversation to Llama? | No. It sends the current question and fresh retrieved evidence. The browser loads past messages separately for display. |
| 18. How is a citation created? | The model names a numbered source. The backend validates the ID and builds a GitHub URL from that chunk's actual file, commit and line range. |
| 19. Does a valid citation prove that a claim is correct? | No. It proves the answer references a known span. The span can still be irrelevant to a particular claim, so claim-level review matters. |
| 20. Can the app say a feature is absent because search found nothing? | Not from that alone. Missing evidence should cause abstention. A verified inventory can only say what was visible in the active index. |
| 21. Does PostgreSQL have a dedicated combined full-text index or an ANN index here? | The migrations create the vector extension and relational constraints. The current combined full-text expression and cosine query do not use a dedicated GIN or approximate vector index defined by the project. |

### Agent, MCP and model runtime

| Question | Short answer |
| --- | --- |
| 22. Why have both Traditional and Agentic RAG? | Traditional RAG is simpler and usually faster for direct queries. Agentic RAG can adapt its next search or file read based on the evidence it already found. |
| 23. What is MCP? | A protocol for discovering tools and requesting structured actions. The app uses it for four read-only operations over indexed data. |
| 24. What is the difference between MCP and LangGraph? | MCP describes and transports tool calls. LangGraph decides when the application should plan, call a tool, validate evidence, generate or save. |
| 25. What are the four tools? | `search_code` finds indexed snippets, `read_file` reads a known range, `list_directory` lists immediate indexed paths, and `get_dependencies` summarizes supported manifests. |
| 26. Why use MCP when the server is local? | It keeps the tool contract separate from the planner. The same service can be accessed through in-memory transport or the optional loopback server. |
| 27. Does Qwen decide which repository it can read? | No. FastAPI uses the selected repository ID, the agent inserts it, and the MCP client and server check the scope. |
| 28. How does the graph avoid an infinite loop? | It limits tool calls and planning retries, rejects duplicate actions, stops after too many tool failures, and enforces a graph timeout and recursion cap. |
| 29. What is bounded recovery? | The planner can correct a rejected action within its retry budget. The host can also choose one valid untried recovery action, still within the four-tool budget. |
| 30. Does Agentic RAG always call an LLM? | No. Recognized inventory questions can use verified directory metadata, and dependency questions can use parsed manifest data. |
| 31. When does Agentic RAG fall back to Llama? | After eligible failures before persistence, such as insufficient verified evidence or a Qwen failure. Explicit authorization denial and uncertain persistence do not trigger another answer attempt. |
| 32. Does a fallback report prove that Llama generated text? | No. A fallback can stop at the local evidence gate or format a deterministic response. Look for the actual invocation event. |
| 33. What does Ollama provide? | It loads models locally and exposes APIs for embeddings and generation. It manages model residency. Cold loads still take time and depend on hardware. |
| 34. Why use separate generation models? | Qwen is configured for agent planning and answers. Llama handles direct questions and provides a lighter fallback. Nomic remains the embedding model for both. |

### Streaming, security, concurrency and evaluation

| Question | Short answer |
| --- | --- |
| 35. Why use NDJSON for the browser? | Each line is an independent JSON event. A single POST can stream status, provisional text or execution events, and one final saved answer. |
| 36. Why can draft text change during streaming? | It appears before the full structured output and citation checks finish. A later checkpoint or final answer can revise or remove a draft. |
| 37. Can a disconnected browser lose a committed turn? | It can miss the final event. The committed turn stays in PostgreSQL and reappears when history reloads. |
| 38. How do simultaneous answers keep their order? | The final save locks the repository row, rechecks the index and allocates two consecutive message sequence numbers. A database uniqueness constraint protects those numbers. |
| 39. What happens if a rebuild activates during a question? | The answer path checks the snapshot again before saving. An agent may fall back before persistence; an outdated turn cannot commit as if it still used the active snapshot. |
| 40. How are private repositories handled? | The backend token reads authorized GitHub data and stores indexed text locally. A user's browser account separately determines access to external GitHub links. |
| 41. Is repository text safe to treat as instructions? | No. It is untrusted input. The planner treats it as data, tools are read-only, and the host validates commands and scope. These controls reduce risk without eliminating prompt injection. |
| 42. What does an execution report measure? | It records modes, models, tool actions, observed durations, source counts and fallback. Token counts depend on the provider. An invocation duration alone does not identify where the wait happened. |
| 43. What determines performance? | GitHub API round trips and embedding work dominate a large import. Query time can include database search, model loading, inference and several sequential tool calls. Streaming improves feedback during the wait. |
| 44. How would you evaluate the system fairly? | Fix the repository commit, prepare questions with expected claims and citations, score relevance and coverage, and measure cold and warm runs separately. Report failures and abstentions as well as successes. |
| 45. What is the most important current limitation? | Multi-source completeness is still unreliable. The app can abstain safely and cite valid sources, but those safeguards do not guarantee that it answers every part of a question. |
