import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.persistence.models import Base, Repository, SourceFile
from app.rag.retrieval import RetrievedChunk
from app.services.repository_tools import RepositoryToolService, _manifest_dependencies


class RetrieverStub:
    def __init__(self, hits: list[RetrievedChunk]) -> None:
        self.hits = hits
        self.calls: list[tuple[uuid.UUID, str, int]] = []

    def retrieve(self, repository_id: uuid.UUID, question: str, limit: int = 6) -> list[RetrievedChunk]:
        self.calls.append((repository_id, question, limit))
        return self.hits[:limit]


@pytest.fixture
def indexed_session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        active = uuid.uuid4()
        old = uuid.uuid4()
        repository = Repository(
            url="https://github.com/acme/widgets", full_name="acme/widgets", status="ready",
            active_commit_sha="abc123", active_index_version=active,
        )
        other = Repository(
            url="https://github.com/other/widgets", full_name="other/widgets", status="ready",
            active_commit_sha="abc123", active_index_version=uuid.uuid4(),
        )
        session.add_all([repository, other])
        session.flush()
        session.add_all([
            SourceFile(repository_id=repository.id, index_version=active, commit_sha="abc123",
                       path="src/a.py", content="one\ntwo\nthree\nfour"),
            SourceFile(repository_id=repository.id, index_version=active, commit_sha="abc123",
                       path="src/nested/b.py", content="b"),
            SourceFile(repository_id=repository.id, index_version=active, commit_sha="abc123",
                       path="pyproject.toml", content='[project]\ndependencies = ["fastapi>=0.1"]'),
            SourceFile(repository_id=repository.id, index_version=active, commit_sha="abc123",
                       path="package.json", content='{"dependencies":{"react":"^19"}}'),
            SourceFile(repository_id=repository.id, index_version=old, commit_sha="abc123",
                       path="src/a.py", content="stale same commit"),
            SourceFile(repository_id=other.id, index_version=other.active_index_version,
                       commit_sha="abc123", path="src/private.py", content="secret"),
        ])
        session.flush()
        yield session, repository, other


def test_search_reuses_retrieval_and_keeps_source_metadata(indexed_session) -> None:
    session, repository, _ = indexed_session
    hit = RetrievedChunk("src/a.py", "one\ntwo", 1, 2, "abc123", 0.73)
    retriever = RetrieverStub([hit])
    result = RepositoryToolService(session, retriever).search_code(repository.id, "where?", limit=1)

    assert retriever.calls == [(repository.id, "where?", 1)]
    assert result[0].path == "src/a.py"
    assert result[0].content == "one\ntwo"
    assert (result[0].start_line, result[0].end_line, result[0].commit_sha) == (1, 2, "abc123")
    assert result[0].score == 0.73
    assert not session.new and not session.dirty


def test_search_rejects_out_of_scope_hits_and_limits(indexed_session) -> None:
    session, repository, _ = indexed_session
    retriever = RetrieverStub([
        RetrievedChunk("src/private.py", "secret", 1, 1, "abc123", 0.9),
        RetrievedChunk("src/a.py", "one", 1, 1, "old-sha", 0.8),
    ])
    service = RepositoryToolService(session, retriever)
    assert service.search_code(repository.id, "where?") == []
    with pytest.raises(ValueError):
        service.search_code(repository.id, "where?", limit=100)
    with pytest.raises(LookupError):
        service.search_code(uuid.uuid4(), "where?")


def test_search_caps_returned_lines_and_bytes(indexed_session) -> None:
    session, repository, _ = indexed_session
    text = "\n".join(["é" * 100] * 100)
    session.add(SourceFile(
        repository_id=repository.id, index_version=repository.active_index_version,
        commit_sha="abc123", path="src/long.py", content=text,
    ))
    session.flush()
    hit = RetrievedChunk("src/long.py", text, 1, 100, "abc123", 0.5)
    result = RepositoryToolService(session, RetrieverStub([hit])).search_code(repository.id, "long")
    assert len(result) == 1
    assert result[0].truncated
    assert result[0].end_line <= 80
    assert len(result[0].content.encode("utf-8")) <= 8192


