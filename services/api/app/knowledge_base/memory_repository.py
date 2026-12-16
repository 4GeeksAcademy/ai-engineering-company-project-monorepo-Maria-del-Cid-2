"""Auditable pending memory proposals in PostgreSQL, separate from RAG."""

from __future__ import annotations

import os
import hashlib
import re
import threading
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from uuid import UUID, uuid4

import psycopg

PENDING_TTL_DAYS = 7
DATABASE_URL_ENV = "TELEMETRY_DATABASE_URL"
ACTIVE_MEMORY_LIMIT = 200
PROCEDURE_MEMORY_TTL_DAYS = 180
OTHER_MEMORY_TTL_DAYS = 90
AUDIT_RETENTION_DAYS = 180
_MEMORY_STOPWORDS = {
    "para", "como", "cuando", "donde", "desde", "esta", "este", "esto",
    "tiene", "tienen", "debe", "deben", "debo", "puede", "pueden", "que",
    "por", "con", "una", "uno", "unos", "unas", "del", "las", "los", "el",
    "la", "y", "o", "en", "a", "al", "se", "su", "sus", "mi", "mis",
    "un", "es", "son", "ser", "fue", "era", "hay", "sobre", "entre",
    "ticket", "tickets", "incidente", "incidentes", "incidencia", "incidencias",
    "cliente", "clientes", "soporte", "helpdesk",
}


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


