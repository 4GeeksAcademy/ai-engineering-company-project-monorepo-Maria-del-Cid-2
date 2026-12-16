"""Isolated PostgreSQL integration tests for the support agent memory flow.

Run against the disposable ``postgres-integration`` compose service by setting
``AGENT_MEMORY_TEST_DATABASE_URL``. The guard below deliberately rejects every
database except the repository's local, tmpfs-backed ``test_job_runner`` DB.
"""

from __future__ import annotations

import os
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import unquote, urlparse
from uuid import UUID

import psycopg

from app.knowledge_base import memory_repository as memory_repository_module
from app.knowledge_base import router as knowledge_router
from app.knowledge_base.memory_repository import (
    AgentMemoryStore,
    MemoryProposalRepository,
    AUDIT_RETENTION_DAYS,
    PENDING_TTL_DAYS,
    PendingMemoryProposalConflict,
    SecondConfirmationRequired,
)
from app.knowledge_base.schemas import KnowledgeQueryRequest, KnowledgeQueryResponse, MemoryProposal


def _test_database_url() -> str:
    value = os.environ.get("AGENT_MEMORY_TEST_DATABASE_URL", "").strip()
    if not value:
        raise unittest.SkipTest("set AGENT_MEMORY_TEST_DATABASE_URL to run isolated memory tests")
    parsed = urlparse(value)
    allowed_hosts = {"localhost", "127.0.0.1", "postgres-integration", "host.docker.internal"}
    if (
        parsed.scheme not in {"postgres", "postgresql"}
        or parsed.hostname not in allowed_hosts
        or parsed.path.lstrip("/") != "test_job_runner"
        or unquote(parsed.username or "") != "phase3_test"
    ):
        raise RuntimeError(
            "Memory integration tests only run on the isolated test_job_runner database "
            "with the phase3_test user."
        )
    return value


class AgentMemoryRepositoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.database_url = _test_database_url()
        cls.database_url_patch = patch.object(
            memory_repository_module, "_database_url", return_value=cls.database_url
        )
        cls.database_url_patch.start()
        cls.memory_store = AgentMemoryStore()
        cls.repository = MemoryProposalRepository(memory_store=cls.memory_store)
        cls.repository.initialize()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.database_url_patch.stop()

    def setUp(self) -> None:
        self.proposal_ids: list[UUID] = []

    def tearDown(self) -> None:
        if not self.proposal_ids:
            return
        with psycopg.connect(self.database_url) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "DELETE FROM public.agent_memory_items WHERE source_proposal_id = ANY(%s)",
                    (self.proposal_ids,),
                )
                cursor.execute(
                    "DELETE FROM public.agent_memory_proposals WHERE proposal_id = ANY(%s)",
                    (self.proposal_ids,),
                )

    def _propose(self, user_id: int = 101, *, now: datetime | None = None) -> UUID:
        proposed = self.repository.propose(
            user_id,
            "Los tickets de nómina retail ahora tienen SLA de 24 horas.",
            MemoryProposal(
                kind="procedure_correction",
                content="Los tickets de nómina retail se resuelven en 24 horas.",
                reason="Corrección reutilizable del SLA de soporte.",
            ),
            now=now or datetime.now(timezone.utc),
        )
        proposal_id = UUID(proposed["proposal_id"])
        self.proposal_ids.append(proposal_id)
        return proposal_id

    def _audit_row(self, proposal_id: UUID) -> tuple[object, ...]:
        with psycopg.connect(self.database_url) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT origin_message, decision, proposer_user_id, decision_user_id, "
                    "second_decision_user_id, first_decision, proposed_at, first_decided_at, "
                    "second_resolved_at, resolved_at FROM public.agent_memory_proposals "
                    "WHERE proposal_id=%s",
                    (proposal_id,),
                )
                row = cursor.fetchone()
        self.assertIsNotNone(row)
        return row

    def _audit_exists(self, proposal_id: UUID) -> bool:
        with psycopg.connect(self.database_url) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT EXISTS (SELECT 1 FROM public.agent_memory_proposals WHERE proposal_id=%s)",
                    (proposal_id,),
                )
                return bool(cursor.fetchone()[0])

    def test_approval_requires_a_second_user_and_writes_readable_memory(self) -> None:
        proposal_id = self._propose()

        first = self.repository.resolve(proposal_id, 201, "approved", "Aprobado")
        self.assertEqual(first["decision"], "awaiting_second_confirmation")
        with self.assertRaises(SecondConfirmationRequired):
            self.repository.resolve(proposal_id, 201, "approved", "Confirmo")

        final = self.repository.resolve(proposal_id, 202, "approved", "Confirmación independiente")
        self.assertEqual(final["decision"], "approved")
        memory = self.memory_store.read_relevant("SLA de nómina retail", limit=5)
        self.assertEqual(len(memory), 1)
        self.assertIn("24 horas", memory[0]["content"])

        audit = self._audit_row(proposal_id)
        self.assertEqual(audit[0], "Los tickets de nómina retail ahora tienen SLA de 24 horas.")
        self.assertEqual(audit[1:6], ("approved", 101, 201, 202, "approved"))
        self.assertIsNotNone(audit[6])
        self.assertIsNotNone(audit[7])
        self.assertIsNotNone(audit[8])

    def test_rejection_is_audited_without_creating_active_memory(self) -> None:
        proposal_id = self._propose()
        self.repository.resolve(proposal_id, 203, "rejected", "No aplicar como regla general")

        audit = self._audit_row(proposal_id)
        self.assertEqual(audit[1], "rejected")
        self.assertEqual(audit[3], 203)
        with psycopg.connect(self.database_url) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT COUNT(*) FROM public.agent_memory_items WHERE source_proposal_id=%s",
                    (proposal_id,),
                )
                self.assertEqual(cursor.fetchone()[0], 0)

    def test_rejected_audit_is_removed_after_180_days(self) -> None:
        resolved_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        proposal_id = self._propose(now=resolved_at)
        self.repository.resolve(
            proposal_id, 203, "rejected", "No aplicar como regla general", now=resolved_at
        )

        self.repository.cleanup_audit(now=resolved_at + timedelta(days=AUDIT_RETENTION_DAYS - 1))
        self.assertTrue(self._audit_exists(proposal_id))
        self.repository.cleanup_audit(now=resolved_at + timedelta(days=AUDIT_RETENTION_DAYS))
        self.assertFalse(self._audit_exists(proposal_id))

    def test_approved_audit_survives_active_memory_and_180_days_after_expiry(self) -> None:
        approved_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        proposal_id = self._propose(now=approved_at)
        self.repository.resolve(proposal_id, 201, "approved", "Aprobado", now=approved_at)
        self.repository.resolve(proposal_id, 202, "approved", "Confirmado", now=approved_at)

        self.repository.cleanup_audit(now=approved_at + timedelta(days=179))
        self.assertTrue(self._audit_exists(proposal_id))
        with psycopg.connect(self.database_url) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT COUNT(*) FROM public.agent_memory_items WHERE source_proposal_id=%s",
                    (proposal_id,),
                )
                self.assertEqual(cursor.fetchone()[0], 1)

        memory_expiry = approved_at + timedelta(days=180)
        self.repository.cleanup_audit(now=memory_expiry)
        self.assertTrue(self._audit_exists(proposal_id))
        with psycopg.connect(self.database_url) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT COUNT(*) FROM public.agent_memory_items WHERE source_proposal_id=%s",
                    (proposal_id,),
                )
                self.assertEqual(cursor.fetchone()[0], 0)

        self.repository.cleanup_audit(now=memory_expiry + timedelta(days=AUDIT_RETENTION_DAYS - 1))
        self.assertTrue(self._audit_exists(proposal_id))
        self.repository.cleanup_audit(now=memory_expiry + timedelta(days=AUDIT_RETENTION_DAYS))
        self.assertFalse(self._audit_exists(proposal_id))

    def test_only_one_open_proposal_and_ambiguous_followup_is_discarded(self) -> None:
        proposal_id = self._propose()
        with self.assertRaises(PendingMemoryProposalConflict):
            self._propose(user_id=102)

        result = self.repository.resolve(
            proposal_id, 204, "discarded_ambiguous", "El usuario cambió de tema sin decidir"
        )
        self.assertEqual(result["decision"], "discarded_ambiguous")
        self.assertIsNone(self.repository.get_pending())
        self.assertEqual(self._audit_row(proposal_id)[1], "discarded_ambiguous")

    def test_ambiguous_message_can_close_second_confirmation_from_same_user(self) -> None:
        proposal_id = self._propose()
        self.repository.resolve(proposal_id, 207, "approved", "Aprobación inicial")

        result = self.repository.resolve(
            proposal_id, 207, "discarded_ambiguous", "Cambio de tema sin confirmar"
        )

        self.assertEqual(result["decision"], "discarded_ambiguous")
        self.assertIsNone(self.repository.get_pending())
        self.assertEqual(self._audit_row(proposal_id)[1], "discarded_ambiguous")
        with psycopg.connect(self.database_url) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT COUNT(*) FROM public.agent_memory_items WHERE source_proposal_id=%s",
                    (proposal_id,),
                )
                self.assertEqual(cursor.fetchone()[0], 0)

    def test_silence_expires_proposal_after_seven_days_and_keeps_audit(self) -> None:
        proposed_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        proposal_id = self._propose(now=proposed_at)

        pending = self.repository.get_pending(
            now=proposed_at + timedelta(days=PENDING_TTL_DAYS - 1)
        )
        self.assertIsNotNone(pending)
        self.assertEqual(pending["proposal_id"], str(proposal_id))

        pending_after_deadline = self.repository.get_pending(
            now=proposed_at + timedelta(days=PENDING_TTL_DAYS)
        )
        self.assertIsNone(pending_after_deadline)
        audit = self._audit_row(proposal_id)
        self.assertEqual(audit[1], "expired")
        self.assertEqual(audit[9], proposed_at + timedelta(days=PENDING_TTL_DAYS))

    def test_edited_content_is_what_the_second_user_approves_and_memory_stores(self) -> None:
        proposal_id = self._propose()
        edited_content = "Los tickets de nómina retail deben escalarse en 24 horas."
        first = self.repository.resolve(
            proposal_id, 205, "edited", "Ajusto el criterio", decided_content=edited_content
        )
        self.assertEqual(first["decision"], "awaiting_second_confirmation")
        self.repository.resolve(proposal_id, 206, "approved", "Confirmo la edición")

        memory = self.memory_store.read_relevant("escalación de nómina retail", limit=5)
        self.assertEqual([item["content"] for item in memory], [edited_content])
        audit = self._audit_row(proposal_id)
        self.assertEqual(audit[1], "approved")
        with psycopg.connect(self.database_url) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT decided_content FROM public.agent_memory_proposals WHERE proposal_id=%s",
                    (proposal_id,),
                )
                self.assertEqual(cursor.fetchone()[0], edited_content)


