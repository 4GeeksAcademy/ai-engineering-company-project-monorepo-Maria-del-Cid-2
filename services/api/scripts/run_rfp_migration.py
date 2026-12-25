"""Apply the explicit RFP schema migration using DATABASE_URL."""
import os
from pathlib import Path

from sqlalchemy import create_engine, inspect, text
from sqlmodel import SQLModel

from app.rfp.models import DepartmentSection, RFPHandoff, RFPMetadata, Ticket


def main() -> None:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise SystemExit("DATABASE_URL is required")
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
                allowed = "'analizando', 'descartado', 'analisis_completo', 'error'"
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
        sql = Path(__file__).parent.joinpath("migrations", "005_rfp_processing.sql").read_text(encoding="utf-8")
        with engine.begin() as connection:
            for statement in sql.replace("BEGIN;", "").replace("COMMIT;", "").split(";"):
                if statement.strip():
                    connection.execute(text(statement))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
