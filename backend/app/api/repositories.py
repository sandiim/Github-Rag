"""Repository HTTP endpoints."""

import asyncio
import uuid
from typing import Annotated

import anyio
import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse

from app.api.dependencies import (
    get_agent_service,
    get_chat_service,
    get_chat_stream_service,
    get_repository_service,
)
from app.api.schemas import (
    AgentChatResponse,
    ChatRequest,
    ChatResponse,
    CitationResponse,
    ConversationResponse,
    CreateRepositoryRequest,
    IngestionResponse,
    MessageResponse,
    ModelAvailabilityResponse,
    RepositoryResponse,
    SourceResponse,
)
from app.core.settings import Settings
from app.github.client import GitHubRateLimitError, InvalidRepositoryUrl
from app.rag.ollama import model_availability
from app.services.agent import AgentPersistenceError, AgentRepositoryDenied, AgentService
from app.services.agent_stream import stream_agent
from app.services.chat import ChatService
from app.services.chat_stream import StreamingChatService
from app.services.repositories import RepositoryService, RepositorySummary

router = APIRouter(prefix="/repositories", tags=["repositories"])


@router.post("", response_model=RepositoryResponse, status_code=status.HTTP_202_ACCEPTED)
def create_repository(
    request: CreateRepositoryRequest,
    service: RepositoryService = Depends(get_repository_service),
) -> RepositoryResponse:
    try:
        return _repository_response(service.create(str(request.url)))
    except GitHubRateLimitError as error:
        raise HTTPException(status_code=429, detail=str(error)) from error
    except InvalidRepositoryUrl as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.get("", response_model=list[RepositoryResponse])
def list_repositories(
    service: RepositoryService = Depends(get_repository_service),
) -> list[RepositoryResponse]:
    return [_repository_response(repository) for repository in service.list()]


def _repository_response(repository: RepositorySummary) -> RepositoryResponse:
    return RepositoryResponse(
        id=repository.id, name=repository.name, status=repository.status,
        ingestion=IngestionResponse(**repository.latest_job.__dict__) if repository.latest_job else None,
    )


@router.get("/model-availability", response_model=ModelAvailabilityResponse)
def get_model_availability() -> dict:
    return model_availability(Settings())


@router.get("/{repository_id}", response_model=RepositoryResponse)
def get_repository(repository_id: str, service: RepositoryService = Depends(get_repository_service)) -> RepositoryResponse:
    try:
        return _repository_response(service.get(repository_id))
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.post("/{repository_id}/rebuild", response_model=RepositoryResponse, status_code=status.HTTP_202_ACCEPTED)
def rebuild_repository(repository_id: str, service: RepositoryService = Depends(get_repository_service)) -> RepositoryResponse:
    try:
        result = service.rebuild(repository_id)
    except GitHubRateLimitError as error:
        raise HTTPException(status_code=429, detail=str(error)) from error
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return _repository_response(result)


@router.get("/{repository_id}/conversation", response_model=ConversationResponse, response_model_exclude_none=True)
def get_conversation(repository_id: str, service: RepositoryService = Depends(get_repository_service)) -> ConversationResponse:
    try:
        conversation = service.conversation(repository_id)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return ConversationResponse(
        title=conversation.title,
        messages=[
            MessageResponse(
                role=message.role,
                content=message.content,
                execution=message.execution,
                citations=[CitationResponse(**citation.__dict__) for citation in message.citations],
            )
            for message in conversation.messages
        ],
    )


@router.get("/{repository_id}/source", response_model=SourceResponse)
def get_source(
    repository_id: str, path: str, commit_sha: str,
    service: RepositoryService = Depends(get_repository_service),
) -> SourceResponse:
    try:
        source = service.source(repository_id, commit_sha, path)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return SourceResponse(**source.__dict__)


@router.post("/{repository_id}/chat", response_model=ChatResponse)
def ask_question(
    repository_id: str,
    request: ChatRequest,
    service: ChatService = Depends(get_chat_service),
) -> ChatResponse:
    try:
        answer = service.ask(repository_id, request.question)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except httpx.TimeoutException as error:
        raise HTTPException(status_code=504, detail="Ollama request timed out") from error
    except httpx.HTTPError as error:
        raise HTTPException(status_code=503, detail="Ollama request failed") from error
    return ChatResponse(
        text=answer.text,
        citations=[CitationResponse(**citation.__dict__) for citation in answer.citations],
    )


@router.post("/{repository_id}/agent", response_model=AgentChatResponse)
async def ask_agent(
    repository_id: uuid.UUID,
    request: ChatRequest,
    service: Annotated[AgentService, Depends(get_agent_service)],
) -> AgentChatResponse:
    try:
        result = await service.ask(repository_id, request.question)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except AgentRepositoryDenied as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    except AgentPersistenceError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except httpx.TimeoutException as error:
        raise HTTPException(status_code=504, detail="Ollama fallback request timed out") from error
    except httpx.HTTPError as error:
        raise HTTPException(status_code=503, detail="Ollama fallback request failed") from error
    return AgentChatResponse(
        mode=result.mode, text=result.answer.text,
        citations=[CitationResponse(**citation.__dict__) for citation in result.answer.citations],
    )


class AgentStreamResponse(StreamingResponse):
    async def stream_response(self, send) -> None:
        try:
            await super().stream_response(send)
        finally:
            with anyio.CancelScope(shield=True):
                await self.body_iterator.aclose()


@router.get("/{repository_id}/agent/availability")
async def agent_availability(
    repository_id: uuid.UUID,
    service: Annotated[AgentService, Depends(get_agent_service)],
) -> dict:
    try:
        return await service.availability(repository_id)
    except LookupError:
        return {"available": False, "reason": "repository_not_found"}
    except ValueError:
        return {"available": False, "reason": "repository_not_ready"}


@router.post("/{repository_id}/agent/stream")
async def ask_agent_stream(
    repository_id: uuid.UUID, request: ChatRequest,
    service: Annotated[AgentService, Depends(get_agent_service)],
    chat: Annotated[StreamingChatService, Depends(get_chat_stream_service)],
) -> StreamingResponse:
    try:
        await asyncio.to_thread(chat.preflight, repository_id)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return AgentStreamResponse(
        stream_agent(service, repository_id, request.question),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/{repository_id}/chat/stream")
def stream_question(
    repository_id: uuid.UUID,
    request: ChatRequest,
    service: StreamingChatService = Depends(get_chat_stream_service),
) -> StreamingResponse:
    try:
        service.preflight(repository_id)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return StreamingResponse(
        service.stream(repository_id, request.question),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
