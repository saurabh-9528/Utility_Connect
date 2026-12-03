"""FastAPI application factory and Uvicorn ASGI entrypoint for Utility Connect."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import Settings, get_settings
from app.core.database import dispose_engine
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.modules.analytics.router import analytics_router, logs_router
from app.modules.auth.router import router as auth_router
from app.modules.consumers.router import router as consumers_router
from app.modules.grievances.router import router as grievances_router
from app.modules.ocr.router import router as media_router
from app.modules.qr.router import router as qr_router
from app.modules.readings.router import router as readings_router
from app.modules.whatsapp.router import router as whatsapp_router

_ALLOWED_CORS_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
_ALLOWED_CORS_HEADERS = ["Authorization", "Content-Type", "X-Request-ID"]


@asynccontextmanager
async def _lifespan(_application: FastAPI) -> AsyncIterator[None]:
    """Dispose pooled async database engine on application shutdown."""
    yield
    await dispose_engine()


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    cfg = settings if settings is not None else get_settings()

    allowed_origins = [origin for origin in cfg.cors_origins if origin and origin != "*"]
    if not allowed_origins:
        raise ValueError(
            "CORS_ORIGINS must contain at least one explicit non-wildcard origin."
        )

    configure_logging()

    application = FastAPI(
        title=cfg.app_name,
        version="0.1.0",
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=_lifespan,
    )
    register_exception_handlers(application)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=_ALLOWED_CORS_METHODS,
        allow_headers=_ALLOWED_CORS_HEADERS,
    )
    application.include_router(auth_router, prefix="/api/v1")
    application.include_router(consumers_router, prefix="/api/v1")
    application.include_router(whatsapp_router, prefix="/api/v1")
    application.include_router(media_router, prefix="/api/v1")
    application.include_router(readings_router, prefix="/api/v1")
    application.include_router(grievances_router, prefix="/api/v1")
    application.include_router(qr_router, prefix="/api/v1")
    application.include_router(analytics_router, prefix="/api/v1")
    application.include_router(logs_router, prefix="/api/v1")

    @application.get("/api/v1/health", tags=["Health"])
    async def health_check() -> dict[str, str]:
        """Liveness healthcheck endpoint."""
        return {"status": "ok"}

    return application


app = create_app()
