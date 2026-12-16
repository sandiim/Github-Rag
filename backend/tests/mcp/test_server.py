import uuid
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from mcp import Client
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.mcp.client import MCPArgumentsError, MCPToolFailure, RepositoryMCPClient
from app.mcp.server import create_mcp_server, main
from app.persistence.models import Base, Repository, SourceFile
from app.rag.retrieval import RetrievedChunk


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.parametrize("allowlist", ["", "not-a-uuid", "00000000-0000-0000-0000-000000000001,"])
def test_startup_rejects_missing_or_invalid_allowlist(monkeypatch, allowlist) -> None:
    monkeypatch.setattr("app.mcp.server.Settings", lambda: SimpleNamespace(
        mcp_allowed_repository_ids=allowlist,
    ))
    monkeypatch.setattr("app.mcp.server.create_session_factory", lambda _: pytest.fail(
        "Database should not be opened for an invalid allowlist"
    ))
    with pytest.raises(SystemExit, match="MCP_ALLOWED_REPOSITORY_IDS"):
        main()


def test_positional_repository_id_authorizes_local_server(monkeypatch) -> None:
    selected = uuid.uuid4()
    configured = uuid.uuid4()
    observed = {}

    monkeypatch.setattr("app.mcp.server.Settings", lambda: SimpleNamespace(
        mcp_allowed_repository_ids=str(configured), database_url="unused",
        ollama_base_url="http://localhost:11434", effective_embedding_model="unused", mcp_port=8001,
    ))
    monkeypatch.setattr("app.mcp.server.create_session_factory", lambda _: object())

    class FakeServer:
        def run(self, **kwargs):
            observed["run"] = kwargs

    def fake_create_server(allowed, factory, retriever_factory):
        observed["allowed"] = allowed
        return FakeServer()

    monkeypatch.setattr("app.mcp.server.create_mcp_server", fake_create_server)
    main([str(selected)])
    assert observed["allowed"] == frozenset({selected})
    assert observed["run"]["host"] == "127.0.0.1"


def test_invalid_positional_repository_id_stops_before_database(monkeypatch) -> None:
    monkeypatch.setattr("app.mcp.server.Settings", lambda: SimpleNamespace(
        mcp_allowed_repository_ids="",
    ))
    monkeypatch.setattr("app.mcp.server.create_session_factory", lambda _: pytest.fail(
        "Database should not be opened for an invalid repository ID"
    ))
    with pytest.raises(SystemExit, match="repository UUIDs"):
        main(["not-a-uuid"])


@pytest.fixture
def server_setup():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    class TrackedSession(Session):
        closed = False

        def close(self):
            self.closed = True
            super().close()

    factory = sessionmaker(engine, class_=TrackedSession)
    allowed_id, other_id, active = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with factory() as session:
        session.add_all([
            Repository(id=allowed_id, url="https://github.com/a/one", full_name="a/one",
                       active_commit_sha="commit-1", active_index_version=active, status="ready"),
            Repository(id=other_id, url="https://github.com/b/two", full_name="b/two",
                       active_commit_sha="commit-2", active_index_version=uuid.uuid4(), status="ready"),
        ])
        session.add_all([
            SourceFile(repository_id=allowed_id, index_version=active, commit_sha="commit-1",
                       path="src/main.py", content="first\nsecond\nthird"),
            SourceFile(repository_id=allowed_id, index_version=active, commit_sha="commit-1",
                       path="pyproject.toml", content='[project]\ndependencies = ["fastapi"]'),
            SourceFile(repository_id=allowed_id, index_version=uuid.uuid4(), commit_sha="old",
                       path="src/old.py", content="stale"),
            SourceFile(repository_id=other_id, index_version=uuid.uuid4(), commit_sha="commit-2",
                       path="private.py", content="other secret"),
        ])
        session.commit()

    sessions = []

    @contextmanager
    def tracked_session():
        with factory() as session:
            sessions.append(session)
            yield session

    class Retriever:
        def retrieve(self, repository_id, question, limit=6):
            assert repository_id == allowed_id
            return [RetrievedChunk("src/main.py", "first\nsecond", 1, 2, "commit-1", 0.8)]

    server = create_mcp_server(
        frozenset({allowed_id}), tracked_session, lambda session: Retriever(),
    )
    yield server, allowed_id, other_id, sessions
    engine.dispose()


@pytest.mark.anyio
async def test_discovers_four_tools_with_bounded_schemas(server_setup) -> None:
    server, _, _, _ = server_setup
    async with Client(server, raise_exceptions=True) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
    assert set(tools) == {"search_code", "read_file", "list_directory", "get_dependencies"}
    assert "repository_id" in tools["search_code"].input_schema["required"]
    assert "query" in tools["search_code"].input_schema["required"]
    assert tools["search_code"].input_schema["properties"]["limit"]["maximum"] == 6


