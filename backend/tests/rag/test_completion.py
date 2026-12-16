import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import httpx

from app.api.dependencies import _completion
from app.core.settings import Settings
from app.rag.completion import AnswerCheckpoint, AnswerComplete, AnswerDelta, CompletionClient
from app.rag.retrieval import RetrievedChunk


def test_completion_client_sends_grounding_context_to_openai_compatible_endpoint() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer test-key"
        payload = json.loads(request.content)
        assert payload["model"] == "llama3.1:latest"
        assert "reasoning_effort" not in payload
        assert "[1] src/app.py:10-10" in payload["messages"][1]["content"]
        assert payload["response_format"]["type"] == "json_schema"
        assert payload["temperature"] == 0
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": json.dumps({"sections": [
                {"text": "The app is created in src/app.py.", "source_ids": [1]}
            ]})}}]},
        )

    client = CompletionClient(
        base_url="http://llm.test/v1",
        api_key="test-key",
        model="llama3.1:latest",
        transport=httpx.MockTransport(handler),
    )

    answer = client.answer(
        "Where is the app created?",
        [
            RetrievedChunk(
                path="src/app.py",
                text="app = FastAPI()",
                start_line=10,
                end_line=10,
                commit_sha="abc123",
                score=0.9,
            )
        ],
    )

    assert answer == "The app is created in src/app.py. [1]"


def test_completion_client_rejects_source_ids_outside_the_supplied_context() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({
            "sections": [{"text": "The app runs here.", "source_ids": [1, 99, 1]}]
        })}}]})

    client = CompletionClient("http://llm.test/v1", "test-key", "llama3.1:latest", httpx.MockTransport(handler))
    answer = client.answer("Where is app?", [RetrievedChunk("src/app.py", "app = FastAPI()", 10, 10, "abc123", 0.9)])

    assert answer == "The app runs here. [1]"


def test_completion_rejects_code_identifier_absent_from_cited_span() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({
            "sections": [{"text": "URLSafeSerializer uses TimestampSigner.", "source_ids": [1]}]
        })}}]})

    client = CompletionClient("http://llm.test/v1", "test-key", "llama3.1:latest", httpx.MockTransport(handler))
    context = [
        RetrievedChunk("tests/test_url_safe.py", "from x import URLSafeSerializer", 1, 1, "abc123", 0.9),
        RetrievedChunk("src/timed.py", "class TimestampSigner:", 1, 1, "abc123", 0.9),
    ]

    assert client.answer("How are URLSafeSerializer and TimestampSigner used?", context) == (
        "There is not enough information in the provided repository context to answer."
    )


def test_completion_rejects_answer_that_omits_a_requested_code_identifier() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({
            "sections": [{"text": "URLSafeSerializer handles URL-safe data.", "source_ids": [1]}]
        })}}]})

    client = CompletionClient("http://llm.test/v1", "test-key", "llama3.1:latest", httpx.MockTransport(handler))
    context = [
        RetrievedChunk("src/url_safe.py", "class URLSafeSerializer:", 1, 1, "abc123", 0.9),
        RetrievedChunk("src/timed.py", "class TimestampSigner:", 1, 1, "abc123", 0.9),
    ]

    assert client.answer("How do URLSafeSerializer and TimestampSigner contribute?", context) == (
        "There is not enough information in the provided repository context to answer."
    )


def test_completion_client_does_not_present_uncited_sections_as_grounded_answers() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({
            "sections": [{"text": "Unsupported claim.", "source_ids": [99]}]
        })}}]})

    client = CompletionClient("http://llm.test/v1", "test-key", "llama3.1:latest", httpx.MockTransport(handler))
    answer = client.answer("What evidence?", [RetrievedChunk("README.md", "Evidence", 1, 1, "abc123", 0.9)])

    assert answer == "There is not enough information in the provided repository context to answer."


def test_completion_client_skips_model_call_when_no_context_is_available() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("A context-free answer must not call the model")

    client = CompletionClient("http://llm.test/v1", "test-key", "llama3.1:latest", httpx.MockTransport(handler))

    assert client.answer("What?", []) == (
        "There is not enough information in the provided repository context to answer."
    )


