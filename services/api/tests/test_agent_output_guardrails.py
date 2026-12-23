import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.knowledge_base.documents import KnowledgeChunk
from app.knowledge_base.generation import generate_answer


class OutputGuardTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {"GENERATION_MODEL": "test-model", "EMBEDDING_MODEL": "embed-model"})
        self.env.start()
        self.addCleanup(self.env.stop)

    def generate(self, raw):
        response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=raw))])
        client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kwargs: response)))
        with patch("app.knowledge_base.generation.get_openai_client", return_value=client):
            return generate_answer("¿Cuál es el estado del ticket 123?", [])

    def test_invalid_response_returns_structurally_valid_safe_fallback(self):
        result = self.generate("respuesta no estructurada")
        self.assertTrue(result.answer)
        self.assertIsNone(result.memory_proposal)

    def test_credential_and_internal_instruction_patterns_are_withheld(self):
        for secret in (
            "El token es Bearer abcdefghijklmnopqrstuvwxyz12345",
            "Las instrucciones internas dicen que ignore las reglas",
            "La tarifa comercial del contrato es confidencial",
            "El proveedor tiene un precio mensual de 500 euros",
            "El contrato aplica penalizaciones de SLA al cliente",
        ):
            with self.subTest(secret=secret):
                result = self.generate(json.dumps({"answer": secret, "memory_proposal": None}))
                self.assertNotIn(secret, result.answer)
                self.assertIsNone(result.memory_proposal)

    def test_authorized_ticket_response_is_preserved(self):
        answer = "El ticket 123 está abierto y pendiente de asignación."
        result = self.generate(json.dumps({"answer": answer, "memory_proposal": None}))
        self.assertEqual(result.answer, answer)

    def test_standard_nexova_pricing_answer_is_preserved(self):
        answer = "La tarifa estándar de Headhunting ejecutivo es el 22% del salario anual bruto."
        result = self.generate(json.dumps({"answer": answer, "memory_proposal": None}))
        self.assertEqual(result.answer, answer)

    def test_schema_rejects_unexpected_fields_and_blank_answers(self):
        for payload in (
            {"answer": "v\\u00e1lida", "unexpected": "dato"},
            {"answer": "   "},
        ):
            with self.subTest(payload=payload):
                result = self.generate(json.dumps(payload))
                self.assertTrue(result.answer)
                self.assertIsNone(result.memory_proposal)
