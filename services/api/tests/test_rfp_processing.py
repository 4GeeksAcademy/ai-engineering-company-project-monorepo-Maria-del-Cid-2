import json
from datetime import datetime, timezone
from pathlib import Path
from threading import Barrier

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, Session, create_engine, select

from app.rfp.models import DepartmentSection, RFPHandoff, RFPMetadata, Ticket
from app.rfp.schemas import DepartmentKeyAspects, RFPClassification, SalesSynthesis
from app.rfp.processing import measure_readability
from app.tasks import rfp_intake
from app.tasks import rfp_drafting


@pytest.fixture
def rfp_db(tmp_path, monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    pdf = tmp_path / "ticket.pdf"
    pdf.write_bytes(b"%PDF-test")
    with Session(engine) as session:
        session.add(Ticket(id="ticket-1", created_by="42"))
        session.add(RFPMetadata(ticket_id="ticket-1", filename="request.pdf", storage_path=str(pdf), content_type="application/pdf", size_bytes=9))
        session.commit()
    monkeypatch.setattr(rfp_intake, "get_rfp_engine", lambda: engine)
    yield engine, pdf
    engine.dispose()


def test_valid_rfp_persists_metadata_aspects_synthesis_handoff_and_completed_status(rfp_db, monkeypatch):
    engine, _ = rfp_db
    monkeypatch.setattr(rfp_drafting.draft_rfp_task, "apply_async", lambda **_kwargs: None)
    classification = RFPClassification(
        is_valid_rfp=True,
        client_name="Acme",
        client_hq="España",
        services=["seleccion", "soporte"],
        requested_volumes={"roles": "3"},
        deadline="2027-01-15",
        relevant_extracts={"seleccion": ["3 roles de ingeniería"], "soporte": ["4 agentes, turno diurno"]},
    )
    monkeypatch.setattr(rfp_intake, "pdf_to_markdown", lambda _path: "RFP body")
    monkeypatch.setattr(rfp_intake, "classify_rfp", lambda _text: classification)
    def worker(department, _metadata, _extracts):
        return DepartmentKeyAspects(department_id=department, key_aspects={"roles": "3" if department == "seleccion" else None}, missing_information=["fecha de inicio"])
    worker_barrier = Barrier(2)
    def concurrent_worker(department, metadata, extracts):
        # With a serial caller this barrier times out; parallel workers release each other.
        worker_barrier.wait(timeout=2)
        return worker(department, metadata, extracts)
    monkeypatch.setattr(rfp_intake, "run_department_worker", concurrent_worker)
    monkeypatch.setattr(rfp_intake, "synthesize_for_sales", lambda _classification, _results: SalesSynthesis(
        requested_summary="Selección de 3 roles y soporte para 4 agentes.",
        questions_for_sales=["¿Cuál es la fecha de inicio?"],
        workstreams=[{"department_id": "seleccion", "owner": "Javier Almeida", "key_aspects": "3 roles", "missing_information": "fecha de inicio"}],
    ))

    result = rfp_intake.intake_rfp_task.run("ticket-1")
    assert result["status"] == "analisis_completo"
    with Session(engine) as session:
        ticket = session.get(Ticket, "ticket-1")
        metadata = session.get(RFPMetadata, "ticket-1")
        sections = session.exec(select(DepartmentSection).where(DepartmentSection.ticket_id == "ticket-1")).all()
        handoff = session.get(RFPHandoff, "ticket-1")
        assert ticket.status == "analisis_completo"
        assert metadata.client_hq == "España"
        assert json.loads(metadata.readability_metrics)["word_count"] == 2
        assert metadata.deadline.replace(tzinfo=None) == datetime(2027, 1, 15)
        assert {section.department for section in sections} == {"seleccion", "soporte"}
        assert all(json.loads(section.key_aspects) for section in sections)
        payload = json.loads(handoff.payload)
        assert payload["ticket_id"] == "ticket-1"
        assert payload["metadata"]["currency"] == "EUR"
        assert "questions_for_sales" in payload["sales_synthesis"]
        assert payload["next_step"].startswith("Parte 2")
    assert Path(rfp_db[1].with_suffix(".md")).read_text(encoding="utf-8") == "RFP body"


def test_non_rfp_is_discarded_with_reason_and_no_department_workers(rfp_db, monkeypatch):
    engine, _ = rfp_db
    monkeypatch.setattr(rfp_intake, "pdf_to_markdown", lambda _path: "General brochure")
    monkeypatch.setattr(rfp_intake, "classify_rfp", lambda _text: RFPClassification(
        is_valid_rfp=False, discard_reason="No solicita servicios Nexova"
    ))
    worker = pytest.MonkeyPatch()
    worker.setattr(rfp_intake, "run_department_worker", lambda *_args: pytest.fail("worker must not run"))
    try:
        result = rfp_intake.intake_rfp_task.run("ticket-1")
    finally:
        worker.undo()
    assert result["status"] == "descartado"
    with Session(engine) as session:
        ticket = session.get(Ticket, "ticket-1")
        assert ticket.status == "descartado"
        assert ticket.discarded_reason == "No solicita servicios Nexova"
        assert session.get(RFPHandoff, "ticket-1") is None


def test_processing_exception_records_error_and_reraises(rfp_db, monkeypatch):
    engine, _ = rfp_db
    monkeypatch.setattr(rfp_intake, "pdf_to_markdown", lambda _path: (_ for _ in ()).throw(ValueError("bad pdf")))
    with pytest.raises(ValueError, match="bad pdf"):
        rfp_intake.intake_rfp_task.run("ticket-1")
    with Session(engine) as session:
        ticket = session.get(Ticket, "ticket-1")
        assert ticket.status == "error"
        assert ticket.failure_reason
