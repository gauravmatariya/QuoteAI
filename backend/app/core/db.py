"""MongoDB async client management, index initialization, and replica-set transaction helper."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

from pymongo import ASCENDING, DESCENDING, AsyncMongoClient, ReturnDocument
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import OperationFailure, PyMongoError

from backend.app.core.config import Settings, get_settings

_client: AsyncMongoClient[dict[str, Any]] | None = None
_has_replica_set: bool | None = None


def get_mongo_client(settings: Settings | None = None) -> AsyncMongoClient[dict[str, Any]]:
    """Return process-wide singleton AsyncMongoClient with serverless-safe pool bounds."""
    global _client
    if _client is None:
        cfg = settings or get_settings()
        _client = AsyncMongoClient(
            cfg.mongodb_uri,
            maxPoolSize=6,
            minPoolSize=0,
            serverSelectionTimeoutMS=5000,
            connectTimeoutMS=10000,
            uuidRepresentation="standard",
        )
    return _client


def get_database(settings: Settings | None = None) -> AsyncDatabase[dict[str, Any]]:
    """Return target MongoDB database instance."""
    cfg = settings or get_settings()
    return get_mongo_client(cfg)[cfg.mongodb_db_name]


async def close_mongo_client() -> None:
    """Close MongoDB client gracefully on shutdown."""
    global _client, _has_replica_set
    if _client is not None:
        await _client.close()
        _client = None
        _has_replica_set = None


async def is_replica_set(settings: Settings | None = None) -> bool:
    """Detect whether connected MongoDB supports multi-document transactions."""
    global _has_replica_set
    if _has_replica_set is not None:
        return _has_replica_set
    client = get_mongo_client(settings)
    try:
        hello = await client.admin.command("hello")
        _has_replica_set = bool(hello.get("setName") or hello.get("msg") == "isdbgrid")
    except (PyMongoError, OSError):
        _has_replica_set = False
    return _has_replica_set


@asynccontextmanager
async def mongo_transaction(
    settings: Settings | None = None,
) -> AsyncIterator[AsyncClientSession | None]:
    """Yield an active MongoDB ACID transaction session when supported, else None."""
    client = get_mongo_client(settings)
    if await is_replica_set(settings):
        session = client.start_session()
        async with session:
            try:
                async with await session.start_transaction():
                    yield session
            except OperationFailure as exc:
                # Fallback if standalone despite hello check
                if exc.code in (20, 263):
                    yield None
                else:
                    raise
    else:
        yield None


async def next_sequence(
    db: AsyncDatabase[dict[str, Any]],
    counter_key: str,
    *,
    session: AsyncClientSession | None = None,
) -> int:
    """Atomically increment and return an integer counter in MongoDB."""
    doc = await db.counters.find_one_and_update(
        {"_id": counter_key},
        {"$inc": {"seq": 1}, "$set": {"updated_at": datetime.now(UTC)}},
        upsert=True,
        return_document=ReturnDocument.AFTER,
        session=session,
    )
    assert doc is not None
    return int(doc["seq"])


async def ensure_indexes(db: AsyncDatabase[dict[str, Any]]) -> None:
    """Create all idempotent indexes, unique constraints, and TTL indexes."""
    await db.users.create_index([("email", ASCENDING)], unique=True)
    await db.email_tokens.create_index([("token_hash", ASCENDING)], unique=True)
    await db.email_tokens.create_index([("expires_at", ASCENDING)], expireAfterSeconds=0)
    await db.sessions.create_index([("refresh_hash", ASCENDING)], unique=True)
    await db.sessions.create_index([("user_id", ASCENDING), ("revoked_at", ASCENDING)])
    await db.sessions.create_index([("expires_at", ASCENDING)], expireAfterSeconds=0)

    await db.organizations.create_index([("slug", ASCENDING)], unique=True)
    await db.memberships.create_index(
        [("org_id", ASCENDING), ("user_id", ASCENDING)], unique=True
    )
    await db.invitations.create_index([("token_hash", ASCENDING)], unique=True)
    await db.invitations.create_index([("org_id", ASCENDING), ("email", ASCENDING)])

    await db.customers.create_index(
        [("org_id", ASCENDING), ("customer_code", ASCENDING)], unique=True
    )
    await db.products.create_index([("org_id", ASCENDING), ("sku", ASCENDING)], unique=True)
    await db.products.create_index([("org_id", ASCENDING), ("mpn", ASCENDING)])
    await db.products.create_index([("org_id", ASCENDING), ("family", ASCENDING), ("active", ASCENDING)])

    await db.customer_aliases.create_index(
        [("org_id", ASCENDING), ("customer_id", ASCENDING), ("alias_normalized", ASCENDING)],
        unique=True,
    )
    await db.stock_snapshots.create_index(
        [("org_id", ASCENDING), ("product_id", ASCENDING), ("captured_at", DESCENDING)]
    )
    await db.price_books.create_index(
        [("org_id", ASCENDING), ("kind", ASCENDING), ("active", ASCENDING)]
    )

    await db.catalog_batches.create_index(
        [("org_id", ASCENDING), ("version_num", DESCENDING)]
    )
    await db.rfqs.create_index([("org_id", ASCENDING), ("rfq_number", ASCENDING)], unique=True)
    await db.rfqs.create_index([("org_id", ASCENDING), ("created_at", DESCENDING)])
    await db.documents.create_index([("org_id", ASCENDING), ("sha256", ASCENDING)])
    await db.documents.create_index([("org_id", ASCENDING), ("rfq_id", ASCENDING)])
    await db.rfq_lines.create_index([("org_id", ASCENDING), ("rfq_id", ASCENDING), ("line_no", ASCENDING)])

    await db.clarifications.create_index([("org_id", ASCENDING), ("rfq_id", ASCENDING)])
    await db.quotes.create_index(
        [("org_id", ASCENDING), ("quote_number", ASCENDING)],
        unique=True,
        partialFilterExpression={"quote_number": {"$type": "string"}},
    )
    await db.quote_revisions.create_index(
        [("org_id", ASCENDING), ("quote_id", ASCENDING), ("version", ASCENDING)], unique=True
    )
    await db.jobs.create_index([("org_id", ASCENDING), ("created_at", DESCENDING)])
    await db.idempotency_keys.create_index(
        [("org_id", ASCENDING), ("scope", ASCENDING), ("key", ASCENDING)], unique=True
    )
    await db.audit_events.create_index([("org_id", ASCENDING), ("created_at", DESCENDING)])
    await db.audit_events.create_index(
        [("org_id", ASCENDING), ("record_type", ASCENDING), ("record_id", ASCENDING)]
    )
    await db.dev_outbox.create_index([("to_email", ASCENDING), ("created_at", DESCENDING)])
