from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

from sqlmodel import Session, select

from app.celery_app import celery_app
from app.rfp.database import get_rfp_engine
from app.rfp.models import DepartmentSection, RFPHandoff, RFPMetadata, Ticket
from app.rfp.processing import (
    DEPARTMENT_INDICATORS,
    DEPARTMENT_OWNERS,
    classify_rfp,
    measure_readability,
    pdf_to_markdown,
    run_department_worker,
    synthesize_for_sales,
)

logger = logging.getLogger(__name__)


def _department_alias_matches(value: object, department: str) -> bool:
    from app.rfp.schemas import _canonical_department
    return _canonical_department(value) == department


def _transition(session: Session, ticket: Ticket, status: str) -> None:
    ticket.status = status
    ticket.updated_at = datetime.now(timezone.utc)
    session.add(ticket)
    session.commit()


@celery_app.task(name="nexova.rfp.intake", bind=True, autoretry_for=(), acks_late=True)
def intake_rfp_task(self, ticket_id: str) -> dict[str, str]:
    """Convert, classify, extract department workstreams, synthesize, persist handoff."""
    with Session(get_rfp_engine()) as session:
        ticket = session.get(Ticket, ticket_id)
        metadata = session.get(RFPMetadata, ticket_id)
        if ticket is None or metadata is None:
            logger.error("RFP ticket or metadata missing: ticket_id=%s", ticket_id)
            return {"ticket_id": ticket_id, "status": "error"}
        if ticket.status in {
            "descartado",
            "analisis_completo",
            "generando_borrador",
            "en_evaluación",
            "needs_human_review",
            "borrador_listo",
        }:
            return {"ticket_id": ticket_id, "status": ticket.status, "skipped": "already_processed"}
        try:
            pdf_path = Path(metadata.storage_path)
            markdown = pdf_to_markdown(pdf_path)
            markdown_path = pdf_path.with_suffix(".md")
            markdown_path.write_text(markdown, encoding="utf-8")
            metadata.markdown_path = str(markdown_path.resolve())
            metadata.readability_metrics = json.dumps(measure_readability(markdown), ensure_ascii=False)
            session.add(metadata)
            session.commit()
            classification = classify_rfp(markdown)
            if not classification.is_valid_rfp or not classification.services:
                reason = classification.discard_reason or "No solicita claramente un servicio de Nexova"
                ticket.discarded_reason = reason[:2000]
                session.add(ticket)
                _transition(session, ticket, "descartado")
                return {"ticket_id": ticket_id, "status": "descartado"}

            metadata.client_name = classification.client_name
            metadata.scope = classification.scope
            metadata.client_hq = classification.client_hq
            metadata.currency = "EUR" if classification.client_hq == "España" else "USD" if classification.client_hq == "Miami/EE. UU." else None
            metadata.buyer = classification.client_name
            metadata.services = json.dumps(classification.services, ensure_ascii=False)
            metadata.requested_volumes = json.dumps(classification.requested_volumes, ensure_ascii=False)
            metadata.reference_budget = classification.reference_budget
            metadata.markdown_path = str(markdown_path.resolve())
            if classification.deadline:
                try:
                    parsed_deadline = datetime.fromisoformat(classification.deadline.replace("Z", "+00:00"))
                    metadata.deadline = parsed_deadline.replace(tzinfo=timezone.utc) if parsed_deadline.tzinfo is None else parsed_deadline
                except ValueError:
                    metadata.deadline = None
            session.add(metadata)
            session.commit()

            worker_metadata = {
                "client_name": classification.client_name,
                "scope": classification.scope,
                "client_hq": classification.client_hq,
                "services": classification.services,
                "requested_volumes": classification.requested_volumes,
                "deadline": classification.deadline,
                "reference_budget": classification.reference_budget,
            }
            worker_results = {}
            with ThreadPoolExecutor(max_workers=len(classification.services)) as executor:
                futures = {
                    executor.submit(
                        run_department_worker,
                        department,
                        worker_metadata,
                        classification.relevant_extracts.get(department, []),
                    ): department
                    for department in classification.services
                }
                for future in as_completed(futures):
                    department = futures[future]
                    worker_results[department] = future.result()

            department_results = []
            for department in classification.services:
                result = worker_results[department]
                extracts = classification.relevant_extracts.get(department, [])
                section = session.exec(
                    select(DepartmentSection).where(
                        DepartmentSection.ticket_id == ticket_id,
                        DepartmentSection.department == department,
                    )
                ).first()
                if section is None:
                    section = DepartmentSection(ticket_id=ticket_id, department=department)
                section.status = "extraido"
                section.key_aspects = json.dumps(result.key_aspects, ensure_ascii=False)
                missing_information = list(result.missing_information)
                volume_for_department = next((
                    value for key, value in classification.requested_volumes.items()
                    if _department_alias_matches(key, department) and value
                ), None)
                if not volume_for_department:
                    question = "Confirmar con el cliente el volumen/cantidad de este servicio; no est\u00e1 indicado en la RFP."
                    if question not in missing_information:
                        missing_information.append(question)
                section.missing_information = json.dumps(missing_information, ensure_ascii=False)
                result = result.model_copy(update={"missing_information": missing_information})
                section.content = "\n".join(extracts) or None
                session.add(section)
                department_results.append(result)
            session.commit()

            synthesis = synthesize_for_sales(classification, department_results)
            handoff = {
                "ticket_id": ticket_id,
                "metadata": {
                    "client_name": classification.client_name,
                    "scope": classification.scope,
                    "client_hq": classification.client_hq,
                    "currency": "EUR" if classification.client_hq == "España" else "USD" if classification.client_hq == "Miami/EE. UU." else None,
                    "services": classification.services,
                    "requested_volumes": classification.requested_volumes,
                    "deadline": classification.deadline,
                    "reference_budget": classification.reference_budget,
                },
                "key_aspects": {result.department_id: result.key_aspects for result in department_results},
                "workstreams": synthesis.workstreams,
                "sales_synthesis": {
                    "requested_summary": synthesis.requested_summary,
                    "questions_for_sales": synthesis.questions_for_sales,
                },
                "next_step": "Parte 2: generación y evaluación de propuesta; consumir este payload, sin reparsear el PDF.",
            }
            existing = session.get(RFPHandoff, ticket_id)
            if existing is None:
                existing = RFPHandoff(ticket_id=ticket_id, payload=json.dumps(handoff, ensure_ascii=False))
            else:
                existing.payload = json.dumps(handoff, ensure_ascii=False)
            session.add(existing)
            _transition(session, ticket, "analisis_completo")
            # Part 2 consumes the persisted synthesis handoff; it never reads the PDF.
            try:
                from app.tasks.rfp_drafting import draft_rfp_task

                draft_rfp_task.apply_async(args=[ticket_id])
            except Exception:
                # Preserve the completed Part 1 ticket and handoff if Redis is
                # temporarily unavailable. The failure is visible in worker logs.
                logger.exception("RFP Part 2 could not be queued: ticket_id=%s", ticket_id)
            return {"ticket_id": ticket_id, "status": "analisis_completo"}
        except Exception:
            session.rollback()
            ticket = session.get(Ticket, ticket_id)
            if ticket is not None:
                ticket.failure_reason = "Error técnico durante el procesamiento. Consulta los logs del worker con el ticket_id."
                session.add(ticket)
                _transition(session, ticket, "error")
            logger.exception("RFP processing failed: ticket_id=%s", ticket_id)
            raise
