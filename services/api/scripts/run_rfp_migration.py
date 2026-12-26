"""Apply the RFP schema to its PostgreSQL database (SQLite is test-only)."""
from pathlib import Path

from sqlalchemy import create_engine, inspect, text
from sqlmodel import SQLModel

from app.rfp.database import get_rfp_database_url
from app.rfp.models import DepartmentSection, RFPHandoff, RFPMetadata, Ticket


def main() -> None:
    try:
        url = get_rfp_database_url()
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from exc
    engine = create_engine(url, pool_pre_ping=True)
    try:
        if engine.dialect.name == "sqlite":
            # Local development may use SQLite. Create just the RFP tables, not
            # every SQLModel table in the application, and stay idempotent.
            SQLModel.metadata.create_all(
                engine,
                tables=[
                    Ticket.__table__,
                    RFPMetadata.__table__,
                    DepartmentSection.__table__,
                    RFPHandoff.__table__,
                ],
            )
            with engine.begin() as connection:
                additions = {
                    "rfp_tickets": {
                        "failure_reason": "TEXT",
                        "discarded_reason": "TEXT",
                        "part2_task_id": "VARCHAR",
                    },
                    "rfp_metadata": {
                        "client_name": "VARCHAR",
                        "scope": "TEXT",
                        "client_hq": "VARCHAR",
                        "currency": "VARCHAR",
                        "services": "TEXT",
                        "requested_volumes": "TEXT",
                        "reference_budget": "VARCHAR",
                        "markdown_path": "TEXT",
                        "readability_metrics": "TEXT",
                    },
                    "rfp_department_sections": {
                        "key_aspects": "TEXT",
                        "missing_information": "TEXT",
                        "iteration_count": "INTEGER NOT NULL DEFAULT 0",
                        "evaluation_results": "TEXT",
                        "draft_history": "TEXT",
                        "open_questions": "TEXT",
                    },
                }
                for table_name, columns in additions.items():
                    current = {
                        column["name"]
                        for column in inspect(connection).get_columns(table_name)
                    }
                    for name, column_type in columns.items():
                        if name not in current:
                            connection.execute(text(
                                f"ALTER TABLE {table_name} ADD COLUMN {name} {column_type}"
                            ))
                connection.execute(text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_rfp_department_ticket "
                    "ON rfp_department_sections(ticket_id, department)"
                ))
                allowed = (
                    "'analizando', 'descartado', 'analisis_completo', 'error', "
                    "'generando_borrador', 'en_evaluación', 'needs_human_review', 'borrador_listo'"
                )
                connection.execute(text("DROP TRIGGER IF EXISTS rfp_tickets_valid_status_insert"))
                connection.execute(text("DROP TRIGGER IF EXISTS rfp_tickets_valid_status_update"))
                connection.execute(text(
                    "CREATE TRIGGER IF NOT EXISTS rfp_tickets_valid_status_insert "
                    f"BEFORE INSERT ON rfp_tickets WHEN NEW.status NOT IN ({allowed}) "
                    "BEGIN SELECT RAISE(ABORT, 'invalid RFP ticket status'); END"
                ))
                connection.execute(text(
                    "CREATE TRIGGER IF NOT EXISTS rfp_tickets_valid_status_update "
                    f"BEFORE UPDATE OF status ON rfp_tickets WHEN NEW.status NOT IN ({allowed}) "
                    "BEGIN SELECT RAISE(ABORT, 'invalid RFP ticket status'); END"
                ))
            return

        if engine.dialect.name != "postgresql":
            raise SystemExit("DATABASE_URL must use PostgreSQL or SQLite")
        with engine.begin() as connection:
            for migration_name in (
                "004_create_rfp_intake.sql",
                "005_rfp_processing.sql",
                "006_rfp_drafting.sql",
            ):
                sql = Path(__file__).parent.joinpath("migrations", migration_name).read_text(encoding="utf-8")
                for statement in sql.replace("BEGIN;", "").replace("COMMIT;", "").split(";"):
                    if statement.strip():
                        connection.execute(text(statement))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
