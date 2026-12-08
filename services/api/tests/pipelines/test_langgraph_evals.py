"""Offline acceptance evaluations using curated source-grounded examples."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from pydantic import SecretStr

from app.knowledge_base.documents import KnowledgeChunk
from app.knowledge_base.pipeline import aquery, knowledge_graph
from app.knowledge_base.tool_contracts import LookupFailure, ProductBySku, StockFound, TicketLookup


class KnowledgeGraphEvaluationTests(unittest.TestCase):
    @patch("app.knowledge_base.pipeline.generate_answer")
    @patch("app.knowledge_base.pipeline.retrieve")
    def test_sla_answer_is_grounded_in_existing_policy_chunk(
        self, retrieve_mock, generate_mock
    ) -> None:
        expected_context = KnowledgeChunk(
            "sla-1",
            "nexova-hiring-process-sla.es.md",
            "Executive profile",
            "Perfil ejecutivo: 8 semanas promedio, terna de 3 candidatos. No es garantía contractual estricta salvo contrato explícito.",
        )
        retrieve_mock.return_value = [expected_context]
        expected_answer = (
            "El promedio es de 8 semanas para una terna de 3; no es garantía contractual salvo que el contrato lo indique."
        )
        generate_mock.side_effect = lambda question, chunks: (
            expected_answer if expected_context in chunks else "No hay contexto"
        )

        result = knowledge_graph.invoke({"question": "¿Cuál es el plazo para un perfil ejecutivo?"})

        self.assertEqual(result["answer"], expected_answer)
        generate_mock.assert_called_once_with(
            "¿Cuál es el plazo para un perfil ejecutivo?", [expected_context]
        )
        self.assertIn("8 semanas", result["answer"])
        self.assertIn("3", result["answer"])
        self.assertIn("nexova-hiring-process-sla.es.md", result["context_chunks"][0].source_document)

    @patch("app.knowledge_base.pipeline.generate_answer", return_value="Respuesta basada en contexto")
    @patch("app.knowledge_base.pipeline.retrieve", return_value=[])
    def test_empty_retrieval_still_passes_empty_context_to_generator(
        self, retrieve_mock, generate_mock
    ) -> None:
        result = knowledge_graph.invoke({"question": "¿Pregunta sin contexto?"})

        self.assertEqual(result["answer"], "Respuesta basada en contexto")
        generate_mock.assert_called_once_with("¿Pregunta sin contexto?", [])


class SupportRoutingTests(unittest.IsolatedAsyncioTestCase):
    async def test_policy_about_incidents_reads_only_documents(self) -> None:
        question = "¿Cuál es la política de incidencias?"
        with (
            patch("app.knowledge_base.pipeline.retrieve", return_value=[]) as retrieve,
            patch("app.knowledge_base.pipeline.generate_answer", return_value="Respuesta documental."),
            patch("app.knowledge_base.pipeline.lookup_ticket") as ticket,
            patch("app.knowledge_base.pipeline.lookup_inventory") as inventory,
        ):
            self.assertEqual(await aquery(question), "Respuesta documental.")
            retrieve.assert_called_once_with(question)
            ticket.assert_not_called()
            inventory.assert_not_called()

    async def test_ticket_timeout_continues_to_inventory_without_rag(self) -> None:
        token = SecretStr("isolated-test-token")
        with (
            patch("app.knowledge_base.traces.trace_repository.save") as save,
            patch("app.knowledge_base.pipeline.retrieve") as retrieve,
            patch("app.knowledge_base.pipeline.lookup_ticket", return_value=LookupFailure(outcome="timeout")) as ticket,
            patch("app.knowledge_base.pipeline.lookup_inventory", return_value=StockFound(
                asset_id=7, sku="NX-1", name="Teclado", current_stock=0,
            )) as inventory,
        ):
            answer = await aquery("¿En qué estado está el ticket 42 y hay stock del SKU NX-1?", user_id=42, bearer=token)
            ticket.assert_awaited_once_with(TicketLookup(incident_id=42), token=token)
            inventory.assert_awaited_once_with(ProductBySku(sku="NX-1"), token=token)
            retrieve.assert_not_called()
            first, second = answer.splitlines()
            self.assertIn("no respondió a tiempo", first)
            self.assertIn("stock actual de 0 unidades", second)
            events = save.call_args.kwargs["events"]
            self.assertEqual([e["sequence"] for e in events], list(range(1, len(events) + 1)))
            self.assertEqual(
                [(e["source"], e.get("outcome")) for e in events if e["type"] == "source"],
                [("ticket", None), ("ticket", "timeout"), ("inventory", None), ("inventory", "found")],
            )
            self.assertEqual(
                [(e["source"], e["target"]) for e in events if e["type"] == "transition"],
                [("__start__", "route"), ("route", "ticket"), ("ticket", "recover"),
                 ("recover", "inventory"), ("inventory", "compose"), ("compose", "__end__")],
            )
            self.assertEqual(events[-1]["outcome"], "partial")
            for private_value in (token.get_secret_value(), "NX-1", "Teclado"):
                self.assertNotIn(private_value, str(events))


if __name__ == "__main__":
    unittest.main()
