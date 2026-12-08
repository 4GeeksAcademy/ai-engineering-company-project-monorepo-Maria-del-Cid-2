"""Offline acceptance evaluations using curated source-grounded examples."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from app.knowledge_base.documents import KnowledgeChunk
from app.knowledge_base.pipeline import knowledge_graph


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


if __name__ == "__main__":
    unittest.main()
