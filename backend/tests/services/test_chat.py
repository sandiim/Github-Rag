from __future__ import annotations

import uuid

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.persistence.models import Base, Citation, Message, Repository, SourceFile
from app.rag.retrieval import RetrievedChunk
from app.services.chat import ChatService


class StubRetriever:
    def retrieve(self, repository_id, question: str) -> list[RetrievedChunk]:
        return [
            RetrievedChunk(
                path="src/app.py",
                text="app = FastAPI()",
                start_line=10,
                end_line=10,
                commit_sha="abc123",
                score=0.9,
            )
        ]


class StubAnswerGenerator:
    def answer(self, question: str, context: list[RetrievedChunk]) -> str:
        return "The application is created in src/app.py."


class MarkedAnswerGenerator:
    def answer(self, question: str, context: list[RetrievedChunk]) -> str:
        return "The application is created here [1]. Unsupported marker [9]."


def test_ask_persists_a_grounded_answer_with_commit_pinned_citation() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        repository = Repository(
            url="https://github.com/acme/widgets",
            full_name="acme/widgets",
            default_branch="main",
            active_commit_sha="abc123",
            active_index_version=uuid.uuid4(),
        )
        session.add(repository)
        session.commit()

        answer = ChatService(session, StubRetriever(), StubAnswerGenerator()).ask(
            repository.id,
            "Where is the application created?",
        )

        messages = session.scalars(select(Message).order_by(Message.sequence)).all()
        citations = session.scalars(select(Citation)).all()
        assert answer.text == "The application is created in src/app.py."
        assert answer.citations == []
        assert [message.role for message in messages] == ["user", "assistant"]
        assert [message.sequence for message in messages] == [1, 2]
        assert citations == []


def test_ask_persists_resolved_inline_markers_for_conversation_reload() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        repository = Repository(
            url="https://github.com/acme/widgets", full_name="acme/widgets",
            active_commit_sha="abc123", active_index_version=uuid.uuid4(),
        )
        session.add(repository)
        session.commit()

        answer = ChatService(session, StubRetriever(), MarkedAnswerGenerator()).ask(
            repository.id, "Where is the application created?"
        )

        assert answer.text == "The application is created here [src/app.py:10-10]. Unsupported marker [9]."
        assert [citation.path for citation in answer.citations] == ["src/app.py"]
        assert session.scalar(select(Message).where(Message.role == "assistant")).content == answer.text


def test_ask_rejects_a_repository_without_an_active_index() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        repository = Repository(
            url="https://github.com/acme/widgets",
            full_name="acme/widgets",
            default_branch="main",
        )
        session.add(repository)
        session.flush()

        try:
            ChatService(session, StubRetriever(), StubAnswerGenerator()).ask(repository.id, "Question")
        except ValueError as error:
            assert str(error) == "Repository has no active index"
        else:
            raise AssertionError("Expected an active-index validation error")


def test_persist_rejects_changed_index_before_any_message_insert() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        version = uuid.uuid4()
        repository = Repository(
            url="https://github.com/acme/widgets", full_name="acme/widgets",
            active_commit_sha="abc123", active_index_version=version,
        )
        session.add(repository)
        session.commit()
        with pytest.raises(ValueError, match="active index changed"):
            ChatService(session, StubRetriever(), StubAnswerGenerator()).persist_answer(
                repository.id, "Question", "Answer [1]", StubRetriever().retrieve(repository.id, "Q"),
                expected_commit_sha="abc123", expected_index_version=uuid.uuid4(),
            )
        assert session.scalars(select(Message)).all() == []


def test_ask_releases_read_transaction_before_model_generation() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        repository = Repository(
            url="https://github.com/acme/widgets", full_name="acme/widgets",
            active_commit_sha="abc123", active_index_version=uuid.uuid4(),
        )
        session.add(repository)
        session.commit()

        class AssertNoTransaction:
            def answer(self, question, context):
                assert not session.in_transaction()
                return "Grounded [1]"

        answer = ChatService(session, StubRetriever(), AssertNoTransaction()).ask(
            repository.id, "Where is the application?",
        )
        assert answer.citations[0].path == "src/app.py"


def test_ask_rejects_rebuild_during_model_generation_without_saving_a_turn() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        repository = Repository(
            url="https://github.com/acme/widgets", full_name="acme/widgets",
            active_commit_sha="abc123", active_index_version=uuid.uuid4(),
        )
        session.add(repository)
        session.commit()
        repository_id = repository.id

        class RebuildDuringAnswer:
            def answer(self, question, context):
                with Session(engine) as other:
                    current = other.get(Repository, repository_id)
                    current.active_index_version = uuid.uuid4()
                    other.commit()
                return "Grounded [1]"

        with pytest.raises(ValueError, match="active index changed"):
            ChatService(session, StubRetriever(), RebuildDuringAnswer()).ask(
                repository_id, "Where is the application?",
            )
        assert session.scalars(select(Message)).all() == []


def test_dependency_answer_uses_indexed_manifest_categories_without_model_guessing() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        version = uuid.uuid4()
        repository = Repository(
            url="https://github.com/acme/widgets", full_name="acme/widgets",
            active_commit_sha="abc123", active_index_version=version,
        )
        session.add(repository)
        session.flush()
        session.add(SourceFile(
            repository_id=repository.id, index_version=version, commit_sha="abc123",
            path="pyproject.toml", content=(
                "[project]\nname = 'widgets'\n"
                "[dependency-groups]\ndev = ['pytest>=8']\n"
                "[build-system]\nrequires = ['flit_core>=3']"
            ),
        ))
        session.commit()

        class NoModelCall:
            def answer(self, question, context):
                raise AssertionError("Dependency claims must come from the manifest parser")

        answer = ChatService(session, StubRetriever(), NoModelCall()).ask(
            repository.id, "What runtime dependencies are declared in pyproject.toml?",
        )
        assert "no runtime dependency declaration is present" in answer.text
        assert "pytest" not in answer.text
        assert answer.citations[0].path == "pyproject.toml"
        assert answer.citations[0].url.endswith("/blob/abc123/pyproject.toml#L1-L6")

        development = ChatService(session, StubRetriever(), NoModelCall()).ask(
            repository.id, "What development and build dependencies are declared?",
        )
        assert "pytest>=8" in development.text
        assert "flit_core>=3" in development.text
        assert "runtime dependencies" not in development.text