class AmbiguousMemoryFollowupTests(unittest.IsolatedAsyncioTestCase):
    async def test_normal_question_discards_pending_proposal_then_continues(self) -> None:
        events: list[str] = []
        pending = {
            "proposal_id": "be18268c-a334-4954-a3b1-b63ec669a1f3",
            "decision": "awaiting_second_confirmation",
            "first_decision_user_id": 77,
        }

        def get_pending() -> dict[str, object]:
            events.append("read_pending")
            return pending

        def resolve(proposal_id: UUID, user_id: int, decision: str, message: str) -> None:
            self.assertEqual(str(proposal_id), pending["proposal_id"])
            self.assertEqual(user_id, 77)
            self.assertEqual(decision, "discarded_ambiguous")
            self.assertEqual(message, "¿Qué estado tiene el ticket 42?")
            events.append("discard_ambiguous")

        async def answer(question: str, *, user_id: int) -> KnowledgeQueryResponse:
            self.assertEqual(question, "¿Qué estado tiene el ticket 42?")
            self.assertEqual(user_id, 77)
            events.append("answer_question")
            return KnowledgeQueryResponse(answer="El ticket está en seguimiento.")

        with (
            patch.object(knowledge_router.memory_proposal_repository, "get_pending", side_effect=get_pending),
            patch.object(knowledge_router.memory_proposal_repository, "resolve", side_effect=resolve),
            patch.object(knowledge_router, "aquery_with_proposal", side_effect=answer),
        ):
            response = await knowledge_router.post_knowledge_query(
                KnowledgeQueryRequest(question="¿Qué estado tiene el ticket 42?"),
                current_user=SimpleNamespace(id=77),
            )

        self.assertEqual(events, ["read_pending", "discard_ambiguous", "answer_question"])
        self.assertEqual(response.answer, "El ticket está en seguimiento.")
        self.assertIn("descartó", response.memory_decision_notice)


if __name__ == "__main__":
    unittest.main()
