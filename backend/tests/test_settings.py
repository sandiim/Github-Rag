from __future__ import annotations

from pathlib import Path

from app.core.settings import Settings


def test_settings_load_required_service_configuration(monkeypatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://user:pass@localhost:5432/rag")
    monkeypatch.setenv("GITHUB_TOKEN", "github-token")
    monkeypatch.setenv("OPENAI_API_KEY", "provider-key")
    monkeypatch.setenv("OPENAI_BASE_URL", "http://localhost:1234/v1")
    monkeypatch.setenv("LLM_MODEL", "llama3.1:latest")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://localhost:11434")
    monkeypatch.setenv("EMBEDDING_MODEL", "nomic-embed-text:latest")

    settings = Settings(_env_file=None)

    assert settings.database_url == "postgresql+psycopg://user:pass@localhost:5432/rag"
    assert settings.github_token == "github-token"
    assert settings.llm_model == "llama3.1:latest"
    assert settings.chat_model == settings.agent_model == "llama3.1:latest"
    assert settings.embedding_model == "nomic-embed-text:latest"


def test_role_specific_models_override_legacy_defaults(monkeypatch) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "test")
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.setenv("OPENAI_BASE_URL", "http://localhost:11434/v1")
    monkeypatch.setenv("LLM_MODEL", "legacy")
    monkeypatch.setenv("OLLAMA_CHAT_MODEL", "chat")
    monkeypatch.setenv("OLLAMA_AGENT_MODEL", "agent")
    monkeypatch.setenv("EMBEDDING_MODEL", "legacy-embed")
    monkeypatch.setenv("OLLAMA_EMBEDDING_MODEL", "embed")
    settings = Settings(_env_file=None)
    assert (settings.chat_model, settings.agent_model, settings.effective_embedding_model) == (
        "chat", "agent", "embed",
    )


def test_settings_load_project_root_env_when_started_from_backend(monkeypatch) -> None:
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    monkeypatch.chdir(Path(__file__).resolve().parents[1])

    settings = Settings()

    assert settings.github_token
    assert settings.database_url.startswith("postgresql+psycopg://github_rag:")
    assert settings.ollama_base_url == "http://localhost:11434"
    assert settings.embedding_model == "nomic-embed-text:latest"