def test_read_file_uses_active_version_and_line_bounds(indexed_session) -> None:
    session, repository, other = indexed_session
    service = RepositoryToolService(session, RetrieverStub([]))
    result = service.read_file(repository.id, "src/a.py", start_line=2, end_line=3)

    assert result.content == "two\nthree"
    assert (result.path, result.commit_sha, result.start_line, result.end_line) == (
        "src/a.py", "abc123", 2, 3,
    )
    with pytest.raises(LookupError):
        service.read_file(repository.id, "src/private.py")
    with pytest.raises(LookupError):
        service.read_file(other.id, "src/a.py")
    with pytest.raises(ValueError):
        service.read_file(repository.id, "src/a.py", start_line=3, end_line=2)
    assert not session.new and not session.dirty


def test_read_file_caps_lines_and_utf8_bytes(indexed_session) -> None:
    session, repository, _ = indexed_session
    active = repository.active_index_version
    session.add(SourceFile(repository_id=repository.id, index_version=active, commit_sha="abc123",
                           path="src/large.py", content="é" * 10000 + "\nnext"))
    session.flush()
    result = RepositoryToolService(session, RetrieverStub([])).read_file(repository.id, "src/large.py")
    assert len(result.content.encode("utf-8")) <= 8192
    assert result.truncated
    assert result.end_line == 1
    with pytest.raises(ValueError):
        RepositoryToolService(session, RetrieverStub([])).read_file(
            repository.id, "src/a.py", end_line=201,
        )


def test_directory_lists_immediate_active_children_only(indexed_session) -> None:
    session, repository, _ = indexed_session
    service = RepositoryToolService(session, RetrieverStub([]))
    root = service.list_directory(repository.id)
    src = service.list_directory(repository.id, "src")

    assert root.files == ["package.json", "pyproject.toml"]
    assert root.directories == ["src"]
    assert src.files == ["src/a.py"]
    assert src.directories == ["src/nested"]
    with pytest.raises(LookupError):
        service.list_directory(repository.id, "missing")
    with pytest.raises(ValueError):
        service.list_directory(repository.id, "../other")


def test_directory_caps_total_output_bytes(indexed_session) -> None:
    session, repository, _ = indexed_session
    for number in range(100):
        session.add(SourceFile(
            repository_id=repository.id, index_version=repository.active_index_version,
            commit_sha="abc123", path=f"many/{number:03d}-" + "a" * 200, content="x",
        ))
    session.flush()
    result = RepositoryToolService(session, RetrieverStub([])).list_directory(repository.id, "many")
    assert result.truncated
    assert sum(len(path.encode("utf-8")) for path in result.files + result.directories) <= 8192


def test_dependencies_parse_indexed_manifests_and_report_excluded(indexed_session) -> None:
    session, repository, _ = indexed_session
    result = RepositoryToolService(session, RetrieverStub([])).get_dependencies(repository.id)

    assert [(item.path, item.dependencies) for item in result.manifests] == [
        ("package.json", ["react ^19"]),
        ("pyproject.toml", ["fastapi>=0.1"]),
    ]
    assert all(item.commit_sha == "abc123" for item in result.manifests)
    assert "requirements.txt" in result.unavailable
    assert "excluded" in result.unavailable["requirements.txt"]
    assert "src/private.py" not in str(result)


def test_dependencies_report_missing_manifests(indexed_session) -> None:
    session, _, other = indexed_session
    result = RepositoryToolService(session, RetrieverStub([])).get_dependencies(other.id)
    assert result.manifests == []
    assert result.unavailable["pyproject.toml"] == "not present in active index"
    assert result.unavailable["package.json"] == "not present in active index"


