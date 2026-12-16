"""Application configuration loaded from environment variables."""

from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """Settings required by the local application services."""

    model_config = SettingsConfigDict(env_file=PROJECT_ROOT / ".env", extra="ignore")

    database_url: str = "postgresql+psycopg://github_rag:github_rag_dev_password@localhost:5432/github_rag"
    github_token: str
    openai_api_key: str
    openai_base_url: str
    llm_model: str | None = None
    ollama_chat_model: str | None = None
    ollama_agent_model: str | None = None
    ollama_embedding_model: str | None = None
    ollama_base_url: str = "http://localhost:11434"
    embedding_model: str = "nomic-embed-text:latest"
    mcp_mode: Literal["managed", "external"] = "managed"
    mcp_allowed_repository_ids: str = ""
    mcp_port: int = 8001

    @property
    def chat_model(self) -> str:
        return self.ollama_chat_model or self.llm_model or "github-rag-llama3.1:8k"

    @property
    def agent_model(self) -> str:
        return self.ollama_agent_model or self.llm_model or "github-rag-qwen:8k"

    @property
    def effective_embedding_model(self) -> str:
        return self.ollama_embedding_model or self.embedding_model
