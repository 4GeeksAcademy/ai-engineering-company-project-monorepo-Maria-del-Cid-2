"""Apply the explicit RFP schema migration using DATABASE_URL."""
import os
from pathlib import Path

from sqlalchemy import create_engine, text


def main() -> None:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise SystemExit("DATABASE_URL is required")
    if not url.startswith(("postgresql://", "postgresql+psycopg://", "postgresql+psycopg2://")):
        raise SystemExit("DATABASE_URL must use PostgreSQL")
    sql = Path(__file__).parent.joinpath("migrations", "004_create_rfp_intake.sql").read_text(encoding="utf-8")
    engine = create_engine(url, pool_pre_ping=True)
    try:
        with engine.begin() as connection:
            for statement in sql.replace("BEGIN;", "").replace("COMMIT;", "").split(";"):
                if statement.strip():
                    connection.execute(text(statement))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
