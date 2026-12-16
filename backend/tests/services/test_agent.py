import asyncio
import json
import logging
import uuid
from threading import Event

import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.mcp.client import (
    MCPConnectionError,
    MCPRequestTimeout,
    MCPToolFailure,
    RepositoryMCPClient,
)
from app.mcp.server import create_mcp_server
from app.persistence.models import Base, Message, Repository, SourceFile
from app.rag.completion import INSUFFICIENT, CompletionClient
from app.rag.retrieval import RetrievedChunk
from app.rag.tool_planning import PlannedToolCall, PlanningError
from app.services.agent import (
    AgentPersistenceError,
    AgentService,
    AgentUnavailable,
    _extract_evidence,
    _fallback_reason,
)
from app.services.agent_stream import stream_agent


class FakeMCP:
    def __init__(self, results):
        self.results = iter(results)
        self.calls = []
        self.closed = False
        self.opened = False

    async def __aenter__(self):
        self.opened = True
        return self

    async def __aexit__(self, *_):
        self.closed = True

    async def repository_allowed(self, _):
        return True

    async def discover_tools(self):
        return {name: {"type": "object"} for name in (
            "search_code", "read_file", "list_directory", "get_dependencies",
        )}

    async def call_tool(self, name, arguments):
        self.calls.append((name, arguments))
        result = next(self.results)
        if isinstance(result, Exception):
            raise result
        return result


class FakePlanner:
    def __init__(self, calls):
        self.calls = iter(calls)

    async def plan(self, *_):
        result = next(self.calls)
        if isinstance(result, Exception):
            raise result
        return result


class FakeCompletion:
    def answer(self, _, context):
        return "Grounded [1]" if context else "No evidence"

    def verify_comparison(self, *_):
        return True


class FakeRetriever:
    def retrieve(self, repository_id, question):
        return [RetrievedChunk("fallback.py", "safe", 1, 1, "old", 0.0)]


def setup_service(plans, results, **options):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(engine)
    repository_id = uuid.uuid4()
    index_version = uuid.uuid4()
    with sessions() as session:
        session.add(Repository(
            id=repository_id, url="https://github.com/acme/code", full_name="acme/code",
            active_commit_sha="old", active_index_version=index_version,
        ))
        session.commit()
    for item in results:
        if isinstance(item, dict) and "files" in item and "directories" in item:
            metadata = {"repository_id": str(repository_id), "commit_sha": "old",
                        "index_version": str(index_version), "present": True, "truncated": False}
            for key, value in metadata.items():
                item.setdefault(key, value)
    mcp = FakeMCP(results)
    service = AgentService(sessions, lambda _: FakeRetriever(), FakePlanner(plans),
                           FakeCompletion(), lambda _: mcp, **options)
    return service, mcp, sessions, repository_id


def source(path="src/app.py", commit="old", content="code"):
    return {"path": path, "content": content, "start_line": 1, "end_line": 1,
            "commit_sha": commit}


