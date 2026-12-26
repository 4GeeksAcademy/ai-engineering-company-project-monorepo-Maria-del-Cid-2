from __future__ import annotations

import json
import logging
import os
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from threading import Lock
from typing import Any

from sqlmodel import Session, select

from app.celery_app import celery_app
from app.rfp.database import get_rfp_engine
from app.rfp.evaluation import EvaluationResult, evaluate_section
from app.rfp.generation import (
    generate_capacitacion_section,
    generate_seleccion_section,
    generate_soporte_section,
)
from app.rfp.models import DepartmentSection, RFPHandoff, RFPMetadata, Ticket
from app.rfp.schemas import DepartmentId

logger = logging.getLogger(__name__)
_GENERATORS = {
    "seleccion": generate_seleccion_section,
    "capacitacion": generate_capacitacion_section,
    "soporte": generate_soporte_section,
}
_ACTIVE_STATES = {"generando_borrador", "en_evaluación"}
_FINAL_STATES = {"borrador_listo", "needs_human_review"}
_TECHNICAL_RETRIES = 3


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _read_json(value: str | None, default: Any) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default


def _max_iterations() -> int:
    raw_value = os.getenv("RFP_DRAFT_MAX_ITERATIONS", "3")
    try:
        value = int(raw_value)
    except ValueError as exc:
        raise RuntimeError("RFP_DRAFT_MAX_ITERATIONS debe ser un entero") from exc
    if value < 1:
        raise RuntimeError("RFP_DRAFT_MAX_ITERATIONS debe ser al menos 1")
    return value


def _load_handoff(ticket_id: str) -> tuple[dict[str, object], dict[str, object]]:
    with Session(get_rfp_engine()) as session:
        ticket = session.get(Ticket, ticket_id)
        handoff_row = session.get(RFPHandoff, ticket_id)
        metadata_row = session.get(RFPMetadata, ticket_id)
        if ticket is None or handoff_row is None or metadata_row is None:
            raise ValueError("No existe el ticket, handoff o metadata requerido para Parte 2")
        try:
            payload = json.loads(handoff_row.payload)
        except json.JSONDecodeError as exc:
            raise ValueError("El handoff persistido de Parte 1 no es JSON válido") from exc
        if not isinstance(payload, dict) or payload.get("ticket_id") != ticket_id:
            raise ValueError("El handoff persistido no corresponde al ticket")
        workstreams = payload.get("workstreams")
        if not isinstance(workstreams, list) or not workstreams:
            raise ValueError("El handoff de Parte 1 no contiene workstreams activos")
        metadata = payload.get("metadata")
        if not isinstance(metadata, dict):
            raise ValueError("El handoff de Parte 1 no contiene metadata válida")
        return payload, metadata


def _claim(ticket_id: str, task_id: str, retries: int) -> tuple[str, bool]:
    """Claim a ticket once; retries for this Celery task can resume saved progress."""
    with Session(get_rfp_engine()) as session:
        ticket = session.exec(
            select(Ticket).where(Ticket.id == ticket_id).with_for_update()
        ).first()
        if ticket is None:
            return "error", False
        if ticket.status in _FINAL_STATES:
            return ticket.status, False
        if ticket.status == "analisis_completo":
            ticket.status = "generando_borrador"
            ticket.part2_task_id = task_id
            ticket.failure_reason = None
            ticket.updated_at = _now()
            session.add(ticket)
            session.commit()
            return ticket.status, True
        if ticket.status == "error" and ticket.part2_task_id == task_id and retries > 0:
            ticket.status = "generando_borrador"
            ticket.failure_reason = None
            ticket.updated_at = _now()
            session.add(ticket)
            session.commit()
            return ticket.status, True
        if ticket.status in _ACTIVE_STATES and ticket.part2_task_id == task_id:
            return ticket.status, True
        return ticket.status, False


def _set_ticket_status(ticket_id: str, status: str, *, failure_reason: str | None = None) -> None:
    with Session(get_rfp_engine()) as session:
        ticket = session.get(Ticket, ticket_id)
        if ticket is None:
            raise ValueError("No existe el ticket de RFP")
        ticket.status = status
        ticket.failure_reason = failure_reason
        ticket.updated_at = _now()
        session.add(ticket)
        session.commit()


def _get_section(ticket_id: str, department_id: DepartmentId) -> DepartmentSection | None:
    with Session(get_rfp_engine()) as session:
        return session.exec(
            select(DepartmentSection).where(
                DepartmentSection.ticket_id == ticket_id,
                DepartmentSection.department == department_id,
            )
        ).first()