@pytest.mark.anyio
async def test_all_tools_return_active_source_metadata(server_setup) -> None:
    server, allowed_id, _, sessions = server_setup
    async with Client(server, raise_exceptions=True) as client:
        search = await client.call_tool("search_code", {"repository_id": str(allowed_id), "query": "first"})
        source = await client.call_tool("read_file", {
            "repository_id": str(allowed_id), "path": "src/main.py", "start_line": 2,
            "end_line": 3,
        })
        directory = await client.call_tool("list_directory", {"repository_id": str(allowed_id)})
        deps = await client.call_tool("get_dependencies", {"repository_id": str(allowed_id)})

    assert not search.is_error, search.content
    assert not source.is_error, source.content
    assert not directory.is_error, directory.content
    assert not deps.is_error, deps.content
    hit = search.structured_content["results"][0]
    assert (hit["path"], hit["commit_sha"], hit["start_line"], hit["end_line"], hit["score"]) == (
        "src/main.py", "commit-1", 1, 2, 0.8,
    )
    assert source.structured_content["content"] == "second\nthird"
    assert source.structured_content["commit_sha"] == "commit-1"
    assert directory.structured_content["files"] == ["pyproject.toml"]
    assert directory.structured_content["directories"] == ["src"]
    assert deps.structured_content["manifests"][0]["dependencies"] == ["fastapi"]
    assert "requirements.txt" in deps.structured_content["unavailable"]
    assert len(sessions) == 4
    assert all(session.closed for session in sessions)


@pytest.mark.anyio
async def test_rejects_unauthorized_and_missing_repositories(server_setup) -> None:
    server, _, other_id, sessions = server_setup
    async with Client(server) as client:
        denied = await client.call_tool("read_file", {
            "repository_id": str(other_id), "path": "private.py",
        })
        missing = await client.call_tool("list_directory", {
            "repository_id": str(uuid.uuid4()),
        })
        invalid = await client.call_tool("search_code", {
            "repository_id": "not-a-uuid", "query": "test",
        })
    assert denied.is_error and missing.is_error and invalid.is_error
    assert "other secret" not in str(denied.content)
    assert "Repository is not available" in str(denied.content)
    assert sessions == []


@pytest.mark.anyio
async def test_size_limits_and_missing_file_are_tool_errors(server_setup) -> None:
    server, allowed_id, _, _ = server_setup
    async with Client(server) as client:
        oversized = await client.call_tool("search_code", {
            "repository_id": str(allowed_id), "query": "first", "limit": 100,
        })
        missing = await client.call_tool("read_file", {
            "repository_id": str(allowed_id), "path": "missing.py",
        })
        stale = await client.call_tool("read_file", {
            "repository_id": str(allowed_id), "path": "src/old.py",
        })
    assert oversized.is_error and missing.is_error and stale.is_error
    assert "stale" not in str(stale.content)


@pytest.mark.anyio
async def test_availability_resource_checks_only_the_selected_repository(server_setup) -> None:
    server, allowed_id, other_id, _ = server_setup
    async with Client(server, raise_exceptions=True) as client:
        allowed = await client.read_resource(f"repository://availability/{allowed_id}")
        denied = await client.read_resource(f"repository://availability/{other_id}")
    assert allowed.contents[0].text == "allowed"
    assert denied.contents[0].text == "denied"

@pytest.fixture
def managed_sessions(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'managed.db'}")
    Base.metadata.create_all(engine)
    yield sessionmaker(engine)
    engine.dispose()


@pytest.mark.anyio
async def test_managed_mcp_tracks_active_indexes_without_restarting_and_scopes_clients(managed_sessions):
    sessions = managed_sessions
    existing_id = uuid.uuid4()
    new_id, unknown_id = uuid.uuid4(), uuid.uuid4()
    with sessions.begin() as session:
        session.add(Repository(
            id=existing_id, url="https://github.com/a/existing", full_name="a/existing",
            active_commit_sha="existing", active_index_version=uuid.uuid4(),
        ))
    server = create_mcp_server(frozenset(), sessions, lambda _: None, indexed_allowlist=True)

    async with RepositoryMCPClient(server, repository_id=new_id) as selected:
        assert not await selected.repository_allowed(new_id)
        assert not await selected.repository_allowed(existing_id)
        with pytest.raises(MCPArgumentsError, match="does not match"):
            await selected.call_tool("list_directory", {"repository_id": str(existing_id)})

        with sessions.begin() as session:
            session.add(Repository(id=new_id, url="https://github.com/a/new", full_name="a/new"))
        assert not await selected.repository_allowed(new_id)

        with sessions.begin() as session:
            repo = session.get(Repository, new_id)
            repo.active_commit_sha = "new-commit"
            repo.active_index_version = uuid.uuid4()
        assert await selected.repository_allowed(new_id)
        assert set(await selected.discover_tools()) == {
            "search_code", "read_file", "list_directory", "get_dependencies",
        }
        result = await selected.call_tool("list_directory", {"repository_id": str(new_id)})
        assert result["files"] == []
        with sessions.begin() as session:
            session.get(Repository, new_id).active_commit_sha = None
        assert not await selected.repository_allowed(new_id)
        with pytest.raises(MCPToolFailure, match="Repository is not available"):
            await selected.call_tool("list_directory", {"repository_id": str(new_id)})

    async with Client(server) as unbound:
        denied = await unbound.call_tool("list_directory", {"repository_id": str(unknown_id)})
        assert denied.is_error


@pytest.mark.anyio
async def test_managed_mcp_honors_explicit_operator_restriction(managed_sessions):
    sessions = managed_sessions
    allowed_id, other_id = uuid.uuid4(), uuid.uuid4()
    with sessions.begin() as session:
        for repository_id in (allowed_id, other_id):
            session.add(Repository(
                id=repository_id, url=f"https://github.com/a/{repository_id}",
                full_name=f"a/{repository_id}", active_commit_sha="commit",
                active_index_version=uuid.uuid4(),
            ))
    server = create_mcp_server(frozenset({allowed_id}), sessions, lambda _: None, indexed_allowlist=True)
    async with RepositoryMCPClient(server) as client:
        assert await client.repository_allowed(allowed_id)
        assert not await client.repository_allowed(other_id)
