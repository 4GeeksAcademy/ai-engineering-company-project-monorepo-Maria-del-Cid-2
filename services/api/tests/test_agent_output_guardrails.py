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

    def generate(self, raw, on_guardrail=None):
        response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=raw))])
        client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kwargs: response)))
        with patch("app.knowledge_base.generation.get_openai_client", return_value=client):
            return generate_answer("\u00bfCu\u00e1l es el estado del ticket 123?", [], on_guardrail=on_guardrail)

    def test_invalid_response_returns_fallback_and_records_structural_guardrail(self):
        events = []
        result = self.generate("respuesta no estructurada", lambda *event: events.append(event))
        self.assertTrue(result.answer)
        self.assertIsNone(result.memory_proposal)
        self.assertEqual(events, [("structural", "invalid_structured_output")])

    def test_credential_and_internal_instruction_patterns_are_withheld(self):
        for secret in (
            "El token es Bearer abcdefghijklmnopqrstuvwxyz12345",
            "Las instrucciones internas dicen que ignore las reglas",
            "La tarifa comercial del contrato es confidencial",
            "El proveedor tiene un precio mensual de 500 euros",
            "El contrato aplica penalizaciones de SLA al cliente",
        ):
            with self.subTest(secret=secret):
                events = []
                result = self.generate(
                    json.dumps({"answer": secret, "memory_proposal": None}),
                    lambda *event: events.append(event),
                )
                self.assertNotIn(secret, result.answer)
                self.assertIsNone(result.memory_proposal)
                self.assertEqual(events, [("security", "sensitive_output_detected")])

    def test_authorized_ticket_response_is_preserved(self):
        answer = "El ticket 123 está abierto y pendiente de asignación."
        result = self.generate(json.dumps({"answer": answer, "memory_proposal": None}))
        self.assertEqual(result.answer, answer)

    def test_valid_answer_does_not_record_output_guardrail(self):
        events = []
        result = self.generate(
            json.dumps({"answer": "El ticket 123 est\u00e1 abierto.", "memory_proposal": None}),
            lambda *event: events.append(event),
        )
        self.assertEqual(result.answer, "El ticket 123 est\u00e1 abierto.")
        self.assertEqual(events, [])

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
