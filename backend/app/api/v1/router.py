"""Versioned /api/v1 FastAPI router aggregation."""

from __future__ import annotations

from fastapi import APIRouter

from backend.app.api.v1 import (
    audit,
    auth,
    catalog,
    customers,
    estimate,
    health,
    integrations,
    quotes,
    rfqs,
    sample,
    workspaces,
)

api_v1_router = APIRouter(prefix="/api/v1")

api_v1_router.include_router(health.router)
api_v1_router.include_router(estimate.router)
api_v1_router.include_router(auth.router)
api_v1_router.include_router(workspaces.router)
api_v1_router.include_router(sample.router)
api_v1_router.include_router(catalog.router)
api_v1_router.include_router(customers.router)
api_v1_router.include_router(rfqs.router)
api_v1_router.include_router(quotes.router)
api_v1_router.include_router(integrations.router)
api_v1_router.include_router(audit.router)
