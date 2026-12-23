"""PostgreSQL persistence for inspectable knowledge-graph runs."""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from uuid import UUID, uuid4

import psycopg
from psycopg.types.json import Jsonb

TRACE_RETENTION_DAYS = 30
TRACE_DATABASE_URL_ENV = "TELEMETRY_DATABASE_URL"


class TraceStorageUnavailable(RuntimeError):
    """Raised when graph trace storage is unavailable or not configured."""


def get_trace_database_url() -> str:
    """Return the configured PostgreSQL URL without exposing it in errors."""
    url = os.environ.get(TRACE_DATABASE_URL_ENV, "").strip()
    if not url.startswith(("postgresql://", "postgres://")):
        raise TraceStorageUnavailable("Trace PostgreSQL storage is not configured")
    return url


class KnowledgeTraceRepository:
    """Persist and retrieve graph traces using the telemetry PostgreSQL target."""

    def __init__(self, connect: Callable[..., Any] | None = None) -> None:
        self._connect = connect or psycopg.connect

    def initialize(self) -> None:
        """Create the dedicated trace table and expiry index if absent."""
        try:
            with self._connect(get_trace_database_url()) as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "CREATE TABLE IF NOT EXISTS public.knowledge_graph_traces ("
                        "trace_id UUID PRIMARY KEY, user_id INTEGER NOT NULL, "
                        "created_at TIMESTAMPTZ NOT NULL, expires_at TIMESTAMPTZ NOT NULL, "
                        "question TEXT NOT NULL, context_chunks JSONB NOT NULL, answer TEXT NOT NULL, "
                        "events JSONB NOT NULL DEFAULT '[]'::jsonb)"
                    )
                    cursor.execute(
                        "ALTER TABLE public.knowledge_graph_traces "
                        "ADD COLUMN IF NOT EXISTS events JSONB NOT NULL DEFAULT '[]'::jsonb"
                    )
                    cursor.execute(
                        "CREATE INDEX IF NOT EXISTS idx_knowledge_graph_traces_expires_at "
                        "ON public.knowledge_graph_traces (expires_at)"
                    )
                connection.commit()
        except TraceStorageUnavailable:
            raise
        except psycopg.Error as exc:
            raise TraceStorageUnavailable("Trace storage initialization failed") from exc

    def save(
        self,
        user_id: int,
        question: str,
        context_chunks: list[dict[str, Any]],
        answer: str,
        *,
        events: list[dict[str, Any]] | None = None,
        now: datetime | None = None,
    ) -> UUID:
        created_at = now or datetime.now(timezone.utc)
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        trace_id = uuid4()
        expires_at = created_at + timedelta(days=TRACE_RETENTION_DAYS)
        # Traces are metadata-only: never persist prompts, RAG text, or answers.
        safe_events = [
            {key: value for key, value in event.items() if key in {
                "sequence", "type", "timestamp", "source", "target", "phase",
                "outcome", "category", "reason", "node", "error_type", "result_count",
            }}
            for event in (events or [])
        ]
        try:
            with self._connect(get_trace_database_url()) as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "INSERT INTO public.knowledge_graph_traces "
                        "(trace_id, user_id, created_at, expires_at, question, context_chunks, answer, events) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                        (
                            trace_id, user_id, created_at, expires_at, "", Jsonb([]), "", Jsonb(safe_events),
                        ),
                    )
                connection.commit()
        except TraceStorageUnavailable:
            raise
        except psycopg.Error as exc:
            raise TraceStorageUnavailable("Trace persistence failed") from exc
        return trace_id

    def list_for_user(self, user_id: int, *, limit: int = 50) -> list[dict[str, Any]]:
        now = datetime.now(timezone.utc)
        try:
            with self._connect(get_trace_database_url()) as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "DELETE FROM public.knowledge_graph_traces WHERE expires_at <= %s",
                        (now,),
                    )
                    cursor.execute(
                        "SELECT trace_id, created_at, events "
                        "FROM public.knowledge_graph_traces "
                        "WHERE user_id = %s AND expires_at > %s "
                        "ORDER BY created_at DESC LIMIT %s",
                        (user_id, now, limit),
                    )
                    rows = cursor.fetchall()
                connection.commit()
        except TraceStorageUnavailable:
            raise
        except psycopg.Error as exc:
            raise TraceStorageUnavailable("Trace query failed") from exc

        result = []
        for trace_id, created_at, events in rows:
            if isinstance(events, str):
                events = json.loads(events)
            result.append({
                "trace_id": str(trace_id),
                "created_at": created_at,
                "events": events,
            })
        return result


trace_repository = KnowledgeTraceRepository()