@pytest.mark.parametrize(("plans", "results", "reason"), [
    ([None], [], "no_verified_evidence"),
    ([httpx.ReadTimeout("timed out")], [], "llm_timeout"),
    ([PlanningError("unsupported", "planner_unsupported_tool")], [], "planner_unsupported_tool"),
    ([PlannedToolCall("1", "search_code", {"query": "entry"})],
     [{"results": "invalid"}], "invalid_evidence"),
    ([
        PlannedToolCall("1", "search_code", {"query": "entry"}),
        PlannedToolCall("2", "search_code", {"query": "safe"}),
     ], [MCPToolFailure("search_code", "failed"), MCPToolFailure("search_code", "failed")],
     "tool_failure_limit"),
])
def test_cross_model_fallback_reports_actual_invocations(plans, results, reason):
    requests = []

    def llama(request):
        payload = json.loads(request.content)
        requests.append(payload["model"])
        assert "reasoning_effort" not in payload
        content = json.dumps({"sections": [{"text": "The safe entry.", "source_ids": [1]}]})
        return httpx.Response(200, json={
            "choices": [{"message": {"content": content}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        })

    fallback = CompletionClient("http://ollama.test/v1", "test", "llama", httpx.MockTransport(llama))
    service, _, _, repository_id = setup_service(
        plans, results, model="qwen", fallback_model="llama", fallback_completion=fallback,
    )
    result = asyncio.run(service.ask(repository_id, "Where is safe?"))
    report = result.answer.execution
    assert requests == ["llama"]
    assert (report["requested_mode"], report["actual_mode"]) == ("agent", "rag_fallback")
    assert (report["planner_model"], report["answer_model"], report["model"]) == ("qwen", "qwen", "llama")
    assert report["fallback_model"] == "llama"
    assert report["fallback_reason"] == reason
    events = [event for event in report["events"] if event["event"] == "agent_llm_invocation"]
    assert [(event["kind"], event["model"]) for event in events] == [
        *[("plan", "qwen")] * len(plans), ("fallback_answer", "llama"),
    ]
    assert events[-1]["prompt_tokens"] == 10


def test_sequential_tools_inject_route_repository_and_persist_one_turn():
    service, mcp, sessions, repository_id = setup_service([
        PlannedToolCall("1", "search_code", {"query": "entry"}),
        PlannedToolCall("2", "read_file", {"path": "src/app.py", "repository_id": "wrong"}),
        None,
    ], [{"results": [source()]}, source()])
    result = asyncio.run(service.ask(repository_id, "Where?"))
    assert result.mode == "agent"
    assert [name for name, _ in mcp.calls] == ["search_code", "read_file"]
    assert all(args["repository_id"] == str(repository_id) for _, args in mcp.calls)
    assert mcp.closed
    assert result.answer.citations[0].url.endswith("/blob/old/src/app.py#L1-L1")
    with sessions() as session:
        assert [item.role for item in session.scalars(select(Message).order_by(Message.sequence))] == [
            "user", "assistant",
        ]


def test_directory_and_dependency_observations_can_lead_to_citable_source_reads():
    service, mcp, _, repository_id = setup_service([
        PlannedToolCall("1", "list_directory", {"path": "src"}),
        PlannedToolCall("2", "get_dependencies", {}),
        PlannedToolCall("3", "search_code", {"query": "entry"}),
        PlannedToolCall("4", "read_file", {"path": "src/app.py"}),
    ], [
        {"path": "src", "files": ["src/app.py"], "directories": []},
        {"manifests": [{"path": "pyproject.toml", "dependencies": ["example"]}]},
        {"results": [source()]},
        source(),
    ])

    result = asyncio.run(service.ask(repository_id, "Where is the entry point?"))

    assert result.mode == "agent"
    assert [name for name, _ in mcp.calls] == [
        "list_directory", "get_dependencies", "search_code", "read_file",
    ]
    assert [citation.path for citation in result.answer.citations] == ["src/app.py"]


def test_no_evidence_falls_back_once_and_closes_mcp():
    service, mcp, sessions, repository_id = setup_service([None], [])
    result = asyncio.run(service.ask(repository_id, "Where?"))
    assert result.mode == "rag_fallback"
    assert mcp.closed
    with sessions() as session:
        assert len(session.scalars(select(Message)).all()) == 2


def test_snapshot_change_before_answer_falls_back_against_current_index():
    service, mcp, sessions, repository_id = setup_service(
        [PlannedToolCall("1", "read_file", {"path": "src/app.py"}), None], [source()],
    )
    original = mcp.call_tool

    async def change_index(name, arguments):
        result = await original(name, arguments)
        with sessions() as session:
            repository = session.get(Repository, repository_id)
            repository.active_index_version = uuid.uuid4()
            session.commit()
        return result

    mcp.call_tool = change_index
    assert asyncio.run(service.ask(repository_id, "Where?")).mode == "rag_fallback"


@pytest.mark.parametrize("bad", [
    source(commit="other"), source(content="line1\nline2"),
    source(path="../secret.py"), source(content=""),
])
def test_invalid_or_mixed_commit_evidence_is_rejected(bad):
    with pytest.raises(AgentUnavailable):
        _extract_evidence("read_file", bad, "old", [])


def test_mixed_commit_has_a_distinct_fallback_reason():
    with pytest.raises(AgentUnavailable) as failure:
        _extract_evidence("read_file", source(commit="other"), "old", [])
    assert failure.value.reason == "mixed_commit_evidence"


def test_conflicting_duplicate_and_non_source_observations():
    first = _extract_evidence("read_file", source(), "old", [])
    assert _extract_evidence("list_directory", source(), "old", first) == first
    assert len(_extract_evidence("read_file", source(), "old", first)) == 1
    with pytest.raises(AgentUnavailable):
        _extract_evidence("read_file", source(content="changed"), "old", first)


def test_tool_calls_stop_at_four_and_use_evidence_without_more_planning():
    plans = [PlannedToolCall(str(index), "search_code", {"query": f"entry {index}"})
             for index in range(5)]
    service, mcp, _, repository_id = setup_service(plans, [{"results": [source()]}] * 4)
    assert asyncio.run(service.ask(repository_id, "Where?")).mode == "agent"
    assert len(mcp.calls) == 4


def test_repeated_successful_navigation_call_falls_back_without_a_second_tool_call():
    service, mcp, _, repository_id = setup_service([
        PlannedToolCall("1", "list_directory", {}),
        PlannedToolCall("2", "list_directory", {"path": ""}),
    ], [{"path": "", "files": [], "directories": []}])
    assert asyncio.run(service.ask(repository_id, "Where?" )).mode == "rag_fallback"
    assert [name for name, _ in mcp.calls] == ["list_directory"]


def test_repeated_navigation_gets_one_chance_to_select_a_source_read():
    service, mcp, _, repository_id = setup_service([
        PlannedToolCall("1", "list_directory", {}),
        PlannedToolCall("2", "list_directory", {"path": ""}),
        PlannedToolCall("3", "read_file", {"path": "src/app.py"}),
        None,
    ], [{"path": "", "files": [], "directories": []}, source()])
    result = asyncio.run(service.ask(repository_id, "Where?"))
    assert result.mode == "agent"
    assert [name for name, _ in mcp.calls] == ["list_directory", "read_file"]


def test_repeated_source_call_finishes_with_existing_evidence():
    service, mcp, _, repository_id = setup_service([
        PlannedToolCall("1", "read_file", {"path": "src/app.py"}),
        PlannedToolCall("2", "read_file", {"path": "src/app.py", "start_line": 1}),
    ], [source()])
    result = asyncio.run(service.ask(repository_id, "Where is app?"))
    assert result.mode == "agent"
    assert len(mcp.calls) == 1
    assert len(result.answer.citations) == 1


def test_recoverable_planner_error_gets_one_correction_attempt(caplog):
    service, mcp, _, repository_id = setup_service([
        PlanningError("invalid", "planner_invalid_arguments"),
        PlannedToolCall("2", "read_file", {"path": "src/app.py"}),
        None,
    ], [source()])
    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        result = asyncio.run(service.ask(repository_id, "Where?"))
    assert result.mode == "agent"
    assert len(mcp.calls) == 1
    assert any(event["event"] == "agent_planner_correction" for event in _events(caplog))


def test_insufficient_agent_answer_retries_traditional_rag_before_persistence():
    service, _, sessions, repository_id = setup_service([
        PlannedToolCall("1", "read_file", {"path": "src/app.py"}), None,
    ], [source()])

    class Completion:
        def answer(self, question, context):
            return INSUFFICIENT if context[0].path == "src/app.py" else "Fallback answer [1]"

    service._completion = Completion()
    result = asyncio.run(service.ask(repository_id, "Where is app?"))
    assert result.mode == "rag_fallback"
    assert result.answer.text == "Fallback answer [fallback.py:1-1]"
    with sessions() as session:
        assert [item.role for item in session.scalars(select(Message).order_by(Message.sequence))] == [
            "user", "assistant",
        ]


def test_host_rejects_unsupported_call_without_correction_or_mcp():
    service, mcp, _, repository_id = setup_service([
        PlannedToolCall("1", "delete_file", {"path": "src/app.py"}),
    ], [])
    assert asyncio.run(service.ask(repository_id, "Where?" )).mode == "rag_fallback"
    assert mcp.calls == []


def test_host_rejects_invalid_path_then_accepts_corrected_read():
    service, mcp, _, repository_id = setup_service([
        PlannedToolCall("1", "read_file", {"path": "src/app.py", "start_line": -1}),
        PlannedToolCall("2", "read_file", {"path": "src/app.py"}),
        None,
    ], [source()])
    assert asyncio.run(service.ask(repository_id, "Where?" )).mode == "agent"
    assert len(mcp.calls) == 1
    assert mcp.calls[0][1]["repository_id"] == str(repository_id)


def test_index_change_during_persist_does_not_start_fallback():
    service, _, sessions, repository_id = setup_service(
        [PlannedToolCall("1", "read_file", {"path": "src/app.py"}), None], [source()],
    )
    original = service._persist

    def change_then_persist(state):
        with sessions() as session:
            repository = session.get(Repository, repository_id)
            repository.active_index_version = uuid.uuid4()
            session.commit()
        return original(state)

    service._persist = change_then_persist
    service._fallback = lambda *_: pytest.fail("fallback after persistence started")
    with pytest.raises(AgentPersistenceError, match="inspect conversation"):
        asyncio.run(service.ask(repository_id, "Where?"))
    with sessions() as session:
        assert session.scalars(select(Message)).all() == []


def test_repository_authorization_preflight_happens_before_mcp_connection():
    service, mcp, _, _ = setup_service([], [])
    with pytest.raises(LookupError):
        asyncio.run(service.ask(uuid.uuid4(), "Where?"))
    assert not mcp.opened
    assert mcp.calls == []


def test_two_tool_failures_fall_back_and_close_client():
    service, mcp, _, repository_id = setup_service([
        PlannedToolCall("1", "read_file", {"path": "src/app.py"}),
        PlannedToolCall("2", "read_file", {"path": "src/app.py"}),
    ], [])

    async def fail(*_):
        raise MCPToolFailure("read_file", "missing")

    mcp.call_tool = fail
    assert asyncio.run(service.ask(repository_id, "Where?")).mode == "rag_fallback"
    assert mcp.closed


def test_evidence_byte_limit_rejects_oversize_content():
    with pytest.raises(AgentUnavailable, match="size limit"):
        _extract_evidence("read_file", source(content="x" * (24 * 1024 + 1)), "old", [])


def _events(caplog):
    return [json.loads(record.message) for record in caplog.records
            if record.name == "uvicorn.error" and record.message.startswith("{")]


def test_instrumentation_records_safe_tool_decisions_and_final_counts(caplog):
    service, _, _, repository_id = setup_service(
        [PlannedToolCall("1", "read_file", {"path": "src/app.py"}), None],
        [source(content="Sensitive question")],
    )
    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        assert asyncio.run(service.ask(repository_id, "Sensitive question?" )).mode == "agent"
    events = _events(caplog)
    assert len({event["request_id"] for event in events}) == 1
    assert [(event["tool"], event["status"]) for event in events
            if event["event"] == "agent_tool_execution"] == [
        ("read_file", "running"), ("read_file", "ok"),
    ]
    final = events[-1]
    assert final["mode"] == "agent"
    assert final["fallback_reason"] is None
    assert final["decision_iterations"] == 2
    assert final["tool_calls"] == 1
    assert final["evidence_count"] == 1
    assert final["citation_count"] == 1
    assert final["total_duration_ms"] >= 0
    serialized = json.dumps(events)
    assert "Sensitive question?" not in serialized
    assert "src/app.py" not in serialized
    assert "code" not in serialized


def test_no_tool_decision_is_separate_from_fallback_reason(caplog):
    service, _, _, repository_id = setup_service([None], [])
    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        assert asyncio.run(service.ask(repository_id, "Where?" )).mode == "rag_fallback"
    events = _events(caplog)
    assert any(event["event"] == "agent_decision" and
               event["decision"] == "complete_no_tool" for event in events)
    assert any(event["event"] == "agent_llm_invocation" and
               event["kind"] == "fallback_answer" for event in events)
    assert events[-1]["fallback_reason"] == "no_verified_evidence"
    assert events[-1]["mode"] == "rag_fallback"


@pytest.mark.parametrize("error, stage, expected", [
    (PlanningError("invalid", "planner_unsupported_tool"), "planner", "planner_unsupported_tool"),
    (MCPConnectionError(), "mcp_discovery", "mcp_connection_error"),
    (MCPRequestTimeout(), "tool", "mcp_timeout"),
    (TimeoutError(), "planner", "graph_timeout"),
    (RuntimeError(), "answer", "answer_error"),
])
def test_fallback_reason_classification(error, stage, expected):
    assert _fallback_reason(error, stage) == expected


def test_agent_stream_commits_one_turn_and_records_ordered_safe_metrics():
    service, _, sessions, repository_id = setup_service(
        [PlannedToolCall("1", "read_file", {"path": "src/app.py", "start_line": 1}), None],
        [source(content="private prompt and private source body")],
    )

    async def run():
        return [json.loads(line) async for line in stream_agent(service, repository_id, "private prompt")]

    rows = asyncio.run(run())
    events = [row["event"] for row in rows if row["type"] == "execution"]
    assert events[0]["event"] == "agent_request_start"
    assert [event["status"] for event in events if event["event"] == "agent_tool_execution"] == ["running", "ok"]
    assert events[-1]["event"] == "agent_request_complete"
    assert "private source body" not in json.dumps(events)
    assert "private prompt" not in json.dumps(events)
    assert "src/app.py" not in json.dumps(events)
    assert events[-1]["total_duration_ms"] >= events[1]["elapsed_ms"]
    assert rows[-1]["type"] == "complete"
    assert rows[-1]["citations"][0]["url"].endswith("/blob/old/src/app.py#L1-L1")
    with sessions() as session:
        messages = session.scalars(select(Message).order_by(Message.sequence)).all()
        assert len(messages) == 2 and messages[0].execution is None
        assert messages[1].content == rows[-1]["text"]
        assert messages[1].execution["request_id"] == events[0]["request_id"]
        assert messages[1].execution["citation_validation"] == "complete"


def test_agent_stream_closing_stops_in_flight_tool_without_persisting():
    service, mcp, sessions, repository_id = setup_service(
        [PlannedToolCall("1", "read_file", {"path": "src/app.py"})], [],
    )

    async def block(*_):
        await asyncio.Event().wait()

    mcp.call_tool = block

    async def run():
        stream = stream_agent(service, repository_id, "Where?")
        async for line in stream:
            event = json.loads(line).get("event", {})
            if event.get("status") == "running":
                await stream.aclose()
                return
        pytest.fail("The running tool event was missing")

    asyncio.run(run())
    assert mcp.closed
    with sessions() as session:
        assert not session.scalars(select(Message)).all()


def test_agent_stream_rejects_repository_outside_allowlist_without_a_turn():
    service, mcp, sessions, repository_id = setup_service([], [])

    async def denied(_):
        return False

    mcp.repository_allowed = denied

    async def run():
        assert await service.availability(repository_id) == {
            "available": False, "reason": "repository_not_allowlisted",
        }
        return [json.loads(line) async for line in stream_agent(service, repository_id, "Where?")]

    events = asyncio.run(run())
    assert events[-1]["type"] == "error"
    assert "allowlist" in events[-1]["message"]
    assert not mcp.calls
    with sessions() as session:
        assert not session.scalars(select(Message)).all()


def test_overlapping_agent_streams_keep_request_events_separate():
    setups = [setup_service([None], []), setup_service([None], [])]

    async def run_one(service, repository_id):
        return [json.loads(line) async for line in stream_agent(service, repository_id, "Where?")]

    async def run():
        return await asyncio.gather(*(run_one(service, repository_id)
                                      for service, _, _, repository_id in setups))

    left, right = asyncio.run(run())
    ids = [{row["event"]["request_id"] for row in results if row["type"] == "execution"}
           for results in (left, right)]
    assert all(len(group) == 1 for group in ids) and not ids[0] & ids[1]
    for result in (left, right):
        assert result[-1]["execution"]["actual_mode"] == "rag_fallback"
        assert result[-1]["execution"]["fallback_reason"] == "no_verified_evidence"


def test_mcp_unavailable_is_reported_and_stream_fallback_is_visible():
    service, _, _, repository_id = setup_service([], [])

    class OfflineMCP:
        async def __aenter__(self):
            raise MCPConnectionError("offline context")

        async def __aexit__(self, *_):
            pass

    service._mcp = lambda _: OfflineMCP()

    async def run():
        assert await service.availability(repository_id) == {"available": False, "reason": "mcp_unavailable"}
        return [json.loads(line) async for line in stream_agent(service, repository_id, "Where?")]

    result = asyncio.run(run())
    assert result[-1]["execution"]["fallback_reason"] == "mcp_connection_error"
    assert "offline context" not in json.dumps(result)


def test_disconnecting_during_fallback_generation_prevents_commit():
    service, _, sessions, repository_id = setup_service([None], [])
    invoked, release = Event(), Event()

    class BlockingCompletion:
        def answer(self, *_):
            invoked.set()
            assert release.wait(5)
            return "Fallback [1]"

    service._completion = BlockingCompletion()

    async def run():
        stream = stream_agent(service, repository_id, "Where?")
        try:
            async for line in stream:
                event = json.loads(line).get("event", {})
                if event.get("kind") == "fallback_answer":
                    assert await asyncio.to_thread(invoked.wait, 5)
                    await stream.aclose()
                    return
            pytest.fail("Fallback generation never started")
        finally:
            release.set()

    asyncio.run(run())
    with sessions() as session:
        assert not session.scalars(select(Message)).all()


def test_structure_request_completes_after_one_verified_listing():
    repeated = PlannedToolCall("1", "list_directory", {"path": ""})
    listing = {"path": "", "files": ["README.md"], "directories": ["src"], "truncated": False}
    service, mcp, sessions, repository_id = setup_service([repeated, repeated, repeated], [listing])
    with sessions() as session:
        repository = session.get(Repository, repository_id)
        listing.update(repository_id=str(repository_id), commit_sha="old",
                       index_version=str(repository.active_index_version), present=True)
    result = asyncio.run(service.ask(repository_id, "Could you list the files"))
    assert result.mode == "agent"
    assert [tool for tool, _ in mcp.calls] == ["list_directory"]
    assert "README.md" in result.answer.text
    assert "/blob/old/README.md" in result.answer.text
    assert "/tree/old/src" in result.answer.text
    assert result.answer.citations == []
    assert result.answer.execution["citation_validation"] == "not_required"
    assert not any(event["event"] == "agent_llm_invocation" for event in result.answer.execution["events"])


def test_indexed_fixture_structure_implementation_and_dependencies_end_to_end():
    service, _, sessions, repository_id = setup_service([
        PlannedToolCall("1", "read_file", {"path": "src/markup.py"}), None,
    ], [])
    with sessions.begin() as session:
        index = session.get(Repository, repository_id).active_index_version
        for path, content in {
            "README.md": "project",
            "pyproject.toml": '[project]\ndependencies = ["example>=2"]',
            "src/markup.py": "def escape(value):\n    return value",
            "tests/test_markup.py": "def test_escape(): pass",
        }.items():
            session.add(SourceFile(
                repository_id=repository_id, index_version=index, commit_sha="old", path=path, content=content,
            ))
    server = create_mcp_server(frozenset({repository_id}), sessions, lambda _: FakeRetriever())
    service._mcp = lambda repository_id: RepositoryMCPClient(server, repository_id=repository_id)
    cases = [
        ("Could you list the files?", "README.md", 0),
        ("Show me the repository structure.", "/tree/old/src", 0),
        ("List the root directory contents.", "immediate entries only", 0),
        ("What files are inside src?", "src/markup.py", 0),
        ("Does src/markup.py exist?", "/blob/old/src/markup.py", 0),
        ("Does src/missing.py exist?", "No indexed file matches src/missing.py", 0),
        ("Explain the escape function in src/markup.py.", "Grounded [src/markup.py:1-2]", 1),
        ("What are the runtime dependencies?", "example>=2", 1),
        ("List the files in src and tests", "/blob/old/tests/test_markup.py", 0),
        ("Does missing/dir/file.py exist?", "No indexed file matches missing/dir/file.py", 0),
    ]
    for question, expected, citations in cases:
        result = asyncio.run(service.ask(repository_id, question))
        assert result.mode == "agent" and expected in result.answer.text
        assert len(result.answer.citations) == citations
        events = result.answer.execution["events"]
        if question.startswith("Explain"):
            assert any(event["event"] == "agent_llm_invocation" for event in events)
        else:
            assert not any(event["event"] == "agent_llm_invocation" for event in events)
    with sessions() as session:
        assert len(session.scalars(select(Message)).all()) == 2 * len(cases)


@pytest.mark.parametrize("override", [
    {"repository_id": str(uuid.uuid4())},
    {"index_version": str(uuid.uuid4())},
    {"commit_sha": "other"},
    {"files": ["unrelated/path.py"]},
])
def test_invalid_structure_observation_abstains_without_vector_retrieval(override):
    listing = {"path": "", "files": ["README.md"], "directories": [], **override}
    service, _, _, repository_id = setup_service([], [listing])

    class NoRetrieval:
        def retrieve(self, *_):
            pytest.fail("An inventory answer cannot be verified by vector retrieval")

    service._retriever = lambda _: NoRetrieval()
    result = asyncio.run(service.ask(repository_id, "List the root directory contents"))
    assert result.mode == "rag_fallback"
    assert result.answer.execution["fallback_reason"] == "invalid_structure_evidence"
    assert "verify" in result.answer.text and "README.md" not in result.answer.text


def test_truncated_structure_does_not_claim_an_unseen_file_is_absent():
    listing = {"path": "", "files": ["README.md"], "directories": [], "truncated": True}
    service, _, _, repository_id = setup_service([], [listing, listing])
    inventory = asyncio.run(service.ask(repository_id, "List files"))
    missing = asyncio.run(service.ask(repository_id, "Does missing.py exist?"))
    assert "listing was truncated" in inventory.answer.text
    assert "can’t verify" in missing.answer.text
    assert "No indexed file" not in missing.answer.text
    assert not missing.answer.citations

def test_fallback_local_abstention_is_not_an_llm_invocation():
    service, _, _, repository_id = setup_service([None], [])

    def unexpected_http(_):
        pytest.fail("Unrelated context must abstain before making an HTTP request")

    service._completion = CompletionClient(
        "http://ollama.test/v1", "test", "test", transport=httpx.MockTransport(unexpected_http),
    )
    result = asyncio.run(service.ask(repository_id, "Does the code support quantum networking"))
    assert result.answer.text == INSUFFICIENT
    events = result.answer.execution["events"]
    assert any(event["event"] == "agent_completion_skipped" for event in events)
    assert not any(event["event"] == "agent_llm_invocation" and event.get("kind") == "fallback_answer"
                   for event in events)


def test_fallback_keeps_relevant_verified_source_on_the_same_snapshot():
    service, _, _, repository_id = setup_service([
        PlannedToolCall("1", "read_file", {"path": "src/escape.py"}),
        PlanningError("invalid shape", "planner_multiple_calls"),
    ], [source(path="src/escape.py", content="escape")])

    class Completion:
        def answer(self, _, context):
            assert [chunk.path for chunk in context] == ["fallback.py", "src/escape.py"]
            return "The verified escape location. [2]"

    service._completion = Completion()
    result = asyncio.run(service.ask(repository_id, "Where is escape?"))
    assert result.mode == "rag_fallback"
    assert result.answer.citations[0].path == "src/escape.py"


def test_repeated_navigation_recovers_with_verified_relevant_file_and_stops_after_read():
    repeated = PlannedToolCall("1", "list_directory", {"path": "src"})
    listing = {"path": "src", "files": ["src/escape.py"], "directories": []}
    service, mcp, _, repository_id = setup_service(
        [repeated, repeated, repeated],
        [listing, source(path="src/escape.py", content="def escape(value): return value")],
    )
    packets = []
    original_plan = service._planner.plan

    async def record_plan(question, messages, schemas):
        packets.append(json.loads(messages[0]["content"].split("\n", 1)[1]))
        return await original_plan(question, messages, schemas)

    service._planner.plan = record_plan
    result = asyncio.run(service.ask(repository_id, "Explain the escape function in src/escape.py."))
    assert result.mode == "agent"
    assert packets[1]["attempted_actions"][0] == {
        "tool": "list_directory", "arguments": {"path": "src"}, "status": "ok",
        "observation": {
            "files": ["src/escape.py"], "directories": [], "total_entries_returned": 1, "partial_preview": False,
        },
    }
    assert packets[2]["rejected_action"] == {"reason": "repeated_tool_call", "tool": "list_directory"}
    assert packets[2]["suggested_next_actions"][0]["tool"] == "read_file"
    assert [name for name, _ in mcp.calls] == ["list_directory", "read_file"]
    events = result.answer.execution["events"]
    assert sum(e["event"] == "agent_duplicate_rejected" for e in events) == 2
    assert sum(e["event"] == "agent_host_recovery" and e["tool"] == "read_file" for e in events) == 1
    assert sum(e["event"] == "agent_plan_start" for e in events) == 3
    assert result.answer.citations[0].path == "src/escape.py"


def test_repeated_directory_can_recover_with_a_search_when_no_matching_path_is_known():
    repeated = PlannedToolCall("1", "list_directory", {"path": ""})
    listing = {"path": "", "files": ["README.md"], "directories": ["src"]}
    service, mcp, _, repository_id = setup_service([repeated] * 3, [
        listing, {"results": [source(path="src/app.py", content="def escape(value): return value")]},
    ])
    result = asyncio.run(service.ask(repository_id, "Explain the escape function."))
    assert result.mode == "agent"
    assert [call for call, _ in mcp.calls] == ["list_directory", "search_code"]
    assert mcp.calls[-1][1]["query"] == "escape"


def test_full_search_context_keeps_a_later_verified_file_read():
    earlier = _extract_evidence("search_code", {"results": [
        source(path=f"src/source_{i}.py") for i in range(6)
    ]}, "old", [])
    later = _extract_evidence("read_file", source(path="src/target.py"), "old", earlier)
    assert len(later) == len(earlier) == 6
    assert later[0] == earlier[0]
    assert later[-1].path == "src/target.py"


def test_comparison_requires_citations_covering_both_symbols():
    class SingleCitation:
        def answer(self, *_):
            return "A partial comparison. [1]"

    call = PlannedToolCall("1", "search_code", {"query": "foo bar"})
    service, _, _, repository_id = setup_service([call], [{"results": [
        source(path="src/a.py", content="def foo(value): return value"),
        source(path="src/b.py", content="def bar(value): return value"),
    ]}])
    service._completion = SingleCitation()
    result = asyncio.run(service.ask(repository_id, "Compare foo and bar."))
    assert result.mode == "rag_fallback"
    assert result.answer.execution["fallback_reason"] == "incomplete_citation_coverage"
    assert result.answer.text == INSUFFICIENT


def test_followup_uses_recent_user_topic_only_on_the_pinned_index():
    first = PlannedToolCall("1", "read_file", {"path": "src/app.py"})
    service, _, sessions, repository_id = setup_service(
        [first, first, None],
        [source(content="def escape(value): return value")] * 2,
    )
    assert asyncio.run(service.ask(repository_id, "Explain the escape function")).mode == "agent"
    version = service._snapshot(repository_id)[-1]
    assert service._recent_topic(repository_id, "old", version) == "Explain the escape function"
    assert service._recent_topic(repository_id, "old", uuid.uuid4()) is None
    second = asyncio.run(service.ask(repository_id, "How does it work?"))
    assert second.mode == "agent"
    assert any(event["event"] == "agent_followup_context" for event in second.answer.execution["events"])
    with sessions() as session:
        prompts = session.scalars(select(Message.content).where(Message.role == "user").order_by(Message.sequence)).all()
    assert prompts == ["Explain the escape function", "How does it work?"]


def test_empty_plan_with_explicit_comparison_targets_gets_one_search():
    service, mcp, _, repository_id = setup_service([None], [{"results": [
        source(path="src/app.py", content="def first(value): pass; def second(value): pass"),
    ]}])
    result = asyncio.run(service.ask(repository_id, "Compare first and second."))
    assert result.mode == "agent"
    assert [name for name, _ in mcp.calls] == ["search_code"]
    assert mcp.calls[0][1]["query"] == "first second"
    events = result.answer.execution["events"]
    assert any(e["event"] == "agent_host_recovery" and e["reason"] == "complete_no_tool" for e in events)


def test_unverified_comparison_does_not_commit_agent_or_fallback_claims():
    call = PlannedToolCall("1", "search_code", {"query": "foo bar"})
    service, _, sessions, repository_id = setup_service([call], [{"results": [
        source(path="src/a.py", content="def foo(value): return value"),
        source(path="src/b.py", content="def bar(value): return None"),
    ]}])

    class RejectedComparison:
        def answer(self, _, context):
            matches = "".join(f"[{i}]" for i, chunk in enumerate(context, 1) if chunk.path.startswith("src/"))
            return "Both foo and bar return the input." + matches

        def verify_comparison(self, _, answer, citations):
            assert "Both foo and bar" in answer
            assert {item.path for item in citations} == {"src/a.py", "src/b.py"}
            return False

    service._completion = RejectedComparison()
    result = asyncio.run(service.ask(repository_id, "Compare foo and bar."))
    assert result.mode == "rag_fallback"
    assert result.answer.text == INSUFFICIENT and not result.answer.citations
    assert result.answer.execution["fallback_reason"] == "comparison_not_verified"
    events = result.answer.execution["events"]
    assert sum(e["event"] == "agent_comparison_check" and e["status"] == "rejected" for e in events) == 2
    with sessions() as session:
        messages = session.scalars(select(Message).order_by(Message.sequence)).all()
        assert len(messages) == 2 and messages[1].content == INSUFFICIENT
