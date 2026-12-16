"""Durable grounded repository chat orchestration."""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Protocol

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.persistence.models import Citation, Conversation, Message, Repository
from app.rag.citations import build_github_url, resolve_citation_markers
from app.rag.grounding import TOKEN, has_direct_evidence, requested_symbols
from app.rag.model_usage import usage
from app.rag.retrieval import RetrievedChunk
from app.services.dependency_answer import dependency_answer, is_dependency_question
from app.services.execution import Execution


class ChunkRetriever(Protocol):
    def retrieve(self, repository_id: uuid.UUID, question: str) -> list[RetrievedChunk]: ...


class AnswerGenerator(Protocol):
    def answer(self, question: str, context: list[RetrievedChunk]) -> str: ...


@dataclass(frozen=True)
class CitationResult:
    path: str
    start_line: int
    end_line: int
    url: str


@dataclass(frozen=True)
class ChatAnswer:
    text: str
    citations: list[CitationResult]
    execution: dict | None = None


def build_chat_answer(full_name: str, raw_answer: str, context: list[RetrievedChunk]) -> ChatAnswer:
    """Resolve model source markers into checked file-line citations."""

    text, used_indices = resolve_citation_markers(raw_answer, context)
    citations = [
        CitationResult(
            path=context[index].path,
            start_line=context[index].start_line,
            end_line=context[index].end_line,
            url=build_github_url(
                full_name,
                context[index].commit_sha,
                context[index].path,
                context[index].start_line,
                context[index].end_line,
            ),
        )
        for index in used_indices
    ]
    return ChatAnswer(text=text, citations=citations)


class ChatService:
    """Persist questions and grounded responses for a repository conversation."""

    def __init__(
        self, session: Session, retriever: ChunkRetriever, generator: AnswerGenerator,
        *, model: str | None = None,
    ) -> None:
        self._session = session
        self._retriever = retriever
        self._generator = generator
        self._model = model

    def ask(
        self, repository_id: uuid.UUID, question: str, *,
        execution: Callable[[ChatAnswer], dict] | None = None,
        retrieved: Callable[[str | None, uuid.UUID, list[RetrievedChunk], float], None] | None = None,
        before_commit: Callable[[], None] | None = None,
        prior_snapshot: tuple[str, uuid.UUID] | None = None,
        prior_evidence: tuple[RetrievedChunk, ...] = (),
        retrieval_question: str | None = None,
    ) -> ChatAnswer:
        """Answer a question from the active index and persist its supporting citations."""

        repository = self._session.get(Repository, repository_id)
        if repository is None:
            raise LookupError("Repository was not found")
        if repository.active_index_version is None:
            raise ValueError("Repository has no active index")

        commit_sha = repository.active_commit_sha
        index_version = repository.active_index_version
        trace = Execution("traditional", repository_id, self._model) if self._model else None
        if trace:
            trace.add("rag_request_start")
        retrieval_started = time.perf_counter()
        effective_question = retrieval_question or question
        dependency_question = is_dependency_question(question)
        if dependency_question:
            raw_answer, context = dependency_answer(
                self._session, repository_id, question, self._retriever,
            )
            self._session.rollback()
        else:
            context = self._retriever.retrieve(repository_id, effective_question)
            if prior_evidence and prior_snapshot == (commit_sha, index_version):
                known = {(item.path, item.start_line, item.end_line) for item in context}
                symbols = set(requested_symbols(effective_question))
                retained = [
                    item for item in prior_evidence
                    if item.commit_sha == commit_sha
                    and (item.path, item.start_line, item.end_line) not in known
                    and (has_direct_evidence(effective_question, [item])
                         or symbols.intersection(TOKEN.findall(item.text)))
                ][:2]
                # Keep the strongest fresh hits first while reserving room for verified agent spans.
                if retained:
                    split = max(1, 6 - len(retained))
                    context = [*context[:split], *retained]
            self._session.rollback()  # Release the read transaction while the local model generates.
        if retrieved:
            retrieved(commit_sha, index_version, context, (time.perf_counter() - retrieval_started) * 1000)
        if not dependency_question:
            counts: dict[str, int] = {}
            token = usage.set(counts) if trace else None
            started = time.perf_counter()
            try:
                raw_answer = self._generator.answer(effective_question, context)
            finally:
                if token is not None:
                    usage.reset(token)
            if trace:
                skipped = counts.pop("_skipped", 0)
                trace.add(
                    "rag_completion_skipped" if skipped else "rag_generation",
                    model=self._model, duration_ms=round((time.perf_counter() - started) * 1000, 1),
                    **counts,
                )
        if trace and execution is None:
            def execution(answer: ChatAnswer) -> dict:
                return trace.snapshot(
                    "traditional", commit_sha, len(answer.citations), index_version=index_version,
                )

        return self.persist_answer(
            repository_id, question, raw_answer, context,
            expected_commit_sha=commit_sha, expected_index_version=index_version, execution=execution,
            before_commit=before_commit,
        )

    def persist_answer(
        self, repository_id: uuid.UUID, question: str, raw_answer: str,
        context: list[RetrievedChunk],
        *, expected_commit_sha: str | None = None,
        expected_index_version: uuid.UUID | None = None,
        execution: Callable[[ChatAnswer], dict] | None = None,
        before_commit: Callable[[], None] | None = None,
    ) -> ChatAnswer:
        """Commit one validated user/assistant turn after generation has finished."""

        statement = select(Repository).where(Repository.id == repository_id)
        if expected_commit_sha is not None or expected_index_version is not None:
            statement = statement.with_for_update()
            self._session.expire_all()
        repository = self._session.scalar(statement)
        if repository is None:
            raise LookupError("Repository was not found")
        if repository.active_index_version is None:
            raise ValueError("Repository has no active index")
        if (expected_commit_sha is not None and repository.active_commit_sha != expected_commit_sha or
                expected_index_version is not None and
                repository.active_index_version != expected_index_version):
            raise ValueError("Repository active index changed")
        answer = build_chat_answer(repository.full_name, raw_answer, context)

        conversation = self._session.scalar(
            select(Conversation).where(Conversation.repository_id == repository_id)
        )
        if conversation is None:
            conversation = Conversation(repository_id=repository_id, title=repository.full_name.rsplit("/", 1)[-1])
            self._session.add(conversation)
            self._session.flush()

        next_sequence = (
            self._session.scalar(
                select(func.coalesce(func.max(Message.sequence), 0)).where(
                    Message.conversation_id == conversation.id
                )
            )
            + 1
        )
        self._session.add(
            Message(
                conversation_id=conversation.id,
                sequence=next_sequence,
                role="user",
                content=question,
            )
        )
        assistant_message = Message(
            conversation_id=conversation.id,
            sequence=next_sequence + 1,
            role="assistant",
            content=answer.text,
        )
        if execution:
            answer = replace(answer, execution=execution(answer))
            assistant_message.execution = answer.execution
        self._session.add(assistant_message)
        self._session.flush()

        self._session.add_all(
            Citation(
                message_id=assistant_message.id,
                path=citation.path,
                start_line=citation.start_line,
                end_line=citation.end_line,
                url=citation.url,
            )
            for citation in answer.citations
        )
        self._session.flush()
        if before_commit:
            before_commit()
        self._session.commit()
        return answer
