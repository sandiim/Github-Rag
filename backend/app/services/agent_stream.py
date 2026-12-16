"""NDJSON transport for the existing agent workflow."""

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator
from dataclasses import asdict

import httpx

from app.services.agent import AgentRepositoryDenied, AgentService
from app.services.chat_stream import _line
from app.services.execution import ExecutionEvent

logger = logging.getLogger("uvicorn.error")


async def stream_agent(
    service: AgentService, repository_id: uuid.UUID, question: str,
) -> AsyncIterator[str]:
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[dict | None] = asyncio.Queue()
    closed = False
    final_event: ExecutionEvent | None = None

    def publish(event: ExecutionEvent) -> None:
        nonlocal final_event
        if event["event"] == "agent_request_complete":
            final_event = event
        if not closed:
            loop.call_soon_threadsafe(queue.put_nowait, {"type": "execution", "event": event})

    async def run() -> None:
        try:
            result = await service.ask(repository_id, question, publish=publish)
            # All execution callbacks, including worker threads, schedule in FIFO order.
            loop.call_soon(queue.put_nowait, {
                "type": "complete", "text": result.answer.text,
                "citations": [asdict(citation) for citation in result.answer.citations],
                "execution": {
                    **result.answer.execution,
                    "total_duration_ms": final_event["total_duration_ms"],
                    "events": [*result.answer.execution["events"], final_event],
                },
            })
        except AgentRepositoryDenied:
            loop.call_soon(queue.put_nowait, {
                "type": "error", "message": "Repository is outside the MCP allowlist.",
            })
        except httpx.TimeoutException:
            loop.call_soon(queue.put_nowait, {
                "type": "error", "message": "The Ollama fallback timed out. Please try again.",
            })
        except httpx.HTTPError:
            loop.call_soon(queue.put_nowait, {
                "type": "error", "message": "The Ollama fallback failed. Check model availability.",
            })
        except Exception as error:  # noqa: BLE001 - terminate the stream with a safe error
            logger.warning("Agent stream failed (%s)", type(error).__name__)
            loop.call_soon(queue.put_nowait, {
                "type": "error", "message": "Agent request failed. Check conversation history before retrying.",
            })
        finally:
            loop.call_soon(queue.put_nowait, None)

    task = asyncio.create_task(run())
    try:
        while (event := await queue.get()) is not None:
            yield _line(event)
    finally:
        closed = True
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
