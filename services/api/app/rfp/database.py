"""PostgreSQL engine and request-scoped session for RFP domain data."""

from __future__ import annotations

import os
from collections.abc import Iterator
from functools import lru_cache

from fastapi import HTTPException, status
from sqlalchemy.engine import Engine
from sqlmodel import Session, create_engine


def get_rfp_database_url() -> str:
    """Use an explicit RFP URL, falling back to the configured telemetry PostgreSQL."""
    database_url = (
        os.environ.get("RFP_DATABASE_URL", "").strip()
        or os.environ.get("TELEMETRY_DATABASE_URL", "").strip()
    )
    if not database_url:
        raise RuntimeError("RFP_DATABASE_URL or TELEMETRY_DATABASE_URL is not configured")
    if not database_url.startswith(("postgresql://", "postgres://", "sqlite://")):
        raise RuntimeError("RFP database URL must use PostgreSQL (SQLite is allowed for tests)")
    return database_url


@lru_cache(maxsize=1)
def get_rfp_engine() -> Engine:
    return create_engine(get_rfp_database_url(), pool_pre_ping=True)


def clear_rfp_engine_cache() -> None:
    if get_rfp_engine.cache_info().currsize:
        get_rfp_engine().dispose()
    get_rfp_engine.cache_clear()


def get_rfp_session() -> Iterator[Session]:
    try:
        session = Session(get_rfp_engine())
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="La persistencia PostgreSQL de RFP no está configurada.",
        ) from exc
    try:
        yield session
    finally:
        session.close()
