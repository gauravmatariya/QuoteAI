"""Health and database readiness probes."""

from __future__ import annotations

from fastapi import APIRouter
from pymongo.errors import PyMongoError

from backend.app.api.v1.deps import DbDep
from backend.app.core.errors import QuoteAIError

router = APIRouter(tags=["health"])


@router.get("/health")
async def health() -> dict[str, str]:
    """Liveness probe."""
    return {"status": "ok", "service": "quoteai", "version": "0.1.0"}


@router.get("/ready")
async def ready(db: DbDep) -> dict[str, str]:
    """Readiness probe verifying MongoDB connectivity."""
    try:
        await db.command("ping")
    except (PyMongoError, OSError) as exc:
        raise QuoteAIError(503, "DB_UNAVAILABLE", "Database connection is not ready.") from exc
    return {"status": "ready", "database": "connected"}
