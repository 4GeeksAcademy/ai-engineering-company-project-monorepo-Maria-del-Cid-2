"""Apply only the dedicated knowledge-trace migration to TELEMETRY_DATABASE_URL."""

from __future__ import annotations

import os
from pathlib import Path

import psycopg


def main() -> None:
    url = os.environ.get("TELEMETRY_DATABASE_URL", "").strip()
    if not url.startswith(("postgresql://", "postgres://")):
        raise SystemExit("TELEMETRY_DATABASE_URL must be a PostgreSQL URL")

    migration = Path(__file__).parent / "migrations" / "004_create_knowledge_graph_traces.sql"
    with psycopg.connect(url) as connection:
        with connection.cursor() as cursor:
            cursor.execute(migration.read_text(encoding="utf-8"))
        connection.commit()
    print("Knowledge graph trace table is ready.")


if __name__ == "__main__":
    main()
