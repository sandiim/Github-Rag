"""Bounded LangGraph orchestration over the existing repository MCP boundary."""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from itertools import pairwise
from typing import Any, TypedDict

import httpx
from langgraph.graph import END, START, StateGraph
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.mcp.client import (
    MCPArgumentsError,
    MCPConnectionError,
    MCPRequestTimeout,
    MCPToolFailure,
    RepositoryMCPClient,
)
from app.persistence.models import Conversation, Message, Repository
from app.rag.completion import INSUFFICIENT
from app.rag.grounding import is_comparison
from app.rag.model_usage import usage
from app.rag.retrieval import RetrievedChunk
from app.rag.tool_planning import (
    PlannedToolCall,
    PlanningError,
    ToolPlanner,
    normalize_planned_call,
)
from app.services.agent_planning import (
    FOLLOW_UP,
    ToolObservation,
    call_key,
    citations_cover,
    cited_spans,
    direct_implementations,
    missing_symbols,
    planner_context,
    recoverable_actions,
    sufficient_source,
    tool_details,
)
from app.services.chat import ChatAnswer, ChatService
from app.services.dependency_answer import dependency_answer, is_dependency_question
from app.services.execution import Execution, ExecutionEvent
from app.services.repository_tools import DirectoryResult
from app.services.structural_evidence import format_structure, structure_request, verify_directory

MAX_CALLS = 4
MAX_ERRORS = 2
MAX_EVIDENCE = 6
MAX_EVIDENCE_BYTES = 24 * 1024
CORRECTABLE_PLANNER_REASONS = frozenset({
    "planner_invalid_json", "planner_malformed_arguments", "planner_invalid_arguments",
    "planner_malformed_call", "planner_invalid_response",
})
logger = logging.getLogger("uvicorn.error")


class AgentUnavailable(Exception):
    """The agent could not finish before persistence began."""

    def __init__(self, message: str, reason: str) -> None:
        super().__init__(message)
        self.reason = reason


class AgentRepositoryDenied(Exception):
    """The selected repository is outside the MCP allowlist."""


class AgentPersistenceError(RuntimeError):
    """Persistence began, so a second answer attempt would risk duplicate turns."""


class AgentState(TypedDict):
    repository_id: uuid.UUID
    question: str
    commit_sha: str
    index_version: uuid.UUID
    full_name: str
    observations: list[ToolObservation]
    directories: dict[str, DirectoryResult]
    planner_retries: int
    recovery_used: bool
    pending: PlannedToolCall | None
    result: dict[str, Any] | None
    calls: int
    errors: int
    evidence: list[RetrievedChunk]
    raw_answer: str | None
    answer: ChatAnswer | None
    execution: Callable[[ChatAnswer], dict]
    before_commit: Callable[[], None]


@dataclass(frozen=True)
class AgentResult:
    answer: ChatAnswer
    mode: str


def _fallback_reason(error: Exception, stage: str) -> str:
    if isinstance(error, AgentUnavailable):
        return error.reason
    if isinstance(error, PlanningError):
        return error.reason
    if isinstance(error, MCPRequestTimeout):
        return "mcp_timeout"
    if isinstance(error, MCPConnectionError):
        return "mcp_connection_error"
    if isinstance(error, httpx.TimeoutException):
        return "llm_timeout"
    if isinstance(error, httpx.HTTPStatusError):
        return "llm_http_error"
    if isinstance(error, TimeoutError):
        return "graph_timeout"
    return f"{stage}_error"


def _log_event(event: str, **fields: str | float | None) -> None:
    """Emit only host-generated identifiers, counts, timings, and fixed reason codes."""
    logger.info("%s", json.dumps({"event": event, **fields}, sort_keys=True))