def _normalise(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _memory_tokens(value: str) -> set[str]:
    return {
        token for token in re.findall(r"[a-z0-9]+", _normalise(value))
        if len(token) > 2 and token not in _MEMORY_STOPWORDS
    }


class AgentMemoryStore:
    """Explicit read/write interface for approved support memories."""

    def __init__(self, connect: Callable[..., Any] | None = None) -> None:
        self._connect = connect or psycopg.connect
        self._init_lock = threading.Lock()
        self._ready = False

    def initialize(self) -> None:
        with self._init_lock:
            if self._ready:
                return
            try:
                with self._connect(_database_url()) as connection:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            "CREATE TABLE IF NOT EXISTS public.agent_memory_items ("
                            "memory_id UUID PRIMARY KEY, memory_key TEXT NOT NULL UNIQUE, "
                            "source_proposal_id UUID NOT NULL, kind TEXT NOT NULL, "
                            "content TEXT NOT NULL, customer_name TEXT, created_at TIMESTAMPTZ NOT NULL, "
                            "last_confirmed_at TIMESTAMPTZ NOT NULL, expires_at TIMESTAMPTZ NOT NULL, "
                            "last_used_at TIMESTAMPTZ, approved_by_user_id INTEGER NOT NULL, "
                            "confirmed_by_user_id INTEGER NOT NULL, "
                            "CHECK (kind IN ('procedure_correction','client_preference','incident_pattern')))"
                        )
                        cursor.execute(
                            "CREATE INDEX IF NOT EXISTS idx_agent_memory_items_expiry "
                            "ON public.agent_memory_items (expires_at)"
                        )
                        cursor.execute(
                            "CREATE INDEX IF NOT EXISTS idx_agent_memory_items_last_used "
                            "ON public.agent_memory_items (last_used_at, last_confirmed_at)"
                        )
                    connection.commit()
                self._ready = True
            except MemoryStorageUnavailable:
                raise
            except psycopg.Error as exc:
                raise MemoryStorageUnavailable("Active memory storage initialization failed") from exc

    def read_relevant(self, question: str, *, limit: int = 5) -> list[dict[str, Any]]:
        """Read a small, lexically relevant set and update its last-use time."""
        self.initialize()
        current = datetime.now(timezone.utc)
        query_terms = _memory_tokens(question)
        try:
            with self._connect(_database_url()) as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "DELETE FROM public.agent_memory_items WHERE expires_at <= %s",
                        (current,),
                    )
                    if not query_terms:
                        connection.commit()
                        memory_proposal_repository.cleanup_audit(now=current)
                        return []
                    cursor.execute(
                        "SELECT memory_id, kind, content, customer_name, expires_at, last_used_at "
                        "FROM public.agent_memory_items WHERE expires_at > %s",
                        (current,),
                    )
                    ranked: list[tuple[float, tuple[Any, ...]]] = []
                    for row in cursor.fetchall():
                        item_terms = _memory_tokens(f"{row[1]} {row[2]} {row[3] or ''}")
                        overlap = query_terms & item_terms
                        if overlap:
                            score = len(overlap) / (len(query_terms) ** 0.5)
                            ranked.append((score, row))
                    ranked.sort(key=lambda item: (
                        item[0],
                        item[1][5] or datetime.min.replace(tzinfo=timezone.utc),
                    ), reverse=True)
                    chosen = ranked[: max(1, min(limit, 10))]
                    result = [
                        {
                            "memory_id": str(row[0]),
                            "kind": row[1],
                            "content": row[2],
                            "customer_name": row[3],
                            "expires_at": row[4],
                            "relevance_score": score,
                        }
                        for score, row in chosen
                    ]
                    for _, row in chosen:
                        cursor.execute(
                            "UPDATE public.agent_memory_items SET last_used_at=%s WHERE memory_id=%s",
                            (current, row[0]),
                        )
                connection.commit()
            memory_proposal_repository.cleanup_audit(now=current)
            return result
        except MemoryStorageUnavailable:
            raise
        except psycopg.Error as exc:
            raise MemoryStorageUnavailable("Active memory query failed") from exc

    def write_approved(
        self,
        cursor: Any,
        *,
        memory_id: UUID | None,
        proposal_id: UUID,
        kind: str,
        content: str,
        customer_name: str | None,
        approved_by_user_id: int,
        confirmed_by_user_id: int,
        now: datetime,
    ) -> UUID:
        """Consolidate a fact only inside the final approval transaction."""
        ttl_days = (
            PROCEDURE_MEMORY_TTL_DAYS
            if kind == "procedure_correction"
            else OTHER_MEMORY_TTL_DAYS
        )
        expires_at = now + timedelta(days=ttl_days)
        normalized_content = " ".join(_normalise(content).split())
        normalized_customer = " ".join(_normalise(customer_name or "").split())
        memory_key = hashlib.sha256(
            f"{kind}|{normalized_customer}|{normalized_content}".encode("utf-8")
        ).hexdigest()

        target_id = None
        if memory_id is not None:
            cursor.execute(
                "SELECT memory_id FROM public.agent_memory_items "
                "WHERE memory_id=%s AND expires_at>%s",
                (memory_id, now),
            )
            target = cursor.fetchone()
            target_id = target[0] if target else None

        if target_id is not None:
            cursor.execute(
                "SELECT memory_id FROM public.agent_memory_items "
                "WHERE memory_key=%s AND memory_id<>%s",
                (memory_key, target_id),
            )
            duplicate = cursor.fetchone()
            if duplicate is not None:
                cursor.execute(
                    "UPDATE public.agent_memory_items SET source_proposal_id=%s, "
                    "last_confirmed_at=%s, expires_at=%s, approved_by_user_id=%s, "
                    "confirmed_by_user_id=%s WHERE memory_id=%s",
                    (proposal_id, now, expires_at, approved_by_user_id, confirmed_by_user_id, duplicate[0]),
                )
                cursor.execute("DELETE FROM public.agent_memory_items WHERE memory_id=%s", (target_id,))
                return duplicate[0]
            cursor.execute(
                "UPDATE public.agent_memory_items SET memory_key=%s, source_proposal_id=%s, "
                "kind=%s, content=%s, customer_name=%s, last_confirmed_at=%s, expires_at=%s, "
                "approved_by_user_id=%s, confirmed_by_user_id=%s WHERE memory_id=%s",
                (
                    memory_key, proposal_id, kind, content, customer_name, now, expires_at,
                    approved_by_user_id, confirmed_by_user_id, target_id,
                ),
            )
            return target_id

        cursor.execute(
            "SELECT memory_id FROM public.agent_memory_items WHERE memory_key=%s",
            (memory_key,),
        )
        duplicate = cursor.fetchone()
        if duplicate is not None:
            cursor.execute(
                "UPDATE public.agent_memory_items SET source_proposal_id=%s, last_confirmed_at=%s, "
                "expires_at=%s, approved_by_user_id=%s, confirmed_by_user_id=%s WHERE memory_id=%s",
                (proposal_id, now, expires_at, approved_by_user_id, confirmed_by_user_id, duplicate[0]),
            )
            return duplicate[0]

        new_memory_id = uuid4()
        cursor.execute(
            "INSERT INTO public.agent_memory_items "
            "(memory_id, memory_key, source_proposal_id, kind, content, customer_name, "
            "created_at, last_confirmed_at, expires_at, approved_by_user_id, confirmed_by_user_id) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                new_memory_id, memory_key, proposal_id, kind, content, customer_name,
                now, now, expires_at, approved_by_user_id, confirmed_by_user_id,
            ),
        )
        cursor.execute("SELECT COUNT(*) FROM public.agent_memory_items")
        excess = max(0, cursor.fetchone()[0] - ACTIVE_MEMORY_LIMIT)
        cursor.execute(
            "SELECT memory_id FROM public.agent_memory_items "
            "ORDER BY last_used_at ASC NULLS FIRST, last_confirmed_at ASC LIMIT %s",
            (excess,),
        )
        evicted = [row[0] for row in cursor.fetchall()]
        if evicted:
            cursor.execute("DELETE FROM public.agent_memory_items WHERE memory_id = ANY(%s)", (evicted,))
        return new_memory_id