def test_dependencies_include_nested_package_manifests(indexed_session) -> None:
    session, repository, _ = indexed_session
    session.add(SourceFile(
        repository_id=repository.id, index_version=repository.active_index_version,
        commit_sha="abc123", path="frontend/package.json",
        content='{"devDependencies":{"vite":"^6"}}',
    ))
    session.flush()
    result = RepositoryToolService(session, RetrieverStub([])).get_dependencies(repository.id)
    nested = next(item for item in result.manifests if item.path == "frontend/package.json")
    assert nested.dependencies == []
    assert nested.development_dependencies == ["vite ^6"]
    assert nested.runtime_declaration == "not_declared"
    assert nested.commit_sha == "abc123"


def test_manifest_categories_and_empty_runtime_are_kept_separate() -> None:
    project = _manifest_dependencies("pyproject.toml", """
[project]
dependencies = []
[project.optional-dependencies]
security = ["cryptography>=42"]
[dependency-groups]
dev = ["pytest>=8"]
[build-system]
requires = ["flit_core>=3"]
[tool.hatch.envs.docs]
dependencies = ["sphinx>=7"]
""")
    assert project.runtime == []
    assert project.runtime_declaration == "declared_empty"
    assert project.development == ["pytest>=8", "sphinx>=7"]
    assert project.optional == {"security": ["cryptography>=42"]}
    assert project.build == ["flit_core>=3"]

    package = _manifest_dependencies("package.json", (
        '{"dependencies":{"react":"^19"},"devDependencies":{"vite":"^6"},'
        '"optionalDependencies":{"fsevents":"^2"}}'
    ))
    assert package.runtime == ["react ^19"]
    assert package.development == ["vite ^6"]
    assert package.optional["optional"] == ["fsevents ^2"]


def test_manifest_without_runtime_field_differs_from_empty_and_unparseable(indexed_session) -> None:
    session, repository, _ = indexed_session
    session.add_all([
        SourceFile(repository_id=repository.id, index_version=repository.active_index_version,
                   commit_sha="abc123", path="apps/empty/pyproject.toml",
                   content="[project]\ndependencies = []"),
        SourceFile(repository_id=repository.id, index_version=repository.active_index_version,
                   commit_sha="abc123", path="apps/bad/pyproject.toml", content="[project\n"),
    ])
    session.flush()
    result = RepositoryToolService(session, RetrieverStub([])).get_dependencies(repository.id)
    empty = next(item for item in result.manifests if item.path == "apps/empty/pyproject.toml")
    assert empty.runtime_declaration == "declared_empty"
    assert result.unavailable["apps/bad/pyproject.toml"] == "indexed manifest could not be parsed"


def test_dependencies_cap_manifests_without_reporting_indexed_root_as_missing(indexed_session) -> None:
    session, repository, _ = indexed_session
    for number in range(12):
        session.add(SourceFile(
            repository_id=repository.id, index_version=repository.active_index_version,
            commit_sha="abc123", path=f"apps/{number:02d}/package.json",
            content='{"dependencies":{"library":"1"}}',
        ))
    session.flush()
    result = RepositoryToolService(session, RetrieverStub([])).get_dependencies(repository.id)
    assert result.truncated
    assert len(result.manifests) == 10
    assert {"package.json", "pyproject.toml"}.issubset(
        {manifest.path for manifest in result.manifests}
    )
    assert "package.json" not in result.unavailable
    assert "pyproject.toml" not in result.unavailable


def test_tool_queries_do_not_flush_unrelated_pending_changes(indexed_session) -> None:
    session, repository, _ = indexed_session
    pending = Repository(
        url="https://github.com/pending/repo", full_name="pending/repo", status="pending",
    )
    session.add(pending)
    service = RepositoryToolService(session, RetrieverStub([]))

    assert service.list_directory(repository.id).directories == ["src"]
    assert pending in session.new
