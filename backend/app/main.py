"""FastAPI application entrypoint, security middleware, error handlers, and SPA mount."""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pymongo.errors import PyMongoError

from backend.app.api.v1.router import api_v1_router
from backend.app.core.config import get_settings
from backend.app.core.db import close_mongo_client, ensure_indexes, get_database
from backend.app.core.errors import (
    QuoteAIError,
    error_response,
    http_exception_handler,
    quoteai_error_handler,
)

logger = logging.getLogger("quoteai")

_SAFE_REQ_ID_RE = re.compile(r"^[A-Za-z0-9._-]{4,64}$")
_FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Initialize MongoDB indexes on startup and close client gracefully on shutdown."""
    settings = get_settings()
    try:
        if settings.database_configured:
            db = get_database(settings)
            await ensure_indexes(db)
    except (PyMongoError, OSError) as exc:
        logger.warning("MongoDB index setup deferred: %s", exc)
    yield
    await close_mongo_client()


def create_app() -> FastAPI:
    """Construct configured QuoteAI FastAPI application."""
    settings = get_settings()
    application = FastAPI(
        title="QuoteAI API",
        version="0.1.0",
        docs_url="/api/docs" if not settings.is_production else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if not settings.is_production else None,
        lifespan=lifespan,
    )

    allowed_origins = list(
        dict.fromkeys(
            [
                settings.app_base_url.rstrip("/"),
                "http://localhost:5173",
                "http://127.0.0.1:5173",
                "http://localhost:8000",
                "http://127.0.0.1:8000",
            ]
        )
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["*"],
    )

    @application.middleware("http")
    async def request_context_and_security_headers(request: Request, call_next: Any) -> Response:
        incoming_id = request.headers.get("X-Request-Id", "").strip()
        req_id = incoming_id if _SAFE_REQ_ID_RE.match(incoming_id) else f"req_{uuid.uuid4().hex[:12]}"
        request.state.request_id = req_id

        response: Response = await call_next(request)
        response.headers["X-Request-Id"] = req_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self'; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; "
            "font-src 'self' data:; "
            "frame-src 'self' blob:; "
            "object-src 'self' blob:; "
            "frame-ancestors 'self'; "
            "connect-src 'self';"
        )
        return response

    application.add_exception_handler(QuoteAIError, quoteai_error_handler)  # type: ignore[arg-type]
    application.add_exception_handler(HTTPException, http_exception_handler)  # type: ignore[arg-type]

    @application.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request, exc: RequestValidationError
    ) -> Response:
        req_id = getattr(request.state, "request_id", "req_unknown")
        safe_errors = [
            {
                "loc": list(err.get("loc", ())),
                "msg": str(err.get("msg", "Invalid value")),
                "type": str(err.get("type", "value_error")),
            }
            for err in exc.errors()
        ]
        return error_response(
            422,
            "VALIDATION_ERROR",
            "Request validation failed.",
            req_id,
            {"errors": safe_errors},
        )

    @application.exception_handler(PyMongoError)
    async def unavailable(request: Request, exc: PyMongoError) -> Response:
        return error_response(503, "DB_UNAVAILABLE", "Workspace services are temporarily unavailable.", request.state.request_id)

    @application.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> Response:
        req_id = getattr(request.state, "request_id", "req_unknown")
        logger.exception("Unhandled error for %s (%s): %s", request.url.path, req_id, exc)
        return error_response(
            500,
            "INTERNAL_ERROR",
            "An unexpected internal error occurred.",
            req_id,
        )

    application.include_router(api_v1_router)

    if _FRONTEND_DIST.is_dir():
        assets_dir = _FRONTEND_DIST / "assets"
        if assets_dir.is_dir():
            application.mount("/assets", StaticFiles(directory=str(assets_dir)), name="spa-assets")

        @application.get("/{full_path:path}", include_in_schema=False)
        async def spa_fallback(request: Request, full_path: str) -> Response:
            if full_path.startswith("api/") or full_path == "api":
                req_id = getattr(request.state, "request_id", "req_unknown")
                return error_response(404, "NOT_FOUND", "API endpoint not found.", req_id)
            dist_root = _FRONTEND_DIST.resolve()
            if full_path:
                candidate = (dist_root / full_path).resolve()
                if dist_root in candidate.parents and candidate.is_file():
                    return FileResponse(str(candidate))
            index_file = dist_root / "index.html"
            if index_file.is_file():
                return FileResponse(str(index_file))
            req_id = getattr(request.state, "request_id", "req_unknown")
            return error_response(404, "NOT_FOUND", "Resource not found.", req_id)

    return application


app = create_app()