def test_completion_rejects_unrelated_context_without_model_call() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("Unrelated context must not reach the model")

    client = CompletionClient("http://llm.test/v1", "test-key", "llama3.1:latest", httpx.MockTransport(handler))
    context = [RetrievedChunk("src/signer.py", "class Signer: pass", 1, 1, "abc123", 0.9)]

    assert client.answer("Does this repository include Kubernetes deployment manifests?", context) == (
        "There is not enough information in the provided repository context to answer."
    )
    assert list(client.stream_answer("Does this repository include Kubernetes deployment manifests?", context)) == [
        AnswerComplete("There is not enough information in the provided repository context to answer.")
    ]


def test_explicit_source_statement_of_absence_can_be_cited() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({
            "sections": [{"text": "Kubernetes deployment manifests are not included.", "source_ids": [1]}]
        })}}]})

    client = CompletionClient("http://llm.test/v1", "test-key", "llama3.1:latest", httpx.MockTransport(handler))
    context = [RetrievedChunk("README.md", "Kubernetes deployment manifests are not included.",
                              1, 1, "abc123", 0.9)]

    assert client.answer("Does this repository include Kubernetes deployment manifests?", context) == (
        "Kubernetes deployment manifests are not included. [1]"
    )


def test_completion_stream_shows_text_then_validated_paragraph_checkpoint() -> None:
    fragments = ['{"sections":[{"text":"The app ', 'runs here.","source_ids":[1]}]}']

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert payload["stream"] is True
        assert payload["response_format"]["type"] == "json_schema"
        assert request.extensions["timeout"]["read"] == 180.0
        lines = [
            "data: " + json.dumps({"choices": [{"delta": {"content": fragment}}]}) + "\n\n"
            for fragment in fragments
        ]
        return httpx.Response(200, text="".join(lines) + "data: [DONE]\n\n")

    client = CompletionClient("http://llm.test/v1", "test-key", "llama3.1:latest", httpx.MockTransport(handler))
    context = [RetrievedChunk("src/app.py", "app = FastAPI()", 10, 10, "abc123", 0.9)]

    events = list(client.stream_answer("Where is app?", context))

    assert events == [
        AnswerDelta("The app "),
        AnswerDelta("runs here."),
        AnswerCheckpoint("The app runs here. [1]"),
        AnswerComplete("The app runs here. [1]"),
    ]


def test_completion_stream_retracts_an_uncited_draft() -> None:
    fragment = '{"sections":[{"text":"Unsupported.","source_ids":[99]}]}'

    def handler(request: httpx.Request) -> httpx.Response:
        line = "data: " + json.dumps({"choices": [{"delta": {"content": fragment}}]})
        return httpx.Response(200, text=line + "\n\ndata: [DONE]\n\n")

    client = CompletionClient("http://llm.test/v1", "test-key", "llama3.1:latest", httpx.MockTransport(handler))
    context = [RetrievedChunk("src/app.py", "app = FastAPI()", 10, 10, "abc123", 0.9)]

    events = list(client.stream_answer("Where is app?", context))

    assert events == [
        AnswerDelta("Unsupported."),
        AnswerCheckpoint(""),
        AnswerComplete("There is not enough information in the provided repository context to answer."),
    ]


