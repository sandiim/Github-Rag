"""FastAPI application factory."""

from contextlib import ExitStack, asynccontextmanager

from fastapi import FastAPI

from app.api.routes import router


def create_app() -> FastAPI:
    """Create the HTTP application without initializing external services."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        with app.state.agent_resources:
            yield
        app.state.agent_service = None

    app = FastAPI(title="GitHub Repository RAG", lifespan=lifespan)
    app.state.agent_resources = ExitStack()
    app.state.agent_service = None
    app.include_router(router)
    return app


app = create_app()
