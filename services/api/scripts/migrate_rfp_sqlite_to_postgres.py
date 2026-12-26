"""Copy existing local RFP rows from inventory SQLite to the RFP PostgreSQL DB.

The source is never modified. The destination must be empty so this one-time
cutover cannot overwrite an existing RFP ticket or merge conflicting records.
"""

from __future__ import annotations

import os

from sqlalchemy import text
from sqlmodel import Session, create_engine, select

from app.rfp.database import get_rfp_database_url, get_rfp_engine
from app.rfp.models import DepartmentSection, RFPHandoff, RFPMetadata, Ticket


MODELS = (Ticket, RFPMetadata, DepartmentSection, RFPHandoff)


def main() -> None:
    source_url = os.environ.get("DATABASE_URL", "").strip()
    if not source_url:
        raise SystemExit("DATABASE_URL source is not configured")
    try:
        get_rfp_database_url()
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from exc

    source_engine = create_engine(source_url, pool_pre_ping=True)
    target_engine = get_rfp_engine()
    if source_engine.dialect.name != "sqlite":
        source_engine.dispose()
        raise SystemExit("RFP cutover source must be the local SQLite database")
    if target_engine.dialect.name != "postgresql":
        source_engine.dispose()
        raise SystemExit("RFP cutover destination must be PostgreSQL")

    try:
        with Session(source_engine) as source_session:
            rows_by_model = {
                model: [model.model_validate(row.model_dump()) for row in source_session.exec(select(model)).all()]
                for model in MODELS
            }

        with Session(target_engine) as target_session:
            existing_ticket = target_session.exec(select(Ticket.id).limit(1)).first()
            if existing_ticket is not None:
                raise SystemExit(
                    "RFP PostgreSQL destination already has ticket data; refusing to overwrite or merge"
                )
            for model in MODELS:
                target_session.add_all(rows_by_model[model])
                target_session.flush()
            target_session.commit()

        with target_engine.begin() as connection:
            connection.execute(text(
                "SELECT setval(pg_get_serial_sequence('rfp_department_sections', 'id'), "
                "COALESCE((SELECT MAX(id) FROM rfp_department_sections), 1), "
                "EXISTS(SELECT 1 FROM rfp_department_sections))"
            ))

        with Session(target_engine) as target_session:
            counts = {
                model.__tablename__: len(target_session.exec(select(model)).all())
                for model in MODELS
            }
        expected = {model.__tablename__: len(rows_by_model[model]) for model in MODELS}
        if counts != expected:
            raise RuntimeError("RFP row counts differ after the copy; source data was not modified")
        print({"copied_rows_by_table": counts, "source_preserved": True})
    finally:
        source_engine.dispose()


if __name__ == "__main__":
    main()
