"""FastAPI app factory: logging, error handlers, middleware and routers."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import API_PREFIX, api_router
from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import REQUEST_ID_HEADER, RequestContextMiddleware, configure_logging


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title="AI Career Management Platform API",
        version="0.1.0",
        description="Local backend for a personal career management platform.",
    )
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


app = create_app()