def _extract_evidence(
    name: str, result: dict[str, Any], commit_sha: str,
    previous: list[RetrievedChunk],
) -> list[RetrievedChunk]:
    if name not in ("search_code", "read_file"):
        return previous
    spans = result.get("results") if name == "search_code" else [result]
    if not isinstance(spans, list):
        raise AgentUnavailable("MCP returned malformed source evidence", "invalid_evidence")
    added: list[RetrievedChunk] = []
    keys = {(item.commit_sha, item.path, item.start_line, item.end_line): item for item in previous}
    for span in spans:
        if not isinstance(span, dict):
            raise AgentUnavailable("MCP returned malformed source evidence", "invalid_evidence")
        path, content, commit = (span.get(key) for key in ("path", "content", "commit_sha"))
        start, end = span.get("start_line"), span.get("end_line")
        if isinstance(commit, str) and commit != commit_sha:
            raise AgentUnavailable("MCP returned mixed-commit source evidence", "mixed_commit_evidence")
        if (not isinstance(path, str) or not path or path.startswith("/") or "\\" in path or
                any(part in ("", ".", "..") for part in path.split("/")) or
                not isinstance(content, str) or not content or
                not isinstance(commit, str) or
                type(start) is not int or type(end) is not int or
                start < 1 or end < start or end - start != content.count("\n")):
            raise AgentUnavailable("MCP returned invalid or mixed-commit source evidence", "invalid_evidence")
        key = (commit, path, start, end)
        if key in keys:
            if keys[key].text != content:
                raise AgentUnavailable("MCP returned conflicting source evidence", "conflicting_evidence")
            continue
        if len(added) >= (2 if previous else MAX_EVIDENCE):
            break
        chunk = RetrievedChunk(path, content, start, end, commit, 0.0)
        added.append(chunk)
        keys[key] = chunk
    # Preserve the order of prior hits and reserve room for later, distinct MCP reads.
    evidence = [*previous[:MAX_EVIDENCE - len(added)], *added]
    if sum(len(item.text.encode("utf-8")) for item in evidence) > MAX_EVIDENCE_BYTES:
        raise AgentUnavailable("Agent evidence exceeds the size limit", "evidence_size_limit")
    return evidence


