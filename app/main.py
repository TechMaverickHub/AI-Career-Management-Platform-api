"""FastAPI app factory: logging, database, error handlers, middleware and routers.

Run with `uvicorn app.main:create_app --factory`. There is no module-level app: building one
needs the settings (JWT secret), and importing this module must work without a `.env`.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api.router import API_PREFIX, api_router
from app.core.config import Settings, get_settings
from app.core.database import create_db_engine, create_session_factory
from app.core.exceptions import register_exception_handlers
from app.core.logging import REQUEST_ID_HEADER, RequestContextMiddleware, configure_logging
from app.integrations.github.client import build_github
from app.integrations.jobs.registry import build_job_sources
from app.integrations.llm.registry import build_providers
from app.integrations.telegram.client import build_telegram
from app.services.auth_service import create_login_limiter


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    yield
    app.state.engine.dispose()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title="AI Career Management Platform API",
        version=__version__,
        description="Local backend for a personal career management platform.",
        lifespan=lifespan,
        # A public instance need not publish its own map (task 022).
        docs_url="/docs" if settings.docs_enabled else None,
        redoc_url="/redoc" if settings.docs_enabled else None,
        openapi_url="/openapi.json" if settings.docs_enabled else None,
    )
    # Per-app state, so tests get an isolated database and limiter by passing other settings.
    app.state.settings = settings
    app.state.engine = create_db_engine(settings.database_url)
    app.state.session_factory = create_session_factory(app.state.engine)
    app.state.login_limiter = create_login_limiter()
    app.state.llm_providers = build_providers(settings)
    app.state.job_sources = build_job_sources()
    app.state.telegram = build_telegram(settings)  # None unless configured
    app.state.github = build_github(settings)  # None unless repo set and token stored

    register_exception_handlers(app)
    # Middleware added last runs outermost: CORS wraps the request log and handled errors.
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins,
        allow_methods=["*"],
        allow_headers=["Authorization", "Content-Type"],
        expose_headers=[REQUEST_ID_HEADER],
    )
    app.include_router(api_router, prefix=API_PREFIX)
    return app
