import asyncio
import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.log_redaction import install_log_redaction
from app.core.middleware import BodySizeLimitMiddleware
from app.core.rate_limiter import rate_limiter
from app.core.security_headers import SecurityHeadersMiddleware

logger = logging.getLogger("aera")


def _envelope(request: Request, status_code: int, code: str, message: str, details=None) -> JSONResponse:
    body = {
        "error": {
            "code": code,
            "message": message,
            "request_id": getattr(request.state, "request_id", None),
            "details": details,
        }
    }
    return JSONResponse(status_code=status_code, content=body)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Optionally run the ingestion worker inside the API process (small deployments)."""
    settings = get_settings()
    stop = asyncio.Event()
    task: asyncio.Task[None] | None = None
    if settings.run_ingestion_worker:
        from app.core.storage import get_storage
        from app.rag.embeddings import get_embedder
        from app.workers.ingest import worker_loop

        task = asyncio.create_task(worker_loop(get_storage(), get_embedder(), stop))
    if settings.workflow_recover_on_start:
        try:
            from app.api.v1.chat import get_chat_deps, get_reranker
            from app.llm.factory import get_llm
            from app.rag.embeddings import get_embedder
            from app.services import workflow_service

            deps = get_chat_deps(settings, get_llm(), get_embedder(), get_reranker(settings))
            await workflow_service.recover_stale(deps)
        except Exception:  # noqa: BLE001 - recovery must never prevent the API from starting
            logger.exception("Workflow recovery failed at startup")
    try:
        yield
    finally:
        stop.set()
        if task is not None:
            await task


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        lifespan=lifespan,
        title="AERA API",
        description="Assistant for Quick Response and Action - enterprise knowledge intelligence platform",
        version="0.1.0",
        docs_url="/docs" if settings.environment != "production" else None,
        redoc_url=None,
    )
    install_log_redaction()
    from app.observability.tracing import configure as configure_tracing

    configure_tracing(settings)
    rate_limiter.enabled = settings.rate_limit_enabled
    rate_limiter.backend = settings.rate_limit_backend
    app.add_middleware(SecurityHeadersMiddleware, hsts=settings.environment == "production")
    app.add_middleware(
        BodySizeLimitMiddleware,
        default_limit=1024 * 1024,
        upload_limit=settings.max_upload_bytes + 1024 * 1024,  # multipart framing overhead
        upload_path_marker="/documents",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,  # tokens travel in the Authorization header, not cookies
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next):
        request.state.request_id = uuid.uuid4().hex
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.exception_handler(AppError)
    async def app_error_handler(request: Request, exc: AppError):
        response = _envelope(request, exc.status_code, exc.code, exc.message, exc.details)
        if exc.status_code == 401:
            response.headers["WWW-Authenticate"] = "Bearer"
        for name, value in (exc.headers or {}).items():
            response.headers[name] = value
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError):
        # Deliberately omit the submitted value ("input") so passwords never echo back.
        details = [{"field": ".".join(str(p) for p in e["loc"]), "message": e["msg"]} for e in exc.errors()]
        return _envelope(request, 422, "validation_error", "Request validation failed", details)

    @app.exception_handler(StarletteHTTPException)
    async def http_handler(request: Request, exc: StarletteHTTPException):
        return _envelope(request, exc.status_code, "http_error", str(exc.detail))

    @app.exception_handler(Exception)
    async def unhandled_handler(request: Request, exc: Exception):
        logger.exception("Unhandled error request_id=%s", getattr(request.state, "request_id", None))
        return _envelope(request, 500, "internal_error", "An unexpected error occurred")

    @app.get("/health", tags=["health"])
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready", tags=["health"])
    async def ready() -> JSONResponse:
        """Readiness: can this instance serve traffic (database reachable, migrations applied)?
        Details stay out of the response; failures are logged."""
        from sqlalchemy import text

        from app.core.database import SessionFactory

        try:
            async with SessionFactory() as session:
                await session.execute(text("SELECT 1 FROM alembic_version LIMIT 1"))
        except Exception:
            logger.exception("Readiness check failed")
            return JSONResponse({"status": "unavailable"}, status_code=503)
        return JSONResponse({"status": "ready"})

    app.include_router(api_router, prefix=settings.api_prefix)
    return app


app = create_app()