class AgentService:
    """Run one request with a fresh MCP connection and database sessions."""

    def __init__(
        self, session_factory: Callable[[], Session],
        retriever_factory: Callable[[Session], Any], planner: ToolPlanner,
        completion: Any, mcp_factory: Callable[[uuid.UUID], RepositoryMCPClient],
        model: str | None = None,
        *, fallback_completion: Any = None, fallback_model: str | None = None,
    ) -> None:
        self._sessions = session_factory
        self._retriever = retriever_factory
        self._planner = planner
        self._completion = completion
        self._mcp = mcp_factory
        self._model = model
        self._fallback_completion = fallback_completion
        self._fallback_model = fallback_model or model

    async def availability(self, repository_id: uuid.UUID) -> dict:
        await asyncio.to_thread(self._snapshot, repository_id)
        try:
            async with asyncio.timeout(3), self._mcp(repository_id) as mcp:
                allowed = await mcp.repository_allowed(repository_id)
        except (TimeoutError, MCPRequestTimeout):
            return {"available": False, "reason": "mcp_timeout"}
        except MCPConnectionError:
            return {"available": False, "reason": "mcp_unavailable"}
        return {"available": allowed, "reason": None if allowed else "repository_not_allowlisted"}


    def _snapshot(self, repository_id: uuid.UUID) -> tuple[str, str, uuid.UUID]:
        with self._sessions() as session:
            repository = session.scalar(select(Repository).where(Repository.id == repository_id))
            if repository is None:
                raise LookupError("Repository was not found")
            if repository.active_commit_sha is None or repository.active_index_version is None:
                raise ValueError("Repository has no active index")
            return repository.full_name, repository.active_commit_sha, repository.active_index_version

    def _recent_topic(self, repository_id: uuid.UUID, commit: str, version: uuid.UUID) -> str | None:
        with self._sessions() as session:
            messages = session.scalars(
                select(Message).join(Conversation).where(Conversation.repository_id == repository_id)
                .order_by(Message.sequence.desc()).limit(8)
            ).all()
            for answer, question in pairwise(messages):
                report = answer.execution or {}
                if (answer.role == "assistant" and question.role == "user"
                        and answer.sequence == question.sequence + 1
                        and report.get("commit_sha") == commit
                        and report.get("index_version") == str(version)):
                    return question.content.strip()[:300] or None
        return None

    def _verify_comparison(
        self, question: str, raw: str, context: list[RetrievedChunk], emit: Callable[..., None],
        *, fallback: bool = False,
    ) -> bool:
        if not is_comparison(question):
            return True
        started = time.perf_counter()
        counts: dict[str, int] = {}
        token = usage.set(counts)
        try:
            client = (self._fallback_completion or self._completion) if fallback else self._completion
            supported = client.verify_comparison(question, raw, cited_spans(raw, context))
        except httpx.HTTPError as error:
            emit("agent_llm_invocation", kind="comparison_verification", status="error",
                 model=self._fallback_model if fallback else self._model,
                 error_type=type(error).__name__, duration_ms=round((time.perf_counter() - started) * 1000, 1))
            emit("agent_comparison_check", status="unavailable")
            return False
        finally:
            usage.reset(token)
        emit("agent_llm_invocation", kind="comparison_verification", status="ok",
             model=self._fallback_model if fallback else self._model,
             duration_ms=round((time.perf_counter() - started) * 1000, 1), **counts)
        emit("agent_comparison_check", status="supported" if supported else "rejected")
        return supported

    def _fallback(
        self, repository_id: uuid.UUID, question: str,
        emit: Callable[..., None],
        trace: Execution, reason: str,
        prior_snapshot: tuple[str, uuid.UUID] | None, prior_evidence: tuple[RetrievedChunk, ...],
        effective_question: str,

    ) -> AgentResult:
        completion = self._fallback_completion or self._completion
        model = self._fallback_model
        self_verify = self._verify_comparison
        commit_sha = None
        index_version = None

        def retrieved(commit, version, context, duration_ms):
            nonlocal commit_sha, index_version
            trace.before_commit()
            commit_sha, index_version = commit, version
            emit("rag_retrieval", duration_ms=round(duration_ms, 1),
                 evidence_count=len(context), answer_commit_sha=commit)
            if is_dependency_question(question):
                emit("manifest_evidence_grounded", manifest_count=len(context))
                emit("agent_deterministic_answer", method="indexed_manifests")

        class TimedCompletion:
            def answer(self, prompt: str, context: list[RetrievedChunk]) -> str:
                trace.before_commit()
                emit("agent_answer_start", kind="fallback_answer", model=model)
                llm_started = time.perf_counter()
                counts: dict[str, int] = {}
                token = usage.set(counts)
                status = "error"
                try:
                    answer = completion.answer(prompt, context)
                    status = "ok"
                finally:
                    usage.reset(token)
                    event = "agent_completion_skipped" if counts.pop("_skipped", 0) else "agent_llm_invocation"
                    emit(event, kind="fallback_answer", status=status, model=model,
                         duration_ms=round((time.perf_counter() - llm_started) * 1000, 1), **counts)
                if (answer != INSUFFICIENT and citations_cover(prompt, answer, context)
                        and self_verify(prompt, answer, context, emit, fallback=True)):
                    return answer
                return INSUFFICIENT

        def execution(answer: ChatAnswer) -> dict:
            return trace.snapshot(
                "rag_fallback", commit_sha, len(answer.citations),
                fallback_reason=reason, tool_budget=MAX_CALLS, index_version=index_version,
            )

        with self._sessions() as session:
            chat = ChatService(session, self._retriever(session), TimedCompletion())
            if structure_request(question) is not None:
                # A text search cannot verify a failed or stale inventory.
                _, commit_sha, index_version = self._snapshot(repository_id)
                answer = chat.persist_answer(
                    repository_id, question, "I couldn’t verify the requested paths in the active index.", [],
                    expected_commit_sha=commit_sha, expected_index_version=index_version,
                    execution=execution, before_commit=trace.before_commit,
                )
            else:
                answer = chat.ask(
                    repository_id, question, retrieved=retrieved, execution=execution,
                    before_commit=trace.before_commit, prior_snapshot=prior_snapshot,
                    prior_evidence=prior_evidence, retrieval_question=effective_question,
                )
            return AgentResult(answer, "rag_fallback")

    def _persist(self, state: AgentState) -> ChatAnswer:
        with self._sessions() as session:
            try:
                return ChatService(session, self._retriever(session), self._completion).persist_answer(
                    state["repository_id"], state["question"], state["raw_answer"],
                    state["evidence"], expected_commit_sha=state["commit_sha"],
                    expected_index_version=state["index_version"],
                    execution=state["execution"], before_commit=state["before_commit"],
                )
            except BaseException:
                session.rollback()
                raise

    async def ask(
        self, repository_id: uuid.UUID, question: str, *,
        publish: Callable[[ExecutionEvent], None] | None = None,
    ) -> AgentResult:
        trace = Execution("agent", repository_id, self._model, publish, fallback_model=self._fallback_model)
        request_id = trace.request_id
        started = trace.started
        stage = "preflight"
        commit: str | None = None
        version: uuid.UUID | None = None
        mode = "error"
        reason: str | None = None
        calls = 0
        errors = 0
        evidence_count = 0
        citation_count = 0
        agent_ms = 0.0
        iterations = 0
        persist_started = False
        inventory = structure_request(question)
        manifests_requested = is_dependency_question(question) and inventory is None
        effective_question = question
        verified_spans: list[RetrievedChunk] = []

        def emit(event: str, **fields: str | float | None) -> None:
            if event in {"agent_plan_start", "agent_answer_start", "agent_llm_invocation"}:
                fields.setdefault("model", self._model)
            metadata = {"repository_id": str(repository_id), "commit_sha": commit,
                        "index_version": str(version) if version else None, **fields}
            _log_event(event, request_id=request_id, **metadata)
            trace.add(event, **metadata)

        category = "inventory" if inventory else "dependencies" if manifests_requested else "source"
        emit("agent_request_start", tool_budget=MAX_CALLS, model=self._model, category=category)
        try:
            full_name, commit, version = await asyncio.to_thread(self._snapshot, repository_id)
            emit("agent_snapshot_pinned")
            stage = "mcp_discovery"
            async with self._mcp(repository_id) as mcp:
                if not await mcp.repository_allowed(repository_id):
                    raise AgentRepositoryDenied("Repository is not in the MCP allowlist")
                schemas = await mcp.discover_tools()
                allowed_tools = set(schemas)
                previous = None
                if category == "source" and FOLLOW_UP.search(question):
                    previous = await asyncio.to_thread(self._recent_topic, repository_id, commit, version)
                    if previous:
                        effective_question = f"{question}\nEarlier user topic (context only): {previous}"
                        emit("agent_followup_context", turn_count=1)
                emit("agent_mcp_discovered", tool_count=len(schemas))

                def completion_decision(reason: str) -> dict:
                    emit("agent_decision", iteration=iterations, decision=reason)
                    return {"pending": None}

                async def plan(state: AgentState) -> dict[str, Any]:
                    nonlocal stage, iterations
                    stage = "planner"
                    iterations += 1
                    remaining_calls = MAX_CALLS - state["calls"]
                    if not remaining_calls:
                        return completion_decision("call_limit_reached")
                    if inventory is not None:
                        missing = [path for path in inventory.directories if path not in state["directories"]]
                        if not missing:
                            return completion_decision("structure_sufficient")
                        call = normalize_planned_call(
                            PlannedToolCall(str(iterations), "list_directory", {"path": missing[0]}), allowed_tools,
                        )
                        if any(call_key(item.call) == call_key(call) for item in state["observations"]):
                            raise AgentUnavailable("Requested directory could not be verified", "incomplete_structure_evidence")
                        emit("agent_decision", iteration=iterations, decision="tool", tool=call.name,
                             selected_by="host_inventory", remaining_tool_calls=remaining_calls)
                        return {"pending": call}
                    if manifests_requested:
                        return completion_decision("use_indexed_manifests")
                    if direct_implementations(effective_question, state["evidence"]):
                        return completion_decision("requested_source_covered")

                    observations = state["observations"]
                    tried = {call_key(item.call) for item in observations}
                    alternatives = recoverable_actions(
                        effective_question, observations, state["directories"], state["evidence"], allowed_tools,
                    )
                    retries = state["planner_retries"]
                    rejected = None
                    stop_reason = "complete_no_tool"

                    for attempt in (1, 2):
                        emit("agent_plan_start", iteration=iterations, attempt=attempt,
                             remaining_tool_calls=remaining_calls, remaining_planner_retries=retries,
                             alternatives=",".join(call.name for call in alternatives))
                        llm_started = time.perf_counter()
                        counts: dict[str, int] = {}
                        token = usage.set(counts)
                        try:
                            messages = planner_context(
                                observations, state["evidence"], effective_question, alternatives, previous,
                                remaining=remaining_calls, retries=retries if attempt == 1 else 0, rejected=rejected,
                            )
                            selected = await self._planner.plan(question, messages, schemas)
                            call = normalize_planned_call(selected, allowed_tools) if selected else None
                        except PlanningError as error:
                            emit("agent_llm_invocation", kind="plan", status="error", attempt=attempt,
                                 duration_ms=round((time.perf_counter() - llm_started) * 1000, 1),
                                 error_type=type(error).__name__, reason=error.reason, **counts)
                            if error.reason not in CORRECTABLE_PLANNER_REASONS:
                                raise
                            rejected = (error.reason, "")
                            stop_reason = error.reason
                        except Exception as error:
                            emit("agent_llm_invocation", kind="plan", status="error", attempt=attempt,
                                 duration_ms=round((time.perf_counter() - llm_started) * 1000, 1),
                                 error_type=type(error).__name__)
                            raise
                        else:
                            emit("agent_llm_invocation", kind="plan", status="ok", attempt=attempt,
                                 duration_ms=round((time.perf_counter() - llm_started) * 1000, 1), **counts)
                            if call is None:
                                stop_reason = "complete_no_tool"
                                break
                            if call_key(call) not in tried:
                                emit("agent_decision", iteration=iterations, decision="tool", tool=call.name,
                                     selected_by="model", remaining_tool_calls=remaining_calls)
                                return {"pending": call, "planner_retries": retries}
                            rejected = ("repeated_tool_call", call.name)
                            stop_reason = rejected[0]
                            emit("agent_duplicate_rejected", tool=call.name, reason=stop_reason,
                                 remaining_tool_calls=remaining_calls,
                                 alternatives=",".join(option.name for option in alternatives))
                            # Retain the requested action privately so correction sees the exact duplicate.
                            observations = [*state["observations"],
                                            ToolObservation(call, "rejected_duplicate", {})]
                            if sufficient_source(effective_question, state["evidence"]):
                                return completion_decision("source_sufficient_after_duplicate")
                        finally:
                            usage.reset(token)

                        if attempt == 1 and retries:
                            retries -= 1
                            emit("agent_planner_correction", reason=stop_reason)
                            continue
                        break

                    if alternatives and not state["recovery_used"]:
                        call = normalize_planned_call(alternatives[0], allowed_tools)
                        emit("agent_host_recovery", tool=call.name, reason=stop_reason,
                             selected_by="host_recovery", remaining_tool_calls=remaining_calls)
                        return {"pending": call, "recovery_used": True, "planner_retries": retries}
                    if stop_reason != "complete_no_tool" and not state["evidence"]:
                        raise AgentUnavailable("No useful action remained after planning", stop_reason)
                    return {**completion_decision(stop_reason), "planner_retries": retries}

                async def tools(state: AgentState) -> dict[str, Any]:
                    nonlocal stage, calls, errors
                    stage = "tool"
                    call = state["pending"]
                    tool_started = time.perf_counter()
                    calls = state["calls"] + 1
                    summary = {key: value for key, value in call.arguments.items()
                               if key in ("limit", "start_line", "end_line")}
                    emit("agent_tool_execution", iteration=calls, tool=call.name,
                         status="running", **summary)
                    try:
                        result = await mcp.call_tool(
                            call.name, {**call.arguments, "repository_id": str(repository_id)},
                        )
                        result_fields = {
                            "search_code": ("results",), "read_file": (),
                            "list_directory": ("files", "directories"),
                            "get_dependencies": ("manifests",),
                        }
                        result_count = 1 if call.name == "read_file" else sum(
                            len(result[key]) for key in result_fields[call.name]
                            if isinstance(result.get(key), list)
                        )
                        emit("agent_tool_execution", iteration=calls, tool=call.name,
                             status="ok", result_count=result_count,
                             duration_ms=round((time.perf_counter() - tool_started) * 1000, 1))
                        return {"result": result, "calls": calls}
                    except (MCPArgumentsError, MCPToolFailure, MCPConnectionError,
                            MCPRequestTimeout) as error:
                        errors = state["errors"] + 1
                        emit("agent_tool_execution", iteration=calls, tool=call.name,
                             status="error", duration_ms=round((time.perf_counter() - tool_started) * 1000, 1),
                             error_type=type(error).__name__)
                        return {
                            "result": None, "calls": calls, "errors": errors,
                            "observations": [*state["observations"],
                                             ToolObservation(call, "error", {"reason": type(error).__name__})],
                        }

                async def ground(state: AgentState) -> dict[str, Any]:
                    nonlocal stage, evidence_count, verified_spans
                    stage = "grounding"
                    if state["errors"] >= MAX_ERRORS:
                        raise AgentUnavailable("Too many tool failures", "tool_failure_limit")
                    if state["result"] is None:
                        return {}
                    if state["pending"].name == "list_directory":
                        requested = state["pending"].arguments["path"]
                        try:
                            result = verify_directory(
                                state["result"], requested=requested, repository_id=repository_id,
                                commit=commit, index_version=version,
                            )
                        except ValueError as error:
                            raise AgentUnavailable(
                                "Directory metadata did not match the pinned request", "invalid_structure_evidence",
                            ) from error
                        directories = {**state["directories"], requested: result}
                        emit("agent_structure_grounded", structure_count=len(directories),
                             result_count=len(result.files) + len(result.directories),
                             status="truncated" if result.truncated else "verified")
                        return {
                            "directories": directories,
                            "observations": [*state["observations"], ToolObservation(
                                state["pending"], "ok", tool_details("list_directory", state["result"], [], result),
                            )],
                        }
                    evidence = _extract_evidence(
                        state["pending"].name, state["result"], commit, state["evidence"],
                    )
                    verified_spans = evidence
                    evidence_count = len(evidence)
                    emit("agent_evidence_grounded", evidence_count=evidence_count)
                    observation = ToolObservation(
                        state["pending"], "ok",
                        tool_details(state["pending"].name, state["result"], [
                            chunk for chunk in evidence if chunk not in state["evidence"]
                        ]),
                    )
                    return {"evidence": evidence, "observations": [*state["observations"], observation]}

                async def answer(state: AgentState) -> dict[str, Any]:
                    nonlocal stage
                    stage = "answer"
                    if await asyncio.to_thread(self._snapshot, repository_id) != (full_name, commit, version):
                        raise AgentUnavailable("Repository active index changed", "snapshot_changed")
                    if inventory is not None:
                        if any(path not in state["directories"] for path in inventory.directories):
                            raise AgentUnavailable("Directory evidence is incomplete", "incomplete_structure_evidence")
                        formatting_started = time.perf_counter()
                        raw = format_structure(inventory, state["directories"], full_name, commit)
                        emit("agent_deterministic_answer", method="indexed_structure",
                             duration_ms=round((time.perf_counter() - formatting_started) * 1000, 1))
                        return {"raw_answer": raw, "evidence": []}
                    if manifests_requested:
                        def read_manifests():
                            with self._sessions() as session:
                                return dependency_answer(session, repository_id, question, self._retriever(session))

                        started_manifest = time.perf_counter()
                        raw, manifests = await asyncio.to_thread(read_manifests)
                        if any(item.commit_sha != commit for item in manifests):
                            raise AgentUnavailable("Manifest snapshot changed", "snapshot_changed")
                        emit("manifest_evidence_grounded", manifest_count=len(manifests))
                        emit("agent_deterministic_answer", method="indexed_manifests",
                             duration_ms=round((time.perf_counter() - started_manifest) * 1000, 1))
                        return {"raw_answer": raw, "evidence": manifests}
                    if not state["evidence"]:
                        raise AgentUnavailable("No verified source evidence", "no_verified_evidence")
                    if missing_symbols(effective_question, state["evidence"]):
                        raise AgentUnavailable("Source spans omit requested entities", "incomplete_source_coverage")
                    emit("agent_answer_start", kind="answer")
                    llm_started = time.perf_counter()
                    counts: dict[str, int] = {}
                    token = usage.set(counts)
                    try:
                        raw = await asyncio.to_thread(
                            self._completion.answer, effective_question, state["evidence"],
                        )
                    except Exception as error:
                        emit("agent_llm_invocation", kind="answer", status="error",
                             duration_ms=round((time.perf_counter() - llm_started) * 1000, 1),
                             error_type=type(error).__name__, **counts)
                        raise
                    finally:
                        usage.reset(token)
                    event = "agent_completion_skipped" if counts.pop("_skipped", 0) else "agent_llm_invocation"
                    emit(event, kind="answer", status="ok",
                         duration_ms=round((time.perf_counter() - llm_started) * 1000, 1), **counts)
                    if raw == INSUFFICIENT:
                        raise AgentUnavailable(
                            "Agent evidence did not support an answer", "insufficient_agent_evidence",
                        )
                    if not citations_cover(effective_question, raw, state["evidence"]):
                        raise AgentUnavailable(
                            "Answer citations omit requested entities", "incomplete_citation_coverage",
                        )
                    if not await asyncio.to_thread(
                        self._verify_comparison, effective_question, raw, state["evidence"], emit,
                    ):
                        raise AgentUnavailable(
                            "Comparison claims could not be verified against citations", "comparison_not_verified",
                        )
                    emit("agent_completion_ready", reason="source_answer_supported")
                    return {"raw_answer": raw}

                async def persist(state: AgentState) -> dict[str, Any]:
                    nonlocal persist_started, stage
                    stage = "persistence"
                    persist_started = True
                    return {"answer": await asyncio.to_thread(self._persist, state)}

                graph = StateGraph(AgentState)
                for name, node in (("plan", plan), ("tools", tools), ("ground", ground),
                                   ("answer", answer), ("persist", persist)):
                    graph.add_node(name, node)
                graph.add_edge(START, "plan")
                graph.add_conditional_edges("plan", lambda state: "tools" if state["pending"] else "answer")
                graph.add_edge("tools", "ground")
                graph.add_conditional_edges(
                    "ground", lambda state: "answer" if state["calls"] >= MAX_CALLS else "plan",
                )
                graph.add_edge("answer", "persist")
                graph.add_edge("persist", END)
                initial: AgentState = {
                    "repository_id": repository_id, "question": question, "full_name": full_name,
                    "commit_sha": commit, "index_version": version, "observations": [],
                    "directories": {}, "planner_retries": MAX_CALLS, "recovery_used": False,
                    "pending": None, "result": None, "calls": 0, "errors": 0,
                    "evidence": [], "raw_answer": None, "answer": None,
                    "execution": lambda answer: trace.snapshot(
                        "agent", commit, len(answer.citations), tool_budget=MAX_CALLS, index_version=version,
                    ),
                    "before_commit": trace.before_commit,
                }
                final = await asyncio.wait_for(
                    graph.compile().ainvoke(initial, config={"recursion_limit": 16}), 300,
                )
                agent_ms = round((time.perf_counter() - started) * 1000, 1)
                mode = "agent"
                citation_count = len(final["answer"].citations)
                return AgentResult(final["answer"], "agent")
        except asyncio.CancelledError:
            trace.cancelled.set()
            reason = "request_cancelled"
            raise
        except AgentRepositoryDenied:
            reason = "repository_not_allowlisted"
            raise
        except Exception as error:
            agent_ms = round((time.perf_counter() - started) * 1000, 1)
            reason = _fallback_reason(error, stage)
            if persist_started:
                trace.cancelled.set()
                reason = "persistence_error"
                raise AgentPersistenceError(
                    "Agent persistence did not complete; inspect conversation before retrying",
                ) from error
            if stage == "preflight":
                raise
            emit("agent_fallback_start", reason=reason, error_type=type(error).__name__,
                 model=self._fallback_model, agent_model=self._model,
                 agent_duration_ms=agent_ms, tool_calls=calls, tool_errors=errors,
                 evidence_count=evidence_count)
            try:
                result = await asyncio.to_thread(
                    self._fallback, repository_id, question, emit, trace, reason,
                    (commit, version) if commit and version else None, tuple(verified_spans), effective_question,
                )
            except asyncio.CancelledError:
                trace.cancelled.set()
                reason = "request_cancelled"
                raise
            except httpx.TimeoutException:
                reason = "fallback_llm_timeout"
                raise
            except httpx.HTTPError:
                reason = "fallback_llm_http_error"
                raise
            except Exception:
                reason = "fallback_execution_error"
                raise
            mode = result.mode
            citation_count = len(result.answer.citations)
            return result
        finally:
            emit("agent_request_complete", mode=mode, fallback_reason=reason,
                 agent_duration_ms=agent_ms, total_duration_ms=round((time.perf_counter() - started) * 1000, 1),
                 decision_iterations=iterations, tool_calls=calls,
                 tool_errors=errors, evidence_count=evidence_count,
                 citation_count=citation_count)
