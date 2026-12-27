"""Structured API error classes and FastAPI exception handlers."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse


class QuoteAIError(Exception):
    """Domain or HTTP error serialized into the standard QuoteAI error envelope."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or {}


def error_response(
    status_code: int,
    code: str,
    message: str,
    request_id: str,
    details: dict[str, Any] | None = None,
) -> JSONResponse:
    """Build standard JSON error response."""
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "code": code,
                "message": message,
                "request_id": request_id,
                "details": details or {},
            }
        },
    )


async def quoteai_error_handler(request: Request, exc: QuoteAIError) -> JSONResponse:
    request_id = getattr(request.state, "request_id", "req_unknown")
    return error_response(exc.status_code, exc.code, exc.message, request_id, exc.details)


async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    request_id = getattr(request.state, "request_id", "req_unknown")
    detail = exc.detail
    if isinstance(detail, dict) and "code" in detail:
        return error_response(
            exc.status_code,
            str(detail["code"]),
            str(detail.get("message", "Request error")),
            request_id,
            detail.get("details"),
        )
    return error_response(
        exc.status_code,
        f"HTTP_{exc.status_code}",
        str(detail),
        request_id,
    )
