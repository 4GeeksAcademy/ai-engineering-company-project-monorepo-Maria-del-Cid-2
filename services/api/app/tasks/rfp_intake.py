from app.celery_app import celery_app


@celery_app.task(name="nexova.rfp.intake")
def intake_rfp_task(ticket_id: str) -> dict[str, str]:
    """Phase 2 dispatch placeholder; Phase 3 will implement document processing."""
    return {"ticket_id": ticket_id, "status": "analizando"}
