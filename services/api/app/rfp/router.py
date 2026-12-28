from __future__ import annotations

import json
import os
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from app.auth.dependencies import get_current_user
from app.auth.models import User
from app.rfp.database import get_rfp_session
from app.rfp.models import DepartmentSection, RFPHandoff, RFPMetadata, Ticket
from app.tasks.rfp_intake import intake_rfp_task

router = APIRouter(prefix="/api/rfp", tags=["rfp"], dependencies=[Depends(get_current_user)])
MAX_PDF_BYTES = int(os.getenv("RFP_MAX_PDF_BYTES", str(25 * 1024 * 1024)))


def get_pdf_storage_dir() -> Path:
    configured = os.getenv("RFP_RAW_STORAGE_PATH")
    return Path(configured) if configured else Path(__file__).resolve().parents[4] / "data" / "raw"


class DepartmentOut(BaseModel):
    department: str
    section: str | None
    status: str
    key_aspects: dict[str, str | None] | None = None
    missing_information: list[str] | None = None
    content: str | None = None
    iteration_count: int = 0
    evaluation_results: list[dict[str, object]] = Field(default_factory=list)
    draft_history: list[dict[str, object]] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)


class MetadataOut(BaseModel):
    filename: str
    content_type: str
    size_bytes: int
    title: str | None
    buyer: str | None
    scope: str | None = None
    deadline: object | None
    client_hq: str | None = None
    currency: str | None = None
    services: list[str] | None = None
    requested_volumes: dict[str, str | None] | None = None
    reference_budget: str | None = None
    readability_metrics: dict[str, int | float] | None = None


class TicketOut(BaseModel):
    id: str
    status: str
    created_at: object
    metadata: MetadataOut
    departments: list[DepartmentOut]
    discarded_reason: str | None = None
    failure_reason: str | None = None
    sales_synthesis: dict[str, object] | None = None
    handoff: dict[str, object] | None = None


@router.post("/tickets", status_code=status.HTTP_202_ACCEPTED)
async def create_ticket(file: UploadFile = File(...), current_user: User = Depends(get_current_user), session: Session = Depends(get_rfp_session)):
    if not file.filename or Path(file.filename).suffix.lower() != ".pdf":
        raise HTTPException(400, "Se requiere un archivo .pdf")
    if file.content_type not in ("application/pdf", "application/octet-stream"):
        raise HTTPException(400, "Tipo de contenido no válido")
    max_bytes = max(1, int(os.getenv("RFP_MAX_PDF_BYTES", str(MAX_PDF_BYTES))))
    ticket_id = str(uuid.uuid4())
    directory = get_pdf_storage_dir()
    destination = directory / f"{ticket_id}.pdf"
    size = 0
    try:
        directory.mkdir(parents=True, exist_ok=True)
        with destination.open("xb") as output:
            prefix = b""
            while True:
                chunk = await file.read(min(1024 * 1024, max_bytes + 1 - size))
                if not chunk:
                    break
                if not prefix:
                    prefix = chunk[:5]
                    if not prefix.startswith(b"%PDF-"):
                        raise HTTPException(400, "Firma PDF no válida")
                size += len(chunk)
                if size > max_bytes:
                    raise HTTPException(413, "El archivo supera el tamaño máximo")
                output.write(chunk)
        if size == 0:
            raise HTTPException(400, "El archivo está vacío")
        ticket = Ticket(id=ticket_id, created_by=str(current_user.id))
        metadata = RFPMetadata(ticket_id=ticket_id, filename=Path(file.filename).name, storage_path=str(destination.resolve()), content_type="application/pdf", size_bytes=size)
        # Persist the parent row first: rfp_metadata.ticket_id has a FK to
        # rfp_tickets.id, and these models intentionally have no ORM relation
        # that would otherwise order their INSERT statements.
        session.add(ticket)
        session.flush()
        session.add(metadata)
        session.commit()
        try:
            intake_rfp_task.apply_async(args=[ticket_id])
        except Exception as exc:
            session.delete(metadata); session.delete(ticket); session.commit()
            raise HTTPException(503, "No se pudo programar el análisis") from exc
        return {"id": ticket_id, "status": "analizando"}
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    finally:
        await file.close()


@router.get("/tickets/{ticket_id}", response_model=TicketOut)
def get_ticket(ticket_id: str, session: Session = Depends(get_rfp_session)):
    ticket = session.get(Ticket, ticket_id)
    metadata = session.get(RFPMetadata, ticket_id) if ticket else None
    if not ticket or not metadata:
        raise HTTPException(404, "Ticket no encontrado")
    departments = session.exec(select(DepartmentSection).where(DepartmentSection.ticket_id == ticket_id)).all()
    handoff = session.get(RFPHandoff, ticket_id)
    handoff_payload = None
    sales_synthesis = None
    services = json.loads(metadata.services) if metadata.services else None
    requested_volumes = json.loads(metadata.requested_volumes) if metadata.requested_volumes else None
    if handoff is not None:
        handoff_payload = json.loads(handoff.payload)
        sales_synthesis = handoff_payload.get("sales_synthesis")
    return TicketOut(
        id=ticket.id,
        status=ticket.status,
        created_at=ticket.created_at,
        metadata=MetadataOut(filename=metadata.filename, content_type=metadata.content_type, size_bytes=metadata.size_bytes, title=metadata.title, buyer=metadata.buyer, scope=metadata.scope, deadline=metadata.deadline, client_hq=metadata.client_hq, currency=metadata.currency, services=services, requested_volumes=requested_volumes, reference_budget=metadata.reference_budget, readability_metrics=json.loads(metadata.readability_metrics) if metadata.readability_metrics else None),
        departments=[DepartmentOut(
            department=d.department,
            section=d.section,
            status=d.status,
            key_aspects=json.loads(d.key_aspects) if d.key_aspects else None,
            missing_information=json.loads(d.missing_information) if d.missing_information else None,
            content=d.content,
            iteration_count=d.iteration_count,
            evaluation_results=json.loads(d.evaluation_results) if d.evaluation_results else [],
            draft_history=json.loads(d.draft_history) if d.draft_history else [],
            open_questions=json.loads(d.open_questions) if d.open_questions else [],
        ) for d in departments],
        discarded_reason=ticket.discarded_reason,
        failure_reason=ticket.failure_reason,
        sales_synthesis=sales_synthesis,
        handoff=handoff_payload,
    )
