# GitHub Repository RAG

A single-user local web app that indexes public or private GitHub repositories and answers questions with commit-pinned file and line citations.

The app persists one conversation per repository, indexes in a separate worker, combines vector and keyword retrieval, and streams cited answers in the browser. See `PROJECT_STATE.md` for current verification and open work. The proposed frontend redesign is documented in `ui-improvements.md`.

## Run locally

1. Copy `.env.example` to `.env` and set your GitHub token. Keep `.env` private. The example uses Ollama's local OpenAI-compatible endpoint for answers and local Ollama for embeddings.
2. Check the local Ollama models with `ollama list`. Traditional RAG and agent fallback use `github-rag-llama3.1:8k`. Agentic RAG uses `github-rag-qwen:8k`. If the app aliases need to be created from the installed base models, use `ollama create github-rag-llama3.1:8k -f ollama/Modelfile` and `ollama create github-rag-qwen:8k -f ollama/Modelfile.qwen`. The embedding model remains `nomic-embed-text:latest`. See [dual-model configuration and rollback](docs/DUAL_MODEL_VALIDATION.md).
3. Start PostgreSQL: `docker compose up -d postgres`.
4. Start the API:

   ```powershell
   cd backend
   alembic upgrade head
   uvicorn app.main:app --reload
   ```

5. In a second terminal, start the ingestion worker (from the repository root):

   ```powershell
   cd backend
   python -m app.worker
   ```

6. In a third terminal, start the web app:

   ```powershell
   cd frontend
   npm install
   npm run dev
   ```

Vite proxies `/repositories` requests to FastAPI at `http://127.0.0.1:8000` during local development.

### Agentic RAG

The API manages MCP by default. Index a repository, select it in the browser, and choose **Agentic RAG**. The backend allowlist uses active repository indexes. An operator can further restrict it with MCP_ALLOWED_REPOSITORY_IDS. **Traditional RAG** continues to work during an MCP outage, and a draft can be typed in either mode.

The browser uses POST /repositories/{repository_id}/agent/stream for Agentic RAG. The stream shows tool activity before it delivers the saved, grounded answer. The non-streaming POST /repositories/{repository_id}/agent route remains available for API clients. Responses distinguish agent answers from traditional fallback.

### Standalone MCP debugging

Set MCP_MODE=external in the API terminal environment if you want the API to use the standalone loopback service. From backend, run python -m app.mcp.server with one or more explicit repository UUIDs from GET /repositories. Positional IDs override MCP_ALLOWED_REPOSITORY_IDS for that CLI process. The standalone listener defaults to port 8001 at /mcp. Restart it to change its explicit allowlist. This step is only for external mode.

Adding a repository returns immediately with a queued job. Keep the worker terminal running to download and index files. If it is stopped, the library shows “Waiting for worker”; restart it to resume queued jobs. Failed jobs remain visible with a Retry action. A rebuild keeps the prior index available until a replacement succeeds.
R Markdown (`.rmd`/`.Rmd`) files are eligible for indexing. For a repository indexed before this change, use Rebuild in the library; the updated selection-policy version reindexes it even if its commit has not changed. Restart the API after changing the model variables in `.env`.

## Verify

```powershell
cd backend; alembic upgrade head; python -m pytest -q
cd ..\frontend; npm test -- --run; npm run build
```
