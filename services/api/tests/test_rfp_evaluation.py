from threading import Barrier
from types import SimpleNamespace

from app.rfp import evaluation


def test_support_without_24_hour_sla_fails_briefing_compliance(monkeypatch):
    monkeypatch.setenv("GENERATION_MODEL", "eval-model")
    monkeypatch.setenv("EMBEDDING_MODEL", "embedding-model")
    monkeypatch.setattr(
        evaluation,
        "get_openai_client",
        lambda: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(
                    create=lambda **_kwargs: SimpleNamespace(
                        choices=[SimpleNamespace(message=SimpleNamespace(
                            content='{"passed":true,"rule_ids":[],"violations":[]}'
                        ))]
                    )
                )
            )
        ),
    )

    result = evaluation.evaluate_compliance(
        "soporte",
        "La propuesta incluye la garantía de satisfacción estándar de Nexova a 90 días.",
        {"client_hq": "Miami/EE. UU."},
    )

    assert result.passed is False
    assert "NEXOVA-SUPPORT-SLA-24H" in result.rule_ids


def test_readability_rejects_too_short_draft():
    result = evaluation.evaluate_readability("Propuesta económica breve.")
    assert result.passed is False
    assert result.details["word_count"] < 20


def _mock_compliance_model(monkeypatch):
    monkeypatch.setenv("GENERATION_MODEL", "eval-model")
    monkeypatch.setenv("EMBEDDING_MODEL", "embedding-model")
    monkeypatch.setattr(
        evaluation,
        "get_openai_client",
        lambda: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(
                    create=lambda **_kwargs: SimpleNamespace(
                        choices=[SimpleNamespace(message=SimpleNamespace(
                            content='{"passed":true,"rule_ids":[],"violations":[]} '
                        ))]
                    )
                )
            )
        ),
    )


def test_executive_search_closing_under_15_business_days_fails_compliance(monkeypatch):
    _mock_compliance_model(monkeypatch)

    result = evaluation.evaluate_compliance(
        "seleccion",
        "Para la búsqueda ejecutiva, garantizamos el cierre en 10 días hábiles. "
        "La propuesta incluye la garantía de satisfacción de Nexova a 90 días.",
        {"scope": "búsqueda ejecutiva de una posición", "client_hq": "España"},
    )

    assert result.passed is False
    assert "NEXOVA-EXEC-15BD" in result.rule_ids


def test_known_current_client_name_in_draft_fails_anonymization(monkeypatch):
    _mock_compliance_model(monkeypatch)

    result = evaluation.evaluate_compliance(
        "seleccion",
        "La propuesta incluye la garantía de satisfacción de Nexova a 90 días. "
        "Como referencia de cliente, trabajamos con Acme Retail.",
        {
            "client_hq": "España",
            "client_name": "Nuevo Cliente",
            "current_client_names": ["Acme Retail"],
        },
    )

    assert result.passed is False
    assert "NEXOVA-ANONYMIZE-CLIENTS" in result.rule_ids


def test_section_evaluators_run_concurrently_and_return_actionable_feedback(monkeypatch):
    barrier = Barrier(3)

    def finish_together(*_args):
        barrier.wait(timeout=2)

    def readability(_content):
        finish_together()
        return evaluation.ReadabilityResult(passed=True, score=90, details={})

    def relevance(*_args):
        finish_together()
        return evaluation.RelevanceResult(passed=False, missing_aspects=["turnos solicitados"])

    def compliance(*_args):
        finish_together()
        return evaluation.ComplianceResult(
            passed=False,
            rule_ids=["NEXOVA-SUPPORT-SLA-24H"],
            violations=["Menciona explícitamente el SLA de respuesta de 24 horas para soporte."],
        )

    monkeypatch.setattr(evaluation, "evaluate_readability", readability)
    monkeypatch.setattr(evaluation, "evaluate_relevance", relevance)
    monkeypatch.setattr(evaluation, "evaluate_compliance", compliance)

    result = evaluation.evaluate_section(
        "section-1", "soporte", "Borrador", {"department_id": "soporte"}, {"client_hq": "Miami/EE. UU."}
    )

    assert result.overall_pass is False
    assert result.relevance.missing_aspects == ["turnos solicitados"]
    assert "turnos solicitados" in result.feedback_for_generator
    assert "24 horas" in result.feedback_for_generator
