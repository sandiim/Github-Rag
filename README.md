# GitHub Repository RAG

A single-user local web app that indexes public or private GitHub repositories and answers questions with commit-pinned file and line citations.

The app stores one conversation per repository, indexes in a separate worker, and streams answers with commit-pinned citations. See [PROJECT_STATE.md](PROJECT_STATE.md) for current verification and open work.

## Local setup on Windows

Run the following steps in PowerShell. Run commands from the repository root unless a step tells you to enter a subdirectory.

### 1. Install the prerequisites

| Download | What to install |
| --- | --- |
| [Git for Windows](https://git-scm.com/download/win) | Git, if you plan to clone the repository. You can also download and extract the project ZIP from GitHub. |
| [Python for Windows](https://www.python.org/downloads/windows/) | Python **3.13** is the verified choice. Make sure `python` resolves to that installation in PowerShell. |
| [Node.js](https://nodejs.org/en/download) | **Node.js 24 LTS, version 24.15.0 or newer in the 24.x series**. The installer includes npm. This choice satisfies the frontend lockfile, including the test tools. |
| [Docker Desktop for Windows](https://docs.docker.com/desktop/setup/install/windows-install/) | Docker Desktop with Compose v2 and Linux containers. Follow the installer’s WSL 2 setup if using the default backend. Compose pulls PostgreSQL with pgvector in step 5. |
| [Ollama for Windows](https://ollama.com/download/windows) | A current Ollama release with support for the Qwen model. The project was verified with Ollama **0.40.19**. |

Open a new PowerShell terminal after installation. Start Docker Desktop and Ollama, then check that the tools are available.

```powershell
git --version
python --version
node --version
npm.cmd --version
docker info --format '{{.ServerVersion}}'
docker compose version
ollama --version
Invoke-RestMethod http://127.0.0.1:11434/api/version
```

Skip the Git check if you downloaded the ZIP. If the Ollama API check fails, open Ollama from the Start menu. If you installed the CLI without the desktop app, run `ollama serve` in a separate terminal and leave it running.

### 2. Get the project and configure GitHub access

If you already have the project, open its folder in PowerShell. To clone it, copy the project's HTTPS URL from **Code → HTTPS** on GitHub and use the following commands.

```powershell
$repoUrl = Read-Host 'Paste the project HTTPS clone URL'
git clone $repoUrl Github_RAG
Set-Location .\Github_RAG
```

Create a GitHub personal access token. For private repositories, select the matching resource owner and repositories, and grant **Contents: Read-only**. If an organization requires token approval, wait for approval before adding its repositories. [GitHub token setup](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens) · [GitHub repository read permissions](https://docs.github.com/en/rest/git/blobs#get-a-blob)

Create the root `.env` from the template if it does not already exist. Open it locally and paste your token into the `GITHUB_TOKEN=` line. Keep it private.

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
notepad .env
```

For the default local setup, keep the database and Ollama settings from the template. `OPENAI_API_KEY=ollama` is the local Ollama placeholder. Agentic RAG uses API-managed MCP by default.

### 3. Install the project dependencies

Create a virtual environment and install the Python packages declared by the backend.

```powershell
Set-Location .\backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
Set-Location ..
```

Install the frontend packages from the lockfile.

```powershell
Set-Location .\frontend
npm.cmd ci
Set-Location ..
```

### 4. Download the Ollama models and create the app aliases

Check `ollama list` first. Skip a pull if that exact model tag is installed, and skip an alias creation if the alias is already available.

| Model to download | Use |
| --- | --- |
| [`llama3.1:latest`](https://ollama.com/library/llama3.1) | Base model for Traditional RAG and agent fallback |
| [`nomic-embed-text:latest`](https://ollama.com/library/nomic-embed-text) | Embeddings for indexing and retrieval in both modes |
| [`qwen3.8:27b`](https://ollama.com/library/qwen3.8:27b) | Base model for Agentic RAG |

```powershell
ollama pull llama3.1:latest
ollama pull nomic-embed-text:latest
ollama pull qwen3.8:27b

ollama create github-rag-llama3.1:8k -f .\ollama\Modelfile
ollama create github-rag-qwen:8k -f .\ollama\Modelfile.qwen
ollama list
```

For **Traditional RAG only**, the Llama alias and Nomic embedding model are sufficient. Qwen is a large download and may load slowly or fail to load on hardware with limited memory. [Model validation and rollback](docs/DUAL_MODEL_VALIDATION.md)

### 5. Start PostgreSQL

```powershell
docker compose up -d --wait postgres
docker compose ps postgres
```

On the first run, Compose downloads the PostgreSQL 16 image with pgvector. The default host port is `5432`. PostgreSQL stores indexes and chat history in the Compose volume.

### 6. Apply migrations and start FastAPI

In **terminal 1**, start from the repository root.

```powershell
Set-Location .\backend
.\.venv\Scripts\python.exe -m alembic upgrade head
```

Confirm that migrations succeeded before starting the API in the same terminal.

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

If you customized `DATABASE_URL` in `.env`, set the same value as `$env:DATABASE_URL` in the migration terminal before running Alembic. Alembic reads the process environment and otherwise uses the default from `backend/alembic.ini`.

### 7. Start the ingestion worker

In **terminal 2**, start from the repository root and leave the worker running to process new repositories, retries, and rebuilds.

```powershell
Set-Location .\backend
.\.venv\Scripts\python.exe -m app.worker
```

### 8. Start the frontend and ask your first question

In **terminal 3**, start from the repository root.

```powershell
Set-Location .\frontend
npm.cmd run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

1. Open [the frontend](http://127.0.0.1:5173). The development proxy forwards repository requests to [FastAPI](http://127.0.0.1:8000). Interactive API documentation is available at [Swagger UI](http://127.0.0.1:8000/docs).
2. Click **Add repository** and paste an HTTPS GitHub repository URL, such as `https://github.com/pallets/markupsafe`.
3. Wait for the repository to show **Ready**. Select it and ask a question such as “What is the main purpose of MarkupSafe?”
4. Choose **Traditional RAG** to answer with Llama or **Agentic RAG** to use Qwen and the repository tools. If Agentic RAG falls back, Llama handles Traditional generation and the execution report shows the fallback. The API manages MCP for ready repositories and can restrict access through `MCP_ALLOWED_REPOSITORY_IDS`.

## Check or stop the stack

Run these checks from the repository root in a separate terminal.

```powershell
docker compose ps postgres
Invoke-RestMethod http://127.0.0.1:11434/api/version
Invoke-RestMethod http://127.0.0.1:8000/health
Invoke-RestMethod http://127.0.0.1:8000/repositories/model-availability
```

- **Waiting for worker** means the ingestion worker needs to be started or restarted. Failed jobs expose a **Retry** action. Rebuilding keeps the prior index available until the replacement succeeds.
- **GitHub access fails** when the token is invalid, expired, or missing access to that repository. Update the token in `.env` and restart the API and worker.
- **A generation model is missing** means its exact alias is absent from Ollama. Check `ollama list` and follow step 4. Restart the API after changing model settings in `.env`.
- **Agentic RAG is unavailable** can indicate a missing model or an MCP connection or authorization issue. Check the message in the chat header. Traditional RAG can still run with Llama and the embeddings available.

For later sessions, start Docker Desktop and Ollama, then repeat steps 5–8. Stop the foreground processes with Ctrl+C in their terminals. From the repository root, `docker compose stop postgres` stops the database and keeps its data volume.

## Optional developer checks

From the repository root, install pytest into the backend virtual environment and run the suites.

```powershell
Set-Location .\backend
.\.venv\Scripts\python.exe -m pip install pytest
.\.venv\Scripts\python.exe -m pytest -q
Set-Location ..\frontend
npm.cmd test -- --run
npm.cmd run build
```

### Standalone MCP debugging

The regular startup uses managed MCP. To debug the standalone service, first get the indexed repository's UUID from `GET /repositories` while the API is running. In another terminal from the repository root, run:

```powershell
$repositoryId = Read-Host 'Paste the indexed repository UUID'
Set-Location .\backend
.\.venv\Scripts\python.exe -m app.mcp.server $repositoryId
```

The listener uses `http://127.0.0.1:8001/mcp` by default. Positional UUIDs override `MCP_ALLOWED_REPOSITORY_IDS` for this process. In the API terminal, stop FastAPI with Ctrl+C, set `$env:MCP_MODE = 'external'`, and rerun the FastAPI command from step 6. To return to managed MCP, set `$env:MCP_MODE = 'managed'` and restart FastAPI.