agent_memory_store = AgentMemoryStore()


class MemoryProposalRepository:
    """Store proposals and decisions in an append-audited, dedicated table."""

    def __init__(
        self,
        connect: Callable[..., Any] | None = None,
        memory_store: AgentMemoryStore = agent_memory_store,
    ) -> None:
        self._connect = connect or psycopg.connect
        self._memory_store = memory_store
        self._init_lock = threading.Lock()
        self._ready = False

    def initialize(self) -> None:
        with self._init_lock:
            if self._ready:
                return
            self._initialize_once()
            self._ready = True

    def cleanup_audit(self, *, now: datetime | None = None) -> int:
        """Remove old resolved audit rows that no longer back active memory."""
        self.initialize()
        current = now or datetime.now(timezone.utc)
        try:
            with self._connect(_database_url()) as connection:
                with connection.cursor() as cursor:
                    self._cleanup_audit(cursor, current)
                    deleted = cursor.rowcount
                connection.commit()
            return deleted
        except MemoryStorageUnavailable:
            raise
        except psycopg.Error as exc:
            raise MemoryStorageUnavailable("Memory audit cleanup failed") from exc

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
                        "second_decision_message TEXT, replaces_memory_id UUID)"
                    )
                    cursor.execute(
                        "ALTER TABLE public.agent_memory_proposals "
                        "ADD COLUMN IF NOT EXISTS second_decision_user_id INTEGER, "
                        "ADD COLUMN IF NOT EXISTS first_decided_at TIMESTAMPTZ, "
                        "ADD COLUMN IF NOT EXISTS second_resolved_at TIMESTAMPTZ, "
                        "ADD COLUMN IF NOT EXISTS second_decision_message TEXT, "
                        "ADD COLUMN IF NOT EXISTS first_decision TEXT, "
                        "ADD COLUMN IF NOT EXISTS replaces_memory_id UUID, "
                        "ADD COLUMN IF NOT EXISTS audit_retention_started_at TIMESTAMPTZ"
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
                    cursor.execute(
                        "CREATE INDEX IF NOT EXISTS idx_agent_memory_audit_retention "
                        "ON public.agent_memory_proposals (audit_retention_started_at) "
                        "WHERE audit_retention_started_at IS NOT NULL"
                    )
                connection.commit()
            self._memory_store.initialize()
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
                    self._cleanup_audit(cursor, current)
                    cursor.execute(
                        "SELECT proposal_id, proposer_user_id, proposed_at, origin_message, kind, "
                        "COALESCE(decided_content, proposed_content), reason, customer_name, expires_at, "
                        "decision, decision_user_id, replaces_memory_id "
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
            "replaces_memory_id",
        )
        result = dict(zip(keys, row, strict=True))
        result["proposal_id"] = str(result["proposal_id"])
        if result["replaces_memory_id"] is not None:
            result["replaces_memory_id"] = str(result["replaces_memory_id"])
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
                    self._cleanup_audit(cursor, current)
                    cursor.execute(
                        "INSERT INTO public.agent_memory_proposals "
                        "(proposal_id, proposer_user_id, proposed_at, expires_at, origin_message, "
                        "kind, proposed_content, reason, customer_name, replaces_memory_id) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                        (proposal_id, user_id, current, current + timedelta(days=PENDING_TTL_DAYS),
                         origin_message, proposal.kind, proposal.content, proposal.reason,
                         proposal.customer_name, proposal.replaces_memory_id),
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
                        "SELECT proposal_id, decision, expires_at, decision_user_id, proposer_user_id, "
                        "kind, proposed_content, reason, customer_name, decided_content, replaces_memory_id "
                        "FROM public.agent_memory_proposals "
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
                        # A normal chat message is classified as ambiguous by
                        # the caller, not as a second approval/rejection. It
                        # must be able to close the proposal even when it
                        # came from the first approver.
                        if user_id == row[3] and decision != "discarded_ambiguous":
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
                        if decision == "approved":
                            self._memory_store.write_approved(
                                cursor,
                                memory_id=row[10],
                                proposal_id=proposal_id,
                                kind=row[5],
                                content=row[9] or row[6],
                                customer_name=row[8],
                                approved_by_user_id=row[3],
                                confirmed_by_user_id=user_id,
                                now=current,
                            )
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
                    self._cleanup_audit(cursor, current)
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

    @staticmethod
    def _cleanup_audit(cursor: Any, now: datetime) -> None:
        """Prune resolved audits after 180 days, keeping every active source."""
        cutoff = now - timedelta(days=AUDIT_RETENTION_DAYS)
        # Expired items stop being active even if no query has read memory
        # since their expiry. Preserve the exact expiry as the audit clock.
        cursor.execute(
            "UPDATE public.agent_memory_proposals AS proposal "
            "SET audit_retention_started_at=(SELECT MIN(item.expires_at) "
            "FROM public.agent_memory_items AS item "
            "WHERE item.source_proposal_id=proposal.proposal_id AND item.expires_at <= %s) "
            "WHERE proposal.audit_retention_started_at IS NULL "
            "AND proposal.decision='approved' AND proposal.resolved_at IS NOT NULL "
            "AND EXISTS (SELECT 1 FROM public.agent_memory_items AS item "
            "WHERE item.source_proposal_id=proposal.proposal_id AND item.expires_at <= %s) "
            "AND NOT EXISTS (SELECT 1 FROM public.agent_memory_items AS item "
            "WHERE item.source_proposal_id=proposal.proposal_id AND item.expires_at > %s)",
            (now, now, now),
        )
        cursor.execute(
            "DELETE FROM public.agent_memory_items WHERE expires_at <= %s", (now,)
        )
        cursor.execute(
            "UPDATE public.agent_memory_proposals SET audit_retention_started_at=resolved_at "
            "WHERE audit_retention_started_at IS NULL AND resolved_at IS NOT NULL "
            "AND decision NOT IN ('pending','awaiting_second_confirmation','approved')"
        )
        # Approved proposal audits are retained for as long as their memory is
        # active. Start their post-activity retention clock when that link ends.
        cursor.execute(
            "UPDATE public.agent_memory_proposals AS proposal "
            "SET audit_retention_started_at=%s "
            "WHERE proposal.audit_retention_started_at IS NULL "
            "AND proposal.decision='approved' AND proposal.resolved_at IS NOT NULL "
            "AND NOT EXISTS (SELECT 1 FROM public.agent_memory_items AS item "
            "WHERE item.source_proposal_id=proposal.proposal_id)",
            (now,),
        )
        cursor.execute(
            "DELETE FROM public.agent_memory_proposals AS proposal "
            "WHERE proposal.audit_retention_started_at <= %s "
            "AND NOT EXISTS (SELECT 1 FROM public.agent_memory_items AS item "
            "WHERE item.source_proposal_id=proposal.proposal_id)",
            (cutoff,),
        )


memory_proposal_repository = MemoryProposalRepository()
