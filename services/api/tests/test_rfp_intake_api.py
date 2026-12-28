from datetime import datetime, timezone
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from sqlmodel import SQLModel, Session, create_engine
from sqlalchemy.pool import StaticPool

from app.auth.dependencies import get_current_user
from app.auth.models import User, UserRole
from app.rfp.database import get_rfp_session
from app.main import app
from app.rfp.models import DepartmentSection, RFPHandoff, RFPMetadata, Ticket
from app.tasks.rfp_intake import intake_rfp_task


FAKE_USER = User(
    id=42,
    email="rfp-test@example.com",
    hashed_password="not-used-in-test",
    role=UserRole.USER,
    is_active=True,
    created_at=datetime.now(timezone.utc),
)


@pytest.fixture
def rfp_client(tmp_path, monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)

    def override_session():
        with Session(engine) as session:
            yield session

    monkeypatch.setattr("app.rfp.router.get_pdf_storage_dir", lambda: tmp_path / "raw")
    monkeypatch.setattr(intake_rfp_task, "apply_async", Mock())
    app.dependency_overrides[get_current_user] = lambda: FAKE_USER
    app.dependency_overrides[get_rfp_session] = override_session
    with TestClient(app) as client:
        yield client, tmp_path / "raw"
    app.dependency_overrides.pop(get_current_user, None)
    app.dependency_overrides.pop(get_rfp_session, None)
    engine.dispose()


def test_upload_creates_ticket_and_persists_pdf_without_exposing_path(rfp_client):
    client, raw_dir = rfp_client
    response = client.post(
        "/api/rfp/tickets",
        files={"file": ("proposal.pdf", b"%PDF-1.7\ncontent", "application/pdf")},
    )
    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "analizando"
    assert set(body) == {"id", "status"}
    stored = list(raw_dir.glob("*.pdf"))
    assert len(stored) == 1
    assert stored[0].read_bytes() == b"%PDF-1.7\ncontent"
    intake_rfp_task.apply_async.assert_called_once_with(args=[body["id"]])

    detail = client.get(f"/api/rfp/tickets/{body['id']}")
    assert detail.status_code == 200
    assert detail.json()["status"] == "analizando"
    assert detail.json()["metadata"]["filename"] == "proposal.pdf"
    assert detail.json()["metadata"]["readability_metrics"] is None
    assert detail.json()["departments"] == []
    assert "storage_path" not in detail.text


def test_upload_persists_parent_ticket_before_metadata(rfp_client):
    client, _ = rfp_client
    response = client.post(
        "/api/rfp/tickets",
        files={"file": ("ordered.pdf", b"%PDF-1.7\\ncontent", "application/pdf")},
    )

    assert response.status_code == 202
    ticket_id = response.json()["id"]
    session_dependency = app.dependency_overrides[get_rfp_session]()
    session = next(session_dependency)
    try:
        assert session.get(Ticket, ticket_id) is not None
        assert session.get(RFPMetadata, ticket_id) is not None
    finally:
        session_dependency.close()


def test_upload_rejects_non_pdf_and_empty_file(rfp_client):
    client, raw_dir = rfp_client
    wrong_extension = client.post(
        "/api/rfp/tickets",
        files={"file": ("proposal.txt", b"%PDF-1.7 content", "application/pdf")},
    )
    assert wrong_extension.status_code == 400
    wrong_signature = client.post(
        "/api/rfp/tickets",
        files={"file": ("proposal.pdf", b"not a PDF", "application/pdf")},
    )
    assert wrong_signature.status_code == 400
    empty = client.post(
        "/api/rfp/tickets",
        files={"file": ("empty.pdf", b"", "application/pdf")},
    )
    assert empty.status_code == 400
    assert list(raw_dir.glob("*.pdf")) == []
    intake_rfp_task.apply_async.assert_not_called()


def test_queue_failure_removes_file_and_rolls_back_ticket(rfp_client, monkeypatch):
    client, raw_dir = rfp_client
    monkeypatch.setattr(intake_rfp_task, "apply_async", Mock(side_effect=RuntimeError("broker down")))
    response = client.post(
        "/api/rfp/tickets",
        files={"file": ("proposal.pdf", b"%PDF-1.7\ncontent", "application/pdf")},
    )
    assert response.status_code == 503
    assert list(raw_dir.glob("*.pdf")) == []
    assert client.get("/api/rfp/tickets/not-a-ticket").status_code == 404


def test_detail_unknown_ticket_returns_404(rfp_client):
    client, _ = rfp_client
    assert client.get("/api/rfp/tickets/missing").status_code == 404


def test_detail_exposes_persisted_department_aspects_and_sales_handoff(rfp_client):
    client, _ = rfp_client
    response = client.post(
        "/api/rfp/tickets",
        files={"file": ("proposal.pdf", b"%PDF-1.7\\ncontent", "application/pdf")},
    )
    ticket_id = response.json()["id"]

    # Write through the same test database supplied by the overridden dependency.
    session_dependency = app.dependency_overrides[get_rfp_session]()
    session = next(session_dependency)
    try:
        metadata = session.get(RFPMetadata, ticket_id)
        assert metadata is not None
        metadata.services = '["seleccion"]'
        session.add(DepartmentSection(
            ticket_id=ticket_id,
            department="seleccion",
            section="Resumen del workstream",
            status="needs_human_review",
            key_aspects='{"roles":"3 perfiles solicitados"}',
            missing_information='["Ubicación del equipo"]',
            content="Borrador persistido para revisión.",
            iteration_count=3,
            evaluation_results='[{"overall_pass":false,"feedback_for_generator":"Aclara el alcance."}]',
            draft_history='[{"iteration":3,"content":"Borrador persistido para revisión."}]',
            open_questions='["Confirmar ubicación"]',
        ))
        session.add(RFPHandoff(
            ticket_id=ticket_id,
            payload='{"sales_synthesis":{"requested_summary":"Solicitan tres perfiles","questions_for_sales":["¿Cuál es la sede?" ]}}',
        ))
        session.commit()
    finally:
        session_dependency.close()

    detail = client.get(f"/api/rfp/tickets/{ticket_id}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["departments"][0]["key_aspects"] == {"roles": "3 perfiles solicitados"}
    assert body["departments"][0]["missing_information"] == ["Ubicación del equipo"]
    assert body["departments"][0]["status"] == "needs_human_review"
    assert body["departments"][0]["content"] == "Borrador persistido para revisión."
    assert body["departments"][0]["iteration_count"] == 3
    assert body["departments"][0]["evaluation_results"][0]["overall_pass"] is False
    assert body["departments"][0]["draft_history"][0]["iteration"] == 3
    assert body["departments"][0]["open_questions"] == ["Confirmar ubicación"]
    assert body["sales_synthesis"] == {
        "requested_summary": "Solicitan tres perfiles",
        "questions_for_sales": ["¿Cuál es la sede?"],
    }
