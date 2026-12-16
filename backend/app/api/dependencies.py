"""FastAPI dependency wiring for application services."""

import uuid
from collections.abc import Generator

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.core.settings import Settings
from app.mcp.client import RepositoryMCPClient
from app.mcp.server import create_mcp_server
from app.persistence.session import create_session_factory
from app.rag.completion import CompletionClient
from app.rag.ollama import EmbeddingClient
from app.rag.retrieval import RetrievalService
from app.rag.tool_planning import ToolPlanner
from app.services.agent import AgentService
from app.services.chat import ChatService
from app.services.chat_stream import StreamingChatService
from app.services.repositories import RepositoryService


def _completion(settings: Settings, model: str) -> CompletionClient:
    return CompletionClient(
        settings.openai_base_url, settings.openai_api_key, model,
        disable_thinking=model == "github-rag-qwen:8k",
    )


def get_session() -> Generator[Session, None, None]:
    settings = Settings()
    session = create_session_factory(settings.database_url)()
    try:
        yield session
    finally:
        session.close()


def get_repository_service(session: Session = Depends(get_session)) -> RepositoryService:
    return RepositoryService(session)


def get_chat_service(session: Session = Depends(get_session)) -> ChatService:
    settings = Settings()
    embeddings = EmbeddingClient(settings.ollama_base_url, settings.effective_embedding_model)
    retriever = RetrievalService(session, embeddings)
    completion = _completion(settings, settings.chat_model)
    return ChatService(session, retriever, completion, model=settings.chat_model)


def get_chat_stream_service() -> StreamingChatService:
    """Build a streamer that owns its session for the response lifetime."""

    settings = Settings()
    factory = create_session_factory(settings.database_url)
    embeddings = EmbeddingClient(settings.ollama_base_url, settings.effective_embedding_model)
    completion = _completion(settings, settings.chat_model)
    return StreamingChatService(
        factory, lambda session: RetrievalService(session, embeddings), completion, settings.chat_model,
    )


async def get_agent_service(request: Request) -> AgentService:
    """Initialize a single MCP adapter and agent service for this API lifespan on first use."""
    state = request.app.state
    if state.agent_service is not None:
        return state.agent_service

    settings = Settings()
    configured = settings.mcp_allowed_repository_ids.strip()
    allowed = (
        frozenset(uuid.UUID(value.strip()) for value in configured.split(","))
        if settings.mcp_mode == "managed" and configured else frozenset()
    )
    factory = create_session_factory(settings.database_url)
    state.agent_resources.callback(factory.kw["bind"].dispose)
    embeddings = EmbeddingClient(settings.ollama_base_url, settings.effective_embedding_model)
    state.agent_resources.callback(embeddings.close)
    completion = _completion(settings, settings.agent_model)
    state.agent_resources.callback(completion.close)
    fallback = _completion(settings, settings.chat_model)
    state.agent_resources.callback(fallback.close)
    planner = ToolPlanner(
        settings.openai_base_url, settings.openai_api_key, settings.agent_model,
        disable_thinking=settings.agent_model == "github-rag-qwen:8k",
    )

    def retriever(session: Session) -> RetrievalService:
        return RetrievalService(session, embeddings)

    server = (
        create_mcp_server(allowed, factory, retriever, indexed_allowlist=True)
        if settings.mcp_mode == "managed" else f"http://127.0.0.1:{settings.mcp_port}/mcp"
    )
    state.agent_service = AgentService(
        factory, retriever, planner, completion,
        lambda repository_id: RepositoryMCPClient(server, timeout_seconds=60, repository_id=repository_id),
        model=settings.agent_model, fallback_completion=fallback, fallback_model=settings.chat_model,
    )
    return state.agent_service
