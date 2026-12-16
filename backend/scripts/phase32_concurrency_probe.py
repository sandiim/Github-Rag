"""Repeatable two-request live overlap probe for indexed repositories.

Run with PostgreSQL, Ollama, the API, and allowlisted MCP running:
    python -m scripts.phase32_concurrency_probe FIRST_REPOSITORY_UUID SECOND_REPOSITORY_UUID
"""

from __future__ import annotations

import argparse
import asyncio
import time
import uuid

import httpx
from sqlalchemy import select, text

from app.core.settings import Settings
from app.persistence.models import Citation, Conversation, Message, Repository, SourceFile
from app.persistence.session import create_session_factory


def snapshot(sessions, repository_id: uuid.UUID) -> tuple[list[int], int, bool]:
    with sessions() as session:
        repository = session.get(Repository, repository_id)
        conversation = session.scalar(select(Conversation).where(Conversation.repository_id == repository_id))
        if conversation is None:
            return [], 0, True
        messages = session.scalars(select(Message).where(Message.conversation_id == conversation.id)
                                   .order_by(Message.sequence)).all()
        citations = session.execute(select(Citation, Message).join(Message).where(
            Message.conversation_id == conversation.id,
        )).all()
        source_paths = set(session.scalars(select(SourceFile.path).where(
            SourceFile.repository_id == repository_id,
            SourceFile.index_version == repository.active_index_version,
            SourceFile.commit_sha == repository.active_commit_sha,
        )).all())
        citation_valid = all(
            citation.path in source_paths and
            citation.url.startswith(f"https://github.com/{repository.full_name}/blob/"
                                    f"{repository.active_commit_sha}/") and
            1 <= citation.start_line <= citation.end_line
            for citation, _ in citations
        )
        return [message.sequence for message in messages], len(citations), citation_valid


def idle_transactions(sessions) -> int:
    with sessions() as session:
        return session.scalar(text(
            "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
            "AND state = 'idle in transaction' AND pid <> pg_backend_pid()"
        ))


async def main(first: uuid.UUID, second: uuid.UUID, selected: str | None = None) -> None:
    sessions = create_session_factory(Settings().database_url)
    pairs = (
        ("chat_chat_same", (first, "chat", "Where is Signer defined?"),
         (first, "chat", "What does Signer.sign return?")),
        ("agent_chat_same", (first, "agent", "Find the Signer.sign method and explain it."),
         (first, "chat", "What is a timestamped signature?")),
        ("agent_agent_same", (first, "agent", "Find URLSafeSerializer and explain its purpose."),
         (first, "agent", "Find TimestampSigner and explain its purpose.")),
        ("different_conversations", (first, "agent", "Find the Signer class."),
         (second, "chat", "What does escape do in MarkupSafe?")),
    )
    failures = 0
    async with httpx.AsyncClient(timeout=httpx.Timeout(360.0, connect=10.0)) as client:
        for label, *requests in pairs:
            if selected is not None and label != selected:
                continue
            before = {repo_id: snapshot(sessions, repo_id) for repo_id in {item[0] for item in requests}}

            async def send(repo_id: uuid.UUID, route: str, question: str):
                started = time.perf_counter()
                try:
                    response = await client.post(
                        f"http://127.0.0.1:8000/repositories/{repo_id}/{route}",
                        json={"question": question},
                    )
                    return response.status_code, round(time.perf_counter() - started, 3), (
                        response.json().get("mode") if response.status_code == 200 and route == "agent"
                        else None
                    )
                except httpx.RequestError as error:
                    return type(error).__name__, round(time.perf_counter() - started, 3), None

            started = time.perf_counter()
            outcomes = await asyncio.gather(*(send(*item) for item in requests))
            wall = time.perf_counter() - started
            after = {repo_id: snapshot(sessions, repo_id) for repo_id in before}
            checks = {}
            for repo_id in before:
                expected_new_messages = 2 * sum(item[0] == repo_id for item in requests)
                before_sequences = before[repo_id][0]
                after_sequences, citation_count, citations_valid = after[repo_id]
                checks[str(repo_id)] = {
                    "message_delta": len(after_sequences) - len(before_sequences),
                    "expected_delta": expected_new_messages,
                    "sequences_contiguous": after_sequences == list(range(1, len(after_sequences) + 1)),
                    "citation_count": citation_count,
                    "citations_valid": citations_valid,
                }
                if (len(after_sequences) - len(before_sequences) != expected_new_messages or
                        not checks[str(repo_id)]["sequences_contiguous"] or not citations_valid):
                    failures += 1
            idle = idle_transactions(sessions)
            if idle or any(outcome[0] != 200 for outcome in outcomes):
                failures += 1
            print(f"case={label} wall_s={wall:.3f} outcomes={outcomes} "
                  f"checks={checks} idle_in_transaction={idle}", flush=True)
    if failures:
        raise SystemExit(f"{failures} concurrency probe checks failed")


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("first", type=uuid.UUID)
    cli.add_argument("second", type=uuid.UUID)
    cli.add_argument("--case", choices=(
        "chat_chat_same", "agent_chat_same", "agent_agent_same", "different_conversations",
    ))
    args = cli.parse_args()
    asyncio.run(main(args.first, args.second, args.case))
