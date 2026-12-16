import asyncio
import json

import httpx
import pytest

from app.rag.tool_planning import PlanningError, ToolPlanner, parse_plan, visible_tools

SCHEMAS = {
    "search_code": {"type": "object", "properties": {
        "repository_id": {"type": "string"}, "query": {"type": "string"},
    }, "required": ["repository_id", "query"]},
    "delete_file": {"type": "object"},
}


def test_model_schemas_hide_repository_identity_and_write_tools():
    tools = visible_tools(SCHEMAS)
    assert [tool["function"]["name"] for tool in tools] == ["search_code"]
    parameters = tools[0]["function"]["parameters"]
    assert "repository_id" not in parameters["properties"]
    assert parameters["required"] == ["query"]
    assert "repository_id" in SCHEMAS["search_code"]["properties"]


def test_plan_accepts_no_call_and_strips_model_repository_id():
    assert parse_plan({}, {"search_code"}) is None
    call = parse_plan({"tool_calls": [{"id": "one", "function": {
        "name": "search_code", "arguments": '{"query":"entry","repository_id":"wrong"}',
    }}]}, {"search_code"})
    assert call.arguments == {"query": "entry", "limit": 6}


@pytest.mark.parametrize("message", [
    {"tool_calls": [{"function": {"name": "delete_file", "arguments": "{}"}}]},
    {"tool_calls": [{"function": {"name": "search_code", "arguments": "{}"}}]},
    {"tool_calls": [{"function": {"name": "search_code", "arguments": "bad"}}]},
    {"tool_calls": [{"function": {"name": "search_code", "arguments": "{}"}}, {}]},
])
def test_plan_rejects_invalid_or_unsupported_calls(message):
    with pytest.raises(PlanningError):
        parse_plan(message, {"search_code"})


@pytest.mark.parametrize("message, reason", [
    ({"tool_calls": [{"function": {"name": "delete_file", "arguments": "{}"}}]},
     "planner_unsupported_tool"),
    ({"tool_calls": [{"function": {"name": "search_code", "arguments": "{}"}}]},
     "planner_invalid_arguments"),
    ({"tool_calls": [{"function": {"name": "search_code", "arguments": "bad"}}]},
     "planner_invalid_json"),
    ({"tool_calls": [{"function": {"name": "search_code", "arguments": "{}"}}, {}]},
     "planner_multiple_calls"),
])
def test_plan_assigns_distinct_safe_failure_reasons(message, reason):
    with pytest.raises(PlanningError) as failure:
        parse_plan(message, {"search_code"})
    assert failure.value.reason == reason


def test_planner_disables_thinking_and_reads_only_tool_calls(monkeypatch):
    def handler(request):
        payload = json.loads(request.content)
        assert payload["reasoning_effort"] == "none"
        return httpx.Response(200, json={"choices": [{"message": {
            "reasoning": '{"tool_calls":[{"function":{"name":"delete_file"}}]}',
            "tool_calls": [{"function": {
                "name": "search_code", "arguments": '{"query":"entry"}',
            }}],
        }}]})

    async_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: async_client(
        **kwargs, transport=httpx.MockTransport(handler),
    ))
    planner = ToolPlanner("http://llm.test/v1", "test", "local", disable_thinking=True)
    call = asyncio.run(planner.plan("Find the entry point", [], SCHEMAS))
    assert call.name == "search_code"
    assert call.arguments == {"query": "entry", "limit": 6}
