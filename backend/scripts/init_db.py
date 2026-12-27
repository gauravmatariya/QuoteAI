"""Idempotent MongoDB index initialization and sample workspace seed script."""

from __future__ import annotations

import asyncio

from backend.app.core.config import get_settings
from backend.app.core.db import close_mongo_client, ensure_indexes, get_database
from backend.app.seeds.sample_data import (
    CANONICAL_SAMPLE_ORG_ID,
    ensure_sample_workspace,
    generate_sample_fixtures,
)


async def init_database(*, reset_sample: bool = False) -> None:
    """Create all MongoDB indexes and seed the fictional Kestrel sample workspace."""
    settings = get_settings()
    db = get_database(settings)
    try:
        await ensure_indexes(db)
        await ensure_sample_workspace(
            db, org_id=CANONICAL_SAMPLE_ORG_ID, reset=reset_sample
        )
        generate_sample_fixtures()
    finally:
        await close_mongo_client()


def main() -> None:
    asyncio.run(init_database(reset_sample=False))


if __name__ == "__main__":
    main()
