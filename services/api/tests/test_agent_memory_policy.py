"""Deterministic safeguards for information that must not enter agent memory."""

import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.knowledge_base.generation import _proposal_is_allowed, generate_answer
from app.knowledge_base.schemas import MemoryProposal


def proposal(
    content: str,
    *,
    reason: str = "Regla operativa reutilizable para soporte.",
    customer_name: str | None = None,
) -> MemoryProposal:
    return MemoryProposal(
        kind="incident_pattern",
        content=content,
        reason=reason,
        customer_name=customer_name,
    )


class AgentMemoryPolicyTests(unittest.TestCase):
    def test_fails_closed_for_lowercase_candidate_names_and_identifiers(self) -> None:
        forbidden = (
            (
                "the candidate ana perez is available on Mondays",
                proposal("The individual schedule is confirmed."),
            ),
            (
                "Remember this detail",
                proposal("The contact address is ana@example.test."),
            ),
            (
                "la candidata carla ruiz received an interview grade of 9",
                proposal("Keep this result for next time."),
            ),
        )
        for question, candidate in forbidden:
            with self.subTest(question=question, content=candidate.content):
                self.assertFalse(_proposal_is_allowed(question, candidate))

    def test_blocks_candidate_personal_records_and_interview_details(self) -> None:
        forbidden = (
            (
                "Recuerda estos datos de la candidata.",
                proposal("La candidata Ana Pérez, DNI 12345678, usa ana@example.test."),
            ),
            (
                "Ana Pérez es candidata en un proceso activo.",
                proposal("El proceso de selección continúa."),
            ),
            (
                "Ana Pérez, candidata al puesto, está disponible los lunes.",
                proposal("El calendario está confirmado."),
            ),
            (
                "Esta regla no es de soporte.",
                proposal("El CV del aspirante y su puntuación fueron revisados."),
            ),
            (
                "Recuerda lo ocurrido en selección.",
                proposal("Notas de entrevista del candidato: obtuvo 9 sobre 10."),
            ),
            (
                "Registra esta propuesta operativa.",
                proposal(
                    "El equipo sigue el procedimiento habitual.",
                    reason="Incluye datos personales de un applicant.",
                ),
            ),
        )
        for question, candidate in forbidden:
            with self.subTest(question=question, content=candidate.content):
                self.assertFalse(_proposal_is_allowed(question, candidate))

    def test_blocks_active_headhunting_salary_negotiations_in_both_languages(self) -> None:
        examples = (
            "La negociación salarial activa de headhunting sigue abierta.",
            "This is an ongoing compensation negotiation for a candidate.",
            "The candidate salary is being negotiated now.",
        )
        for text in examples:
            with self.subTest(text=text):
                self.assertFalse(_proposal_is_allowed(text, proposal(text)))

    def test_allows_reusable_support_patterns_without_candidate_private_data(self) -> None:
        allowed = (
            (
                "Los errores 403 del portal de candidaturas se resuelven renovando la sesión.",
                "Patrón de error repetible en el helpdesk.",
            ),
            (
                "Los tickets de nómina retail deben resolverse en 24 horas.",
                "Corrección general de un SLA de soporte.",
            ),
            (
                "La empresa cliente prefiere recibir confirmaciones por email.",
                "Preferencia recurrente de comunicación.",
            ),
        )
        for content, reason in allowed:
            with self.subTest(content=content):
                self.assertTrue(_proposal_is_allowed("Aplícalo en soporte.", proposal(content, reason=reason)))

    def test_blocks_single_ticket_reference_even_when_only_in_reason(self) -> None:
        candidate = proposal(
            "Los tickets de facturación financiera se enrutan al equipo senior.",
            reason="Esto se observó únicamente en el ticket número 42.",
        )
        self.assertFalse(_proposal_is_allowed("Recuerda esta corrección.", candidate))

    @patch("app.knowledge_base.generation.get_openai_client")
    def test_generation_suppresses_forbidden_proposal_but_keeps_the_answer(self, client_factory) -> None:
        client = client_factory.return_value
        client.chat.completions.create.return_value = SimpleNamespace(choices=[
            SimpleNamespace(message=SimpleNamespace(content=json.dumps({
                "answer": "Entendido.",
                "memory_proposal": {
                    "kind": "incident_pattern",
                    "content": "El CV de la candidata Ana Pérez debe conservarse.",
                    "reason": "Dato solicitado por el usuario.",
                    "customer_name": None,
                    "replaces_memory_id": None,
                },
            }, ensure_ascii=False)))
        ])

        with patch.dict("os.environ", {"GENERATION_MODEL": "test-model", "EMBEDDING_MODEL": "other-model"}):
            result = generate_answer("¿Puedes recordar esta información?", [])

        self.assertEqual(result.answer, "Entendido.")
        self.assertIsNone(result.memory_proposal)


if __name__ == "__main__":
    unittest.main()
