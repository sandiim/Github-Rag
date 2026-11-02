import uuid

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.persistence.models import Base, IngestionJob, Repository, SourceFile
from app.services.repositories import RepositoryService


def test_repository_without_messages_has_an_empty_conversation() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        repository = Repository(
            url="https://github.com/acme/widgets",
            full_name="acme/widgets",
            default_branch="main",
            status="ready",
        )
        session.add(repository)
        session.flush()

        conversation = RepositoryService(session).conversation(str(repository.id))

        assert conversation.title == "widgets"
        assert conversation.messages == []


def test_create_enqueues_once_without_contacting_github() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        service = RepositoryService(session)
        created = service.create("https://github.com/acme/widgets")
        again = service.create("https://github.com/acme/widgets")
        assert created.id == again.id
        assert created.status == "pending"
        assert created.latest_job.state == "queued"
        assert session.scalar(select(func.count()).select_from(IngestionJob)) == 1


def test_failed_repository_can_enqueue_retry() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        service = RepositoryService(session)
        created = service.create("https://github.com/acme/widgets")
        job = session.get(IngestionJob, uuid.UUID(created.latest_job.id))
        job.state = "failed"
        session.get(Repository, uuid.UUID(created.id)).status = "failed"
        session.commit()
        retried = service.rebuild(created.id)
        assert retried.id == created.id
        assert retried.latest_job.state == "queued"
        assert session.scalar(select(func.count()).select_from(IngestionJob)) == 2


def test_source_returns_the_cited_commit_after_a_rebuild() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        repository = Repository(url="https://github.com/acme/widgets", full_name="acme/widgets", status="ready")
        other = Repository(url="https://github.com/other/widgets", full_name="other/widgets", status="ready")
        session.add_all([repository, other])
        session.flush()
        session.add_all([
            SourceFile(repository_id=repository.id, index_version=uuid.uuid4(), commit_sha="old123",
                       path="src/my file.py", content="old content\nline two"),
            SourceFile(repository_id=repository.id, index_version=uuid.uuid4(), commit_sha="new456",
                       path="src/my file.py", content="new content"),
            SourceFile(repository_id=other.id, index_version=uuid.uuid4(), commit_sha="old123",
                       path="src/my file.py", content="private other content"),
        ])
        session.flush()

        source = RepositoryService(session).source(str(repository.id), "old123", "src/my file.py")

        assert source.content == "old content\nline two"
        assert source.path == "src/my file.py"
        for commit, path in [("missing", "src/my file.py"), ("old123", "other.py")]:
            try:
                RepositoryService(session).source(str(repository.id), commit, path)
                assert False, "Missing indexed source should raise LookupError"
            except LookupError:
                pass