def test_completion_stream_checkpoints_each_paragraph_before_final_answer() -> None:
    fragments = [
        '{"sections":[{"text":"First paragraph","source_ids":[1]},',
        '{"text":"Second paragraph","source_ids":[1]}]}',
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        lines = [
            "data: " + json.dumps({"choices": [{"delta": {"content": fragment}}]}) + "\n\n"
            for fragment in fragments
        ]
        return httpx.Response(200, text="".join(lines) + "data: [DONE]\n\n")

    client = CompletionClient("http://llm.test/v1", "test-key", "llama3.1:latest", httpx.MockTransport(handler))
    context = [RetrievedChunk("README.md", "Evidence", 1, 1, "abc123", 0.9)]

    events = list(client.stream_answer("What evidence?", context))

    assert [event.text for event in events if isinstance(event, AnswerCheckpoint)] == [
        "First paragraph [1]",
        "First paragraph [1]\n\nSecond paragraph [1]",
    ]
    assert events[-1] == AnswerComplete("First paragraph [1]\n\nSecond paragraph [1]")


def test_completion_rejects_an_unpaired_unicode_surrogate() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        content = json.dumps({"sections": [{"text": "Bad \ud83d", "source_ids": [1]}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    client = CompletionClient("http://llm.test/v1", "test-key", "llama3.1:latest", httpx.MockTransport(handler))
    context = [RetrievedChunk("README.md", "Evidence", 1, 1, "abc123", 0.9)]

    assert client.answer("What evidence?", context) == (
        "There is not enough information in the provided repository context to answer."
    )


def test_stream_records_provider_usage_without_treating_it_as_answer_text() -> None:
    from app.rag.model_usage import usage

    fragment = json.dumps({"sections": [{"text": "App runs here.", "source_ids": [1]}]})

    def handler(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content)["stream_options"] == {"include_usage": True}
        events = [
            {"choices": [{"delta": {"content": fragment}}]},
            {"choices": [], "usage": {"prompt_tokens": 0, "completion_tokens": 12}},
        ]
        return httpx.Response(200, text="".join(f"data: {json.dumps(event)}\n\n" for event in events)
                              + "data: [DONE]\n\n")

    client = CompletionClient("http://llm.test/v1", "test", "local", httpx.MockTransport(handler))
    context = [RetrievedChunk("app.py", "app = FastAPI()", 1, 1, "sha", 0.9)]
    measured: dict[str, int] = {}
    token = usage.set(measured)
    try:
        assert list(client.stream_answer("Where is app?", context))[-1] == AnswerComplete("App runs here. [1]")
    finally:
        usage.reset(token)
    assert measured == {"prompt_tokens": 0, "completion_tokens": 12}


def test_non_thinking_requests_exclude_reasoning_from_answers_and_verdicts():
    fragment = json.dumps({"sections": [{"text": "App runs here.", "source_ids": [1]}]})

    def handler(request):
        payload = json.loads(request.content)
        assert payload["reasoning_effort"] == "none"
        if payload.get("stream"):
            chunks = [{"reasoning": "Private reasoning."}, {"content": fragment}]
            return httpx.Response(200, text="".join(
                f'data: {json.dumps({"choices": [{"delta": chunk}]})}\n\n' for chunk in chunks
            ) + "data: [DONE]\n\n")
        verdict = payload["response_format"]["json_schema"]["name"] == "claim_check"
        return httpx.Response(200, json={"choices": [{"message": {
            "reasoning": '{"supported":true}', "content": '{"supported":false}' if verdict else fragment,
        }}]})

    with_transport = httpx.MockTransport(handler)
    client = CompletionClient("http://llm.test/v1", "test", "local", with_transport, disable_thinking=True)
    context = [RetrievedChunk("app.py", "app = FastAPI()", 1, 1, "sha", 0.9)]
    assert client.answer("Where is app?", context) == "App runs here. [1]"
    events = list(client.stream_answer("Where is app?", context))
    assert events[-1] == AnswerComplete("App runs here. [1]")
    assert all("Private reasoning." not in event.text for event in events)
    assert client.verify_comparison("Which app?", "App runs here.", context) is False


def test_overlapping_completion_requests_keep_their_model_and_thinking_policy(monkeypatch):
    settings = Settings.model_construct(
        openai_base_url="http://ollama.test/v1", openai_api_key="test",
        ollama_chat_model="github-rag-llama3.1:8k", ollama_agent_model="github-rag-qwen:8k",
    )
    overlap = Barrier(2)

    def handler(request):
        payload = json.loads(request.content)
        overlap.wait(timeout=5)
        model = payload["model"]
        assert payload.get("reasoning_effort") == ("none" if model == settings.agent_model else None)
        content = json.dumps({"sections": [{"text": model, "source_ids": [1]}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: client(
        **{**kwargs, "transport": httpx.MockTransport(handler)},
    ))
    chat, agent = (_completion(settings, model) for model in (settings.chat_model, settings.agent_model))
    context = [RetrievedChunk("app.py", "app = FastAPI()", 1, 1, "sha", 0.9)]
    try:
        with ThreadPoolExecutor(2) as pool:
            chat_call = pool.submit(chat.answer, "Where is app?", context)
            agent_call = pool.submit(agent.answer, "Where is app?", context)
            assert chat_call.result() == f"{settings.chat_model} [1]"
            assert agent_call.result() == f"{settings.agent_model} [1]"
    finally:
        chat.close()
        agent.close()
