from __future__ import annotations

import importlib.util
from pathlib import Path

from sqlalchemy import create_engine, inspect, text
from sqlmodel import SQLModel

from app.rfp.models import DepartmentSection, RFPHandoff, RFPMetadata, Ticket


SCRIPT = Path(__file__).parents[1] / "scripts" / "run_rfp_migration.py"
SPEC = importlib.util.spec_from_file_location("run_rfp_migration", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
MIGRATION = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MIGRATION)


def test_sqlite_migration_is_idempotent_and_adds_processing_schema(tmp_path, monkeypatch):
    database = tmp_path / "rfp.sqlite"
    engine = create_engine(f"sqlite:///{database}")
    SQLModel.metadata.create_all(
        engine,
        tables=[Ticket.__table__, RFPMetadata.__table__, DepartmentSection.__table__, RFPHandoff.__table__],
    )
    with engine.begin() as connection:
        connection.execute(text("DROP TABLE rfp_handoffs"))
        connection.execute(text("ALTER TABLE rfp_tickets DROP COLUMN failure_reason"))
        connection.execute(text("ALTER TABLE rfp_tickets DROP COLUMN discarded_reason"))
        connection.execute(text("ALTER TABLE rfp_tickets DROP COLUMN part2_task_id"))
        connection.execute(text("ALTER TABLE rfp_metadata DROP COLUMN client_hq"))
        connection.execute(text("ALTER TABLE rfp_metadata DROP COLUMN scope"))
        connection.execute(text("ALTER TABLE rfp_metadata DROP COLUMN currency"))
        connection.execute(text("ALTER TABLE rfp_metadata DROP COLUMN services"))
        connection.execute(text("ALTER TABLE rfp_metadata DROP COLUMN requested_volumes"))
        connection.execute(text("ALTER TABLE rfp_metadata DROP COLUMN reference_budget"))
        connection.execute(text("ALTER TABLE rfp_metadata DROP COLUMN markdown_path"))
        connection.execute(text("ALTER TABLE rfp_metadata DROP COLUMN readability_metrics"))
        connection.execute(text("ALTER TABLE rfp_metadata DROP COLUMN client_name"))
        connection.execute(text("ALTER TABLE rfp_department_sections DROP COLUMN key_aspects"))
        connection.execute(text("ALTER TABLE rfp_department_sections DROP COLUMN missing_information"))
        connection.execute(text("ALTER TABLE rfp_department_sections DROP COLUMN iteration_count"))
        connection.execute(text("ALTER TABLE rfp_department_sections DROP COLUMN evaluation_results"))
        connection.execute(text("ALTER TABLE rfp_department_sections DROP COLUMN draft_history"))
        connection.execute(text("ALTER TABLE rfp_department_sections DROP COLUMN open_questions"))
    engine.dispose()

    monkeypatch.setenv("RFP_DATABASE_URL", f"sqlite:///{database}")
    MIGRATION.main()
    MIGRATION.main()

    engine = create_engine(f"sqlite:///{database}")
    inspector = inspect(engine)
    assert {"rfp_tickets", "rfp_metadata", "rfp_department_sections", "rfp_handoffs"}.issubset(
        set(inspector.get_table_names())
    )
    assert {"failure_reason", "discarded_reason"}.issubset(
        {column["name"] for column in inspector.get_columns("rfp_tickets")}
    )
    assert "part2_task_id" in {column["name"] for column in inspector.get_columns("rfp_tickets")}
    assert {"client_hq", "scope", "currency", "services", "requested_volumes", "reference_budget", "markdown_path", "readability_metrics"}.issubset(
        {column["name"] for column in inspector.get_columns("rfp_metadata")}
    )
    assert {"key_aspects", "missing_information"}.issubset(
        {column["name"] for column in inspector.get_columns("rfp_department_sections")}
    )
    assert {"iteration_count", "evaluation_results", "draft_history", "open_questions"}.issubset(
        {column["name"] for column in inspector.get_columns("rfp_department_sections")}
    )
    with engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO rfp_tickets (id, status, created_by, created_at, updated_at) "
            "VALUES ('part2-ticket', 'needs_human_review', '42', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        ))
    engine.dispose()


def test_sqlite_migration_creates_schema_from_empty_database(tmp_path, monkeypatch):
    database = tmp_path / "empty.sqlite"
    monkeypatch.setenv("RFP_DATABASE_URL", f"sqlite:///{database}")
    MIGRATION.main()
    MIGRATION.main()
    engine = create_engine(f"sqlite:///{database}")
    assert {"rfp_tickets", "rfp_metadata", "rfp_department_sections", "rfp_handoffs"}.issubset(
        set(inspect(engine).get_table_names())
    )
    engine.dispose()
