"""Ollama embedding adapter."""

import httpx

from app.core.settings import Settings


def model_availability(settings: Settings) -> dict:
    """Check locally installed models without starting inference."""
    try:
        base_url = settings.openai_base_url.rstrip("/").removesuffix("/v1")
        response = httpx.get(f"{base_url}/api/tags", timeout=3)
        response.raise_for_status()
        installed = {item["name"] for item in response.json()["models"]}
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        installed = None

    def status(model: str) -> dict:
        name = model if ":" in model.rsplit("/", 1)[-1] else f"{model}:latest"
        reason = "ollama_unreachable" if installed is None else (
            None if name in installed else "model_missing"
        )
        return {"model": model, "available": reason is None, "reason": reason}

    return {"traditional": status(settings.chat_model), "agent": status(settings.agent_model)}


class EmbeddingClient:
    """Request batch embeddings from a locally configured Ollama server."""

    def __init__(
        self,
        base_url: str,
        model: str,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._model = model
        self._client = httpx.Client(
            base_url=base_url,
            transport=transport,
            timeout=httpx.Timeout(120.0, connect=10.0),
        )

    def close(self) -> None:
        self._client.close()

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Embed text in order using Ollama's batch embedding endpoint."""

        if not texts:
            return []
        response = self._client.post("/api/embed", json={"model": self._model, "input": texts})
        response.raise_for_status()
        return response.json()["embeddings"]
