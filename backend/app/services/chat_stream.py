"""Durable NDJSON chat streaming with generator-owned database sessions."""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from dataclasses import asdict
from typing import Protocol

import httpx
from sqlalchemy.orm import Session, sessionmaker

from app.persistence.models import Repository
from app.rag.completion import AnswerCheckpoint, AnswerComplete, AnswerDelta
from app.rag.model_usage import usage
from app.rag.retrieval import RetrievedChunk
from app.services.chat import ChatService, ChunkRetriever, build_chat_answer
from app.services.dependency_answer import dependency_answer, is_dependency_question
from app.services.execution import Execution


class StreamingAnswerGenerator(Protocol):
    def stream_answer(
        self, question: str, context: list[RetrievedChunk]
    ) -> Iterator[AnswerDelta | AnswerCheckpoint | AnswerComplete]: ...


def _line(event: dict) -> str:
    return json.dumps(event, ensure_ascii=False) + "\n"


class StreamingChatService:
    """Own the database session until the final event or client disconnect."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        retriever_factory: Callable[[Session], ChunkRetriever],
        generator: StreamingAnswerGenerator,
        model: str | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._retriever_factory = retriever_factory
        self._generator = generator
        self._model = model

    def preflight(self, repository_id: uuid.UUID) -> None:
        """Raise before response headers if the repository cannot be chatted with."""

        with self._session_factory() as session:
            repository = session.get(Repository, repository_id)
            if repository is None:
                raise LookupError("Repository was not found")
            if repository.active_index_version is None:
                raise ValueError("Repository has no active index")

    def stream(self, repository_id: uuid.UUID, question: str) -> Iterator[str]:
        trace = Execution("traditional", repository_id, self._model)
        trace.add("rag_request_start")
        yield _line({"type": "status", "stage": "retrieving"})
        with self._session_factory() as session:
            try:
                repository = session.get(Repository, repository_id)
                if repository is None or repository.active_index_version is None:
                    raise ValueError("Repository is no longer ready")
                full_name = repository.full_name
                commit, version = repository.active_commit_sha, repository.active_index_version
                retriever = self._retriever_factory(session)
                dependency_question = is_dependency_question(question)
                started = time.perf_counter()
                if dependency_question:
                    raw_answer, context = dependency_answer(session, repository_id, question, retriever)
                else:
                    context = retriever.retrieve(repository_id, question)
                session.rollback()
                trace.add("rag_retrieval", duration_ms=round((time.perf_counter() - started) * 1000, 1),
                          evidence_count=len(context))
                yield _line({"type": "status", "stage": "generating"})

                def complete(text: str) -> str:
                    answer = ChatService(session, retriever, self._generator).persist_answer(
                        repository_id, question, text, context,
                        expected_commit_sha=commit, expected_index_version=version,
                        execution=lambda answer: trace.snapshot(
                            "traditional", commit, len(answer.citations), index_version=version,
                        ),
                    )
                    return _line({
                        "type": "complete", "text": answer.text,
                        "citations": [asdict(citation) for citation in answer.citations],
                        "execution": {**answer.execution, "total_duration_ms": trace.elapsed_ms()},
                    })

                if dependency_question:
                    yield complete(raw_answer)
                    return

                generation_started = time.perf_counter()
                first_delta = True
                with ExitStack() as cleanup:
                    events = self._generator.stream_answer(question, context)
                    if close := getattr(events, "close", None):
                        cleanup.callback(close)
                    counts: dict[str, int] = {}
                    while True:
                        token = usage.set(counts)
                        try:
                            event = next(events, None)
                        finally:
                            usage.reset(token)
                        if event is None:
                            break
                        if isinstance(event, AnswerDelta):
                            if first_delta:
                                trace.add("rag_first_answer_delta")
                                first_delta = False
                            yield _line({"type": "delta", "text": event.text})
                        elif isinstance(event, AnswerCheckpoint):
                            answer = build_chat_answer(full_name, event.text, context)
                            yield _line({
                                "type": "checkpoint", "text": answer.text,
                                "citations": [asdict(citation) for citation in answer.citations],
                            })
                        elif isinstance(event, AnswerComplete):
                            skipped = counts.pop("_skipped", 0)
                            trace.add("rag_completion_skipped" if skipped else "rag_generation",
                                      model=self._model, duration_ms=round(
                                (time.perf_counter() - generation_started) * 1000, 1,
                            ), **counts)
                            yield complete(event.text)
                            return
                raise RuntimeError("The model stream did not finish")
            except httpx.TimeoutException:
                session.rollback()
                yield _line({"type": "error", "message": "The Ollama request timed out. Please try again."})
            except httpx.HTTPError:
                session.rollback()
                yield _line({"type": "error", "message": "The Ollama request failed. Check model availability."})
            except Exception:  # noqa: BLE001 - report and roll back any stream failure
                session.rollback()
                yield _line({
                    "type": "error", "message": "Answer generation failed. Please try again."
                })
