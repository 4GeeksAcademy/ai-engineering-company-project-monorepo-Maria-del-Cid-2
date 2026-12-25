import json
from types import SimpleNamespace

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, Session, create_engine, select

from app.rfp.evaluation import (
    ComplianceResult,
    EvaluationResult,
    ReadabilityResult,
    RelevanceResult,
)
from app.rfp.generation import DepartmentDraft
from app.rfp.models import DepartmentSection, RFPHandoff, RFPMetadata, Ticket
from app.tasks import rfp_drafting


@pytest.fixture
def drafting_db(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    handoff = {
        "ticket_id": "ticket-draft",
        "metadata": {"client_hq": "Espana", "currency": "EUR", "services": ["seleccion"]},
        "workstreams": [{"department_id": "seleccion", "key_aspects": {"roles": "2 roles"}}],
    }
    with Session(engine) as session:
        session.add(Ticket(id="ticket-draft", created_by="42", status="analisis_completo"))
        session.add(RFPMetadata(
            ticket_id="ticket-draft", filename="source.pdf", storage_path="not-read-by-part2.pdf",
            content_type="application/pdf", size_bytes=1, client_hq="Espana",
        ))
        session.add(RFPHandoff(ticket_id="ticket-draft", payload=json.dumps(handoff)))
        session.commit()
    monkeypatch.setattr(rfp_drafting, "get_engine", lambda: engine)
    yield engine
    engine.dispose()


def _evaluation(passed, content_feedback=""):
    return EvaluationResult(
        section_id="1",
        department_id="seleccion",
        readability=ReadabilityResult(passed=True, score=90, details={}),
        relevance=RelevanceResult(passed=True, missing_aspects=[]),
        compliance=ComplianceResult(passed=True, rule_ids=[], violations=[]),
        overall_pass=passed,
        feedback_for_generator=content_feedback,
    )


def test_drafting_consumes_handoff_persists_evaluation_and_is_idempotent(drafting_db, monkeypatch):
    generated = []

    def generator(handoff, *, feedback_for_generator=None):
        generated.append((handoff["ticket_id"], feedback_for_generator))
        return DepartmentDraft(
            department_id="seleccion",
            content="La sección desarrolla los dos roles incluidos en el alcance. El precio se confirmará con ventas.",
            open_questions=["¿Cuál es el presupuesto de referencia?"],
            knowledge_context_used=[],
        )

    monkeypatch.setitem(rfp_drafting._GENERATORS, "seleccion", generator)
    monkeypatch.setattr(rfp_drafting, "evaluate_section", lambda *_args: _evaluation(True))

    result = rfp_drafting.draft_rfp_task.run("ticket-draft")
    repeated = rfp_drafting.draft_rfp_task.run("ticket-draft")

    assert result["status"] == "borrador_listo"
    assert repeated["skipped"] == "already_claimed_or_complete"
    assert len(generated) == 1
    with Session(drafting_db) as session:
        ticket = session.get(Ticket, "ticket-draft")
        section = session.exec(
            select(DepartmentSection).where(
                DepartmentSection.ticket_id == "ticket-draft"
            )
        ).one()
        handoff = session.get(RFPHandoff, "ticket-draft")
        payload = json.loads(handoff.payload)
        assert ticket.status == "borrador_listo"
        assert section.iteration_count == 1
        assert json.loads(section.evaluation_results)[0]["overall_pass"] is True
        assert payload["part2"]["sections"][0]["content"] == section.content
        assert payload["part2"]["sections"][0]["evaluation_result"]["overall_pass"] is True


def test_iteration_limit_preserves_last_draft_evaluation_and_part3_handoff(drafting_db, monkeypatch):
    monkeypatch.setenv("RFP_DRAFT_MAX_ITERATIONS", "2")
    feedbacks = []

    def generator(_handoff, *, feedback_for_generator=None):
        feedbacks.append(feedback_for_generator)
        content = f"Borrador iteración {len(feedbacks)}. Alcance y preguntas pendientes para ventas."
        return DepartmentDraft(
            department_id="seleccion", content=content, open_questions=["Confirmar fechas"],
            knowledge_context_used=[],
        )

    monkeypatch.setitem(rfp_drafting._GENERATORS, "seleccion", generator)
    monkeypatch.setattr(
        rfp_drafting,
        "evaluate_section",
        lambda *_args: _evaluation(False, "Añade el tiempo estimado de cierre y aclara el alcance."),
    )

    result = rfp_drafting.draft_rfp_task.run("ticket-draft")

    assert result["status"] == "needs_human_review"
    assert feedbacks == [None, "Añade el tiempo estimado de cierre y aclara el alcance."]
    with Session(drafting_db) as session:
        ticket = session.get(Ticket, "ticket-draft")
        section = session.exec(
            select(DepartmentSection).where(
                DepartmentSection.ticket_id == "ticket-draft"
            )
        ).one()
        payload = json.loads(session.get(RFPHandoff, "ticket-draft").payload)
        part2_section = payload["part2"]["sections"][0]
        assert ticket.status == "needs_human_review"
        assert section.status == "needs_human_review"
        assert section.iteration_count == 2
        assert len(json.loads(section.evaluation_results)) == 2
        assert section.content.startswith("Borrador iteración 2")
        assert part2_section["needs_human_review"] is True
        assert part2_section["content"] == section.content
        assert part2_section["evaluation_result"]["overall_pass"] is False
        assert len(part2_section["draft_history"]) == 2