def _persist_draft(
    ticket_id: str,
    department_id: DepartmentId,
    content: str,
    open_questions: list[str],
) -> DepartmentSection:
    with Session(get_rfp_engine()) as session:
        section = session.exec(
            select(DepartmentSection).where(
                DepartmentSection.ticket_id == ticket_id,
                DepartmentSection.department == department_id,
            )
        ).first()
        if section is None:
            section = DepartmentSection(ticket_id=ticket_id, department=department_id)
        history = _read_json(section.draft_history, [])
        if not isinstance(history, list):
            history = []
        section.iteration_count += 1
        section.content = content
        section.open_questions = json.dumps(open_questions, ensure_ascii=False)
        section.status = "en_evaluación"
        history.append({
            "iteration": section.iteration_count,
            "content": content,
            "open_questions": open_questions,
            "evaluation_result": None,
        })
        section.draft_history = json.dumps(history, ensure_ascii=False)
        session.add(section)
        session.commit()
        session.refresh(section)
        return section


def _persist_evaluation(
    ticket_id: str,
    department_id: DepartmentId,
    result: EvaluationResult,
    *,
    section_status: str,
) -> None:
    with Session(get_rfp_engine()) as session:
        section = session.exec(
            select(DepartmentSection).where(
                DepartmentSection.ticket_id == ticket_id,
                DepartmentSection.department == department_id,
            )
        ).first()
        if section is None:
            raise ValueError("No existe la sección departamental para guardar la evaluación")
        serialized = result.model_dump(mode="json")
        history = _read_json(section.draft_history, [])
        if not isinstance(history, list) or not history:
            raise ValueError("No existe el borrador de esta evaluación")
        history[-1]["evaluation_result"] = serialized
        evaluations = _read_json(section.evaluation_results, [])
        if not isinstance(evaluations, list):
            evaluations = []
        evaluations.append(serialized)
        section.draft_history = json.dumps(history, ensure_ascii=False)
        section.evaluation_results = json.dumps(evaluations, ensure_ascii=False)
        section.status = section_status
        session.add(section)
        session.commit()


def _section_payload(section: DepartmentSection) -> dict[str, object]:
    history = _read_json(section.draft_history, [])
    evaluations = _read_json(section.evaluation_results, [])
    latest_evaluation = evaluations[-1] if isinstance(evaluations, list) and evaluations else None
    questions = _read_json(section.open_questions, [])
    return {
        "section_id": str(section.id),
        "department_id": section.department,
        "content": section.content,
        "open_questions": questions if isinstance(questions, list) else [],
        "evaluation_result": latest_evaluation,
        "iteration_count": section.iteration_count,
        "needs_human_review": section.status == "needs_human_review",
        "status": section.status,
        "draft_history": history if isinstance(history, list) else [],
    }


def _persist_part2_handoff(
    ticket_id: str,
    ticket_status: str,
    active_departments: list[str],
) -> None:
    with Session(get_rfp_engine()) as session:
        handoff = session.get(RFPHandoff, ticket_id)
        sections = session.exec(
            select(DepartmentSection).where(
                DepartmentSection.ticket_id == ticket_id,
                DepartmentSection.department.in_(active_departments),
            )
        ).all()
        ticket = session.get(Ticket, ticket_id)
        if handoff is None or ticket is None:
            raise ValueError("No se pudo persistir el handoff final de Parte 2")
        payload = json.loads(handoff.payload)
        payload["part2"] = {
            "status": ticket_status,
            "completed_at": _now().isoformat(),
            "sections": [_section_payload(section) for section in sections],
            "needs_human_review": any(section.status == "needs_human_review" for section in sections),
        }
        handoff.payload = json.dumps(payload, ensure_ascii=False)
        ticket.status = ticket_status
        ticket.updated_at = _now()
        session.add(handoff)
        session.add(ticket)
        session.commit()


