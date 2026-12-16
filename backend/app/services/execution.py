"""Request-local execution details for the UI and durable assistant history."""

import time
import uuid
from collections.abc import Callable
from threading import Event

ExecutionEvent = dict[str, str | int | float | None]


class Execution:
    def __init__(
        self, mode: str, repository_id: uuid.UUID, model: str | None,
        publish: Callable[[ExecutionEvent], None] | None = None,
        *, fallback_model: str | None = None,
    ) -> None:
        self.started = time.perf_counter()
        self.request_id = str(uuid.uuid4())
        self.requested_mode = mode
        self.repository_id = str(repository_id)
        self.model = model
        self.fallback_model = fallback_model
        self.publish = publish
        self.cancelled = Event()
        self.events: list[ExecutionEvent] = []

    def elapsed_ms(self) -> float:
        return round((time.perf_counter() - self.started) * 1000, 1)

    def add(self, name: str, **fields: str | float | None) -> None:
        if self.cancelled.is_set():
            return
        event = {"event": name, "elapsed_ms": self.elapsed_ms(),
                 "request_id": self.request_id, **fields}
        self.events.append(event)
        if self.publish:
            self.publish(event)

    def snapshot(
        self, mode: str, commit_sha: str | None, citation_count: int, *,
        fallback_reason: str | None = None, tool_budget: int | None = None,
        index_version: uuid.UUID | None = None,
    ) -> dict:
        validation = "complete" if citation_count else "not_required"
        self.add("citation_validation", citation_count=citation_count, status=validation)
        return {
            "request_id": self.request_id, "requested_mode": self.requested_mode,
            "actual_mode": mode, "repository_id": self.repository_id, "commit_sha": commit_sha,
            "model": self.fallback_model if mode == "rag_fallback" else self.model,
            "planner_model": self.model if self.requested_mode == "agent" else None,
            "answer_model": self.model,
            "fallback_model": self.fallback_model,
            "index_version": str(index_version) if index_version else None,
            "fallback_reason": fallback_reason, "tool_budget": tool_budget,
            "citation_count": citation_count, "citation_validation": validation,
            "first_event_ms": self.events[0]["elapsed_ms"],
            "precommit_ms": self.elapsed_ms(), "events": list(self.events),
        }

    def before_commit(self) -> None:
        if self.cancelled.is_set():
            raise RuntimeError("Request stopped before commit")
