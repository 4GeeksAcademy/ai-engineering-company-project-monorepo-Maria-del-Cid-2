"""Auditable pending memory proposals in PostgreSQL, separate from RAG."""

from __future__ import annotations

import os
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from uuid import UUID, uuid4

import psycopg

PENDING_TTL_DAYS = 7
DATABASE_URL_ENV = "TELEMETRY_DATABASE_URL"


class MemoryStorageUnavailable(RuntimeError):
    """Raised when the dedicated memory proposal store cannot be used."""


class PendingMemoryProposalConflict(RuntimeError):
    """Raised when another proposal already occupies the pending slot."""


class MemoryProposalNotFound(RuntimeError):
    """Raised when a decision targets a proposal that is no longer pending."""


class SecondConfirmationRequired(RuntimeError):
    """Raised when the first approver attempts to confirm their own proposal."""


def _database_url() -> str:
    url = os.environ.get(DATABASE_URL_ENV, "").strip()
    if not url.startswith(("postgresql://", "postgres://")):
        raise MemoryStorageUnavailable("Memory PostgreSQL storage is not configured")
    return url


class MemoryProposalRepository:
    """Store proposals and decisions in an append-audited, dedicated table."""

    def __init__(self, connect: Callable[..., Any] | None = None) -> None:
        self._connect = connect or psycopg.connect
        self._init_lock = threading.Lock()
        self._ready = False

    def initialize(self) -> None:
        with self._init_lock:
            if self._ready:
                return
            self._initialize_once()
            self._ready = True

    def _initialize_once(self) -> None:
        try:
            with self._connect(_database_url()) as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "CREATE TABLE IF NOT EXISTS public.agent_memory_proposals ("
                        "proposal_id UUID PRIMARY KEY, proposer_user_id INTEGER NOT NULL, "
                        "decision_user_id INTEGER, second_decision_user_id INTEGER, "
                        "proposed_at TIMESTAMPTZ NOT NULL, first_decided_at TIMESTAMPTZ, "
                        "second_resolved_at TIMESTAMPTZ, expires_at TIMESTAMPTZ NOT NULL, resolved_at TIMESTAMPTZ, "
                        "origin_message TEXT NOT NULL, kind TEXT NOT NULL, "
                        "proposed_content TEXT NOT NULL, reason TEXT NOT NULL, "
                        "customer_name TEXT, decision TEXT NOT NULL DEFAULT 'pending', "
                        "first_decision TEXT, decided_content TEXT, decision_message TEXT, "
                        "second_decision_message TEXT)"
                    )
                    cursor.execute(
                        "ALTER TABLE public.agent_memory_proposals "
                        "ADD COLUMN IF NOT EXISTS second_decision_user_id INTEGER, "
                        "ADD COLUMN IF NOT EXISTS first_decided_at TIMESTAMPTZ, "
                        "ADD COLUMN IF NOT EXISTS second_resolved_at TIMESTAMPTZ, "
                        "ADD COLUMN IF NOT EXISTS second_decision_message TEXT, "
                        "ADD COLUMN IF NOT EXISTS first_decision TEXT"
                    )
                    cursor.execute(
                        "CREATE UNIQUE INDEX IF NOT EXISTS idx_agent_memory_one_open_proposal "
                        "ON public.agent_memory_proposals ((1)) "
                        "WHERE decision IN ('pending','awaiting_second_confirmation')"
                    )
                    cursor.execute(
                        "CREATE INDEX IF NOT EXISTS idx_agent_memory_proposals_expiry "
                        "ON public.agent_memory_proposals (expires_at) "
                        "WHERE decision IN ('pending','awaiting_second_confirmation')"
                    )
                connection.commit()
        except MemoryStorageUnavailable:
            raise
        except psycopg.Error as exc:
            raise MemoryStorageUnavailable("Memory proposal storage initialization failed") from exc

    def get_pending(self, *, now: datetime | None = None) -> dict[str, Any] | None:
        self.initialize()
        current = now or datetime.now(timezone.utc)
        try:
            with self._connect(_database_url()) as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE public.agent_memory_proposals SET decision='expired', resolved_at=%s "
                        "WHERE decision IN ('pending','awaiting_second_confirmation') AND expires_at <= %s",
                        (current, current),
                    )
                    cursor.execute(
                        "SELECT proposal_id, proposer_user_id, proposed_at, origin_message, kind, "
                        "COALESCE(decided_content, proposed_content), reason, customer_name, expires_at, decision, decision_user_id "
                        "FROM public.agent_memory_proposals "
                        "WHERE decision IN ('pending','awaiting_second_confirmation') LIMIT 1"
                    )
                    row = cursor.fetchone()
                connection.commit()
        except MemoryStorageUnavailable:
            raise
        except psycopg.Error as exc:
            raise MemoryStorageUnavailable("Memory proposal query failed") from exc
        if row is None:
            return None
        keys = (
            "proposal_id", "proposer_user_id", "proposed_at", "origin_message", "kind",
            "content", "reason", "customer_name", "expires_at",
            "decision", "first_decision_user_id",
        )
        result = dict(zip(keys, row, strict=True))
        result["proposal_id"] = str(result["proposal_id"])
        return result

    def propose(self, user_id: int, origin_message: str, proposal: Any, *, now: datetime | None = None) -> dict[str, Any]:
        self.initialize()
        current = now or datetime.now(timezone.utc)
        proposal_id = uuid4()
        try:
            with self._connect(_database_url()) as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE public.agent_memory_proposals SET decision='expired', resolved_at=%s "
                        "WHERE decision IN ('pending','awaiting_second_confirmation') AND expires_at <= %s",
                        (current, current),
                    )
                    cursor.execute(
                        "INSERT INTO public.agent_memory_proposals "
                        "(proposal_id, proposer_user_id, proposed_at, expires_at, origin_message, "
                        "kind, proposed_content, reason, customer_name) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                        (proposal_id, user_id, current, current + timedelta(days=PENDING_TTL_DAYS),
                         origin_message, proposal.kind, proposal.content, proposal.reason, proposal.customer_name),
                    )
                connection.commit()
        except psycopg.errors.UniqueViolation as exc:
            raise PendingMemoryProposalConflict from exc
        except MemoryStorageUnavailable:
            raise
        except psycopg.Error as exc:
            raise MemoryStorageUnavailable("Memory proposal could not be saved") from exc
        return {"proposal_id": str(proposal_id), **proposal.model_dump(exclude={"proposal_id"})}

    def resolve(
        self, proposal_id: UUID, user_id: int, decision: str, decision_message: str,
        decided_content: str | None = None, *, now: datetime | None = None,
    ) -> dict[str, Any]:
        self.initialize()
        current = now or datetime.now(timezone.utc)
        final_decision = decision
        resolved_at: datetime | None = current
        try:
            with self._connect(_database_url()) as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT proposal_id, decision, expires_at, decision_user_id FROM public.agent_memory_proposals "
                        "WHERE proposal_id=%s FOR UPDATE",
                        (proposal_id,),
                    )
                    row = cursor.fetchone()
                    if row is None or row[1] not in {"pending", "awaiting_second_confirmation"}:
                        raise MemoryProposalNotFound
                    if row[2] <= current:
                        cursor.execute(
                            "UPDATE public.agent_memory_proposals SET decision='expired', resolved_at=%s "
                            "WHERE proposal_id=%s", (current, proposal_id),
                        )
                        connection.commit()
                        raise MemoryProposalNotFound
                    if row[1] == "awaiting_second_confirmation":
                        if user_id == row[3]:
                            raise SecondConfirmationRequired
                        if decision not in {"approved", "rejected", "discarded_ambiguous"}:
                            raise MemoryProposalNotFound
                        cursor.execute(
                            "UPDATE public.agent_memory_proposals SET decision=%s, "
                            "second_decision_user_id=%s, second_resolved_at=%s, resolved_at=%s, "
                            "second_decision_message=%s WHERE proposal_id=%s",
                            (decision, user_id, current, current, decision_message, proposal_id),
                        )
                        final_decision = decision
                    elif decision in {"approved", "edited"}:
                        cursor.execute(
                            "UPDATE public.agent_memory_proposals SET decision='awaiting_second_confirmation', "
                        "decision_user_id=%s, first_decision=%s, first_decided_at=%s, decided_content=%s, "
                            "decision_message=%s WHERE proposal_id=%s",
                            (user_id, decision, current, decided_content, decision_message, proposal_id),
                        )
                        final_decision = "awaiting_second_confirmation"
                        resolved_at = None
                    else:
                        cursor.execute(
                            "UPDATE public.agent_memory_proposals SET decision=%s, decision_user_id=%s, "
                            "resolved_at=%s, decision_message=%s WHERE proposal_id=%s",
                            (decision, user_id, current, decision_message, proposal_id),
                        )
                connection.commit()
        except (MemoryProposalNotFound, MemoryStorageUnavailable):
            raise
        except psycopg.Error as exc:
            raise MemoryStorageUnavailable("Memory proposal decision could not be saved") from exc
        return {
            "proposal_id": str(proposal_id),
            "decision": final_decision,
            "resolved_at": resolved_at,
        }


memory_proposal_repository = MemoryProposalRepository()