@celery_app.task(
    name="nexova.rfp.draft",
    bind=True,
    autoretry_for=(),
    acks_late=True,
    max_retries=_TECHNICAL_RETRIES,
)
def draft_rfp_task(self, ticket_id: str) -> dict[str, str]:
    """Consume the persisted Part 1 handoff and draft/evaluate active sections."""
    task_id = self.request.id or str(uuid.uuid4())
    max_iterations = _max_iterations()
    claimed_status, claimed = _claim(ticket_id, task_id, self.request.retries)
    if not claimed:
        return {"ticket_id": ticket_id, "status": claimed_status, "skipped": "already_claimed_or_complete"}

    try:
        handoff, metadata = _load_handoff(ticket_id)
        workstreams = handoff["workstreams"]
        active_workstreams: list[dict[str, object]] = []
        seen: set[str] = set()
        for item in workstreams:
            if not isinstance(item, dict):
                continue
            department = item.get("department_id")
            if department not in _GENERATORS:
                continue
            if department in seen:
                raise ValueError("El handoff contiene un departamento duplicado")
            seen.add(str(department))
            active_workstreams.append(item)
        if not active_workstreams:
            raise ValueError("El handoff no contiene departamentos válidos")

        # Create missing rows before fan-out so first-time inserts stay serialized
        # when the local development database is SQLite.
        for workstream in active_workstreams:
            department_id = workstream["department_id"]
            if _get_section(ticket_id, department_id) is None:  # type: ignore[arg-type]
                with Session(get_rfp_engine()) as session:
                    session.add(DepartmentSection(ticket_id=ticket_id, department=department_id))
                    session.commit()

        state_lock = Lock()
        write_lock = Lock()
        phases: dict[str, str] = {}
        for workstream in active_workstreams:
            department_id = str(workstream["department_id"])
            section = _get_section(ticket_id, department_id)  # type: ignore[arg-type]
            phases[department_id] = "terminado" if section and section.status in _FINAL_STATES else "generando"

        def set_phase(department_id: str, phase: str) -> None:
            with state_lock:
                phases[department_id] = phase
                if "evaluando" in phases.values():
                    with write_lock:
                        _set_ticket_status(ticket_id, "en_evaluación")
                elif "generando" in phases.values():
                    with write_lock:
                        _set_ticket_status(ticket_id, "generando_borrador")

        def process_workstream(workstream: dict[str, object]) -> None:
            department_id = workstream["department_id"]
            generator = _GENERATORS[department_id]  # type: ignore[index]
            while True:
                section = _get_section(ticket_id, department_id)  # type: ignore[arg-type]
                if section is None:
                    raise ValueError("No se pudo preparar la sección departamental")
                if section.status in _FINAL_STATES:
                    set_phase(str(department_id), "terminado")
                    return
                history = _read_json(section.draft_history, [])
                if not isinstance(history, list):
                    history = []
                last_entry = history[-1] if history else None
                last_eval = last_entry.get("evaluation_result") if isinstance(last_entry, dict) else None
                if last_entry is not None and last_eval is None:
                    set_phase(str(department_id), "evaluando")
                    evaluation = evaluate_section(
                        str(section.id),
                        department_id,  # type: ignore[arg-type]
                        section.content or "",
                        workstream,
                        metadata,
                    )
                    if evaluation.overall_pass:
                        next_status = "borrador_listo"
                    elif section.iteration_count >= max_iterations:
                        next_status = "needs_human_review"
                    else:
                        next_status = "en_evaluación"
                    with write_lock:
                        _persist_evaluation(
                            ticket_id,
                            department_id,  # type: ignore[arg-type]
                            evaluation,
                            section_status=next_status,
                        )
                    if evaluation.overall_pass or next_status == "needs_human_review":
                        set_phase(str(department_id), "terminado")
                        return
                    continue

                if section.iteration_count >= max_iterations:
                    with write_lock:
                        with Session(get_rfp_engine()) as session:
                            latest = session.exec(
                                select(DepartmentSection).where(
                                    DepartmentSection.ticket_id == ticket_id,
                                    DepartmentSection.department == department_id,
                                )
                            ).first()
                            if latest is not None:
                                latest.status = "needs_human_review"
                                session.add(latest)
                                session.commit()
                    set_phase(str(department_id), "terminado")
                    return

                feedback = ""
                evaluations = _read_json(section.evaluation_results, [])
                if isinstance(evaluations, list) and evaluations:
                    feedback = str(evaluations[-1].get("feedback_for_generator") or "")
                set_phase(str(department_id), "generando")
                generated = generator(handoff, feedback_for_generator=feedback or None)
                with write_lock:
                    _persist_draft(
                        ticket_id,
                        department_id,  # type: ignore[arg-type]
                        generated.content,
                        generated.open_questions,
                    )

        failures: list[Exception] = []
        with ThreadPoolExecutor(
            max_workers=len(active_workstreams),
            thread_name_prefix="rfp-department",
        ) as executor:
            futures = [executor.submit(process_workstream, workstream) for workstream in active_workstreams]
            for future in as_completed(futures):
                try:
                    future.result()
                except Exception as exc:
                    failures.append(exc)
        if failures:
            raise failures[0]

        active_departments = [str(item["department_id"]) for item in active_workstreams]
        sections = []
        with Session(get_rfp_engine()) as session:
            sections = session.exec(
                select(DepartmentSection).where(
                    DepartmentSection.ticket_id == ticket_id,
                    DepartmentSection.department.in_(active_departments),
                )
            ).all()
        if any(section.status == "needs_human_review" for section in sections):
            final_status = "needs_human_review"
        else:
            final_status = "borrador_listo"
        _persist_part2_handoff(ticket_id, final_status, active_departments)
        return {"ticket_id": ticket_id, "status": final_status}
    except Exception as exc:
        logger.exception("RFP Part 2 failed: ticket_id=%s", ticket_id)
        if self.request.retries < _TECHNICAL_RETRIES:
            raise self.retry(exc=exc, countdown=min(30 * (2 ** self.request.retries), 300))
        with Session(get_rfp_engine()) as session:
            ticket = session.get(Ticket, ticket_id)
            if ticket is not None:
                ticket.status = "error"
                ticket.failure_reason = "Error técnico durante la generación/evaluación. Consulta los logs con el ticket_id."
                ticket.updated_at = _now()
                session.add(ticket)
                session.commit()
        raise
