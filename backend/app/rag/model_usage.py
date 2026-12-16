"""Read the numeric usage fields provided by the OpenAI-compatible model endpoint."""

from contextvars import ContextVar

usage: ContextVar[dict[str, int] | None] = ContextVar("model_usage", default=None)


def record_usage(payload: object) -> None:
    target = usage.get()
    if target is None or not isinstance(payload, dict):
        return
    reported = payload.get("usage")
    if isinstance(reported, dict):
        for key in ("prompt_tokens", "completion_tokens"):
            value = reported.get(key)
            if type(value) is int and value >= 0:
                target[key] = value
