"""Tests for the RAGAS-free helpers in ragas_eval. RAGAS is not imported here, and no network is used."""

import asyncio

import httpx

from eval import ragas_eval
from eval.ragas_eval import (
    FALLBACK_WAIT_S,
    RETRY_MARGIN_S,
    DailyLimitReached,
    RateLimitedTransport,
    TokenBudget,
    estimate_judge_load,
    is_daily_limit,
    load_references,
    redact,
    retry_after_seconds,
)


class ApiError(Exception):
    pass


def test_daily_token_quota_is_detected():
    exc = ApiError("Rate limit reached for model `openai/gpt-oss-120b` on tokens per day (TPD): Limit 200000")
    assert is_daily_limit(exc)


def test_daily_request_quota_is_detected():
    assert is_daily_limit(ApiError("Rate limit reached on requests per day (RPD): Limit 1000"))


def test_per_minute_limit_is_not_daily():
    assert not is_daily_limit(ApiError("Rate limit reached on tokens per minute (TPM): Limit 8000"))


def test_daily_limit_found_in_cause_chain():
    outer = RuntimeError("judge call failed")
    outer.__cause__ = ApiError("on tokens per day (TPD)")
    assert is_daily_limit(outer)


def test_daily_limit_error_type_is_distinct():
    assert issubclass(DailyLimitReached, RuntimeError)


def test_wait_time_is_read_from_groq_message():
    headers = httpx.Headers({})
    assert retry_after_seconds(headers, "Please try again in 11.01s.") == 11.01
    assert retry_after_seconds(headers, "Please try again in 1m30.5s.") == 90.5
    assert retry_after_seconds(headers, "Please try again in 500ms.") == 0.5


def test_retry_after_header_takes_precedence():
    assert retry_after_seconds(httpx.Headers({"retry-after": "7"}), "try again in 11s") == 7.0


def test_missing_wait_time_falls_back():
    assert retry_after_seconds(httpx.Headers({}), "no hint here") == FALLBACK_WAIT_S


def test_redact_removes_key_and_org_shaped_ids():
    original = ragas_eval._known_secrets[:]
    try:
        ragas_eval._known_secrets[:] = ["abc123secretkey"]
        text = redact("auth abc123secretkey org_01HXYZ987 gsk_abcdef123456 sk-proj-abcdefghijk")
        assert "abc123secretkey" not in text
        assert "org_01HXYZ987" not in text
        assert "gsk_abcdef123456" not in text
    finally:
        ragas_eval._known_secrets[:] = original


def _run_through_transport(handler, budget=None):
    async def run():
        client = httpx.AsyncClient(transport=RateLimitedTransport(
            httpx.MockTransport(handler), budget or TokenBudget(7000)))
        return await client.post("https://judge.test/v1/chat/completions",
                                 json={"max_tokens": 100, "messages": []})
    return asyncio.run(run())


def test_per_minute_429_is_waited_out_then_retried(monkeypatch):
    sleeps = []

    async def fake_sleep(seconds, *args, **kwargs):
        sleeps.append(seconds)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, json={"error": {"message":
                "Rate limit reached on tokens per minute (TPM): Limit 8000, Used 4484, Requested 4984. "
                "Please try again in 11.01s."}})
        return httpx.Response(200, json={"ok": True})

    response = _run_through_transport(handler)
    assert response.status_code == 200
    assert calls["n"] == 2
    assert sleeps and abs(sleeps[0] - (11.01 + RETRY_MARGIN_S)) < 1e-9


def test_daily_429_is_returned_at_once_without_waiting(monkeypatch):
    sleeps = []

    async def fake_sleep(seconds, *args, **kwargs):
        sleeps.append(seconds)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(429, json={"error": {"message":
            "Rate limit reached on tokens per day (TPD): Limit 200000, Used 199000. Please try again in 3h2m."}})

    response = _run_through_transport(handler)
    assert response.status_code == 429
    assert calls["n"] == 1
    assert sleeps == []
    assert is_daily_limit(RuntimeError(response.text))


def test_estimate_counts_five_calls_with_reference_and_three_without():
    row = {"repo": "m", "id": "F01", "question": "q" * 40, "answer": "a" * 40,
           "retrieved": [{"text": "x" * 400}]}
    assert estimate_judge_load([row], {})[0] == 3
    assert estimate_judge_load([row], {("m", "F01"): "r" * 80})[0] == 5


def test_reference_file_covers_the_thirty_in_scope_questions():
    refs = load_references()
    expected = {
        ("markupsafe", i) for i in [
            "F01", "F10", "F05", "F09", "I02", "I01", "I04", "I07", "M02", "M05", "M01", "P01", "P03", "P07", "P05"]
    } | {
        ("itsdangerous", i) for i in [
            "IF01", "IF11", "IF05", "IF10", "IF08", "IM01", "IM07", "IM06", "IM09", "MH02", "MH05", "MH01",
            "PP01", "PP03", "PP07"]
    }
    assert set(refs) == expected
    assert all(text.strip() for text in refs.values())


def test_rewritten_short_references_are_full_sentences():
    refs = load_references()
    for key in [("itsdangerous", i) for i in ["IF01", "IF05", "IF08", "IF10", "IF11", "IM01"]]:
        assert refs[key].endswith("."), key
        assert len(refs[key].split()) >= 8, key
