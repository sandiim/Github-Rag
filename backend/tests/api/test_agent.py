import asyncio
import json
import uuid

from fastapi.testclient import TestClient

from app.api.dependencies import get_agent_service, get_chat_stream_service
from app.api.repositories import AgentStreamResponse
from app.main import create_app
from app.services.agent import AgentPersistenceError, AgentRepositoryDenied, AgentResult
from app.services.agent_stream import stream_agent
from app.services.chat import ChatAnswer, CitationResult

REPOSITORY_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")


class FakeAgent:
    def __init__(self, mode="agent", error=None):
        self.mode = mode
        self.error = error

    async def ask(self, repository_id, question):
        assert repository_id == REPOSITORY_ID
        assert question == "Where?"
        if self.error:
            raise self.error
        return AgentResult(ChatAnswer("Here [src/app.py:1-1]", [
            CitationResult("src/app.py", 1, 1, "https://github.com/acme/code/blob/abc/src/app.py#L1-L1"),
        ]), self.mode)


def test_agent_endpoint_exposes_mode_and_citations():
    app = create_app()
    app.dependency_overrides[get_agent_service] = lambda: FakeAgent()
    response = TestClient(app).post(f"/repositories/{REPOSITORY_ID}/agent", json={"question": "Where?"})
    assert response.status_code == 200
    assert response.json()["mode"] == "agent"
    assert response.json()["citations"][0]["path"] == "src/app.py"


def test_agent_endpoint_fallback_mode_and_preflight_errors():
    app = create_app()
    app.dependency_overrides[get_agent_service] = lambda: FakeAgent("rag_fallback")
    client = TestClient(app)
    assert client.post(f"/repositories/{REPOSITORY_ID}/agent", json={"question": "Where?"}).json()[
        "mode"
    ] == "rag_fallback"
    app.dependency_overrides[get_agent_service] = lambda: FakeAgent(error=LookupError("missing"))
    assert client.post(f"/repositories/{REPOSITORY_ID}/agent", json={"question": "Where?"}).status_code == 404
    app.dependency_overrides[get_agent_service] = lambda: FakeAgent(error=ValueError("not ready"))
    assert client.post(f"/repositories/{REPOSITORY_ID}/agent", json={"question": "Where?"}).status_code == 409
    app.dependency_overrides[get_agent_service] = lambda: FakeAgent(error=AgentRepositoryDenied("forbidden"))
    assert client.post(f"/repositories/{REPOSITORY_ID}/agent", json={"question": "Where?"}).status_code == 403
    app.dependency_overrides[get_agent_service] = lambda: FakeAgent(
        error=AgentPersistenceError("inspect conversation"),
    )
    assert client.post(f"/repositories/{REPOSITORY_ID}/agent", json={"question": "Where?"}).status_code == 503

def test_http_agent_stream_has_ndjson_events_and_one_final_answer():
    class StreamingAgent:
        async def ask(self, repository_id, question, *, publish):
            assert repository_id == REPOSITORY_ID and question == "Where?"
            publish({"event": "agent_request_start", "request_id": "id", "elapsed_ms": 0.0})
            publish({"event": "agent_request_complete", "request_id": "id", "total_duration_ms": 1.0})
            return AgentResult(ChatAnswer("Answer", [], {"events": [], "actual_mode": "agent"}), "agent")

    class Ready:
        def preflight(self, repository_id):
            assert repository_id == REPOSITORY_ID

    app = create_app()
    app.dependency_overrides[get_agent_service] = StreamingAgent
    app.dependency_overrides[get_chat_stream_service] = Ready
    response = TestClient(app).post(f"/repositories/{REPOSITORY_ID}/agent/stream", json={"question": "Where?"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/x-ndjson")
    events = [json.loads(line) for line in response.iter_lines()]
    assert [event["type"] for event in events] == ["execution", "execution", "complete"]
    assert events[-1]["text"] == "Answer"
    assert events[-1]["execution"]["total_duration_ms"] == 1.0


def test_http_disconnect_cancels_the_agent_producer():
    async def run():
        disconnected, stopped = asyncio.Event(), asyncio.Event()

        class BlockingAgent:
            async def ask(self, repository_id, question, *, publish):
                publish({"event": "agent_request_start", "request_id": "id", "elapsed_ms": 0.0})
                try:
                    await asyncio.Event().wait()
                finally:
                    stopped.set()

        async def send(message):
            if message["type"] == "http.response.body" and message.get("body"):
                disconnected.set()

        async def receive():
            await disconnected.wait()
            return {"type": "http.disconnect"}

        response = AgentStreamResponse(stream_agent(BlockingAgent(), REPOSITORY_ID, "Where?"))
        await asyncio.wait_for(response({"type": "http", "asgi": {"spec_version": "2.3"}}, receive, send), 5)
        assert stopped.is_set()

    asyncio.run(run())
