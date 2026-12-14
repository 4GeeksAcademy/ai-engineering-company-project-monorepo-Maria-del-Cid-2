"""Create synthetic, isolated records for the MCP Playground API container."""

from __future__ import annotations

import os
from pathlib import Path

from sqlmodel import Session, SQLModel

from app.auth.database import create_database as create_auth_database
from app.auth.models import UserCreate, UserRole
from app.auth.repository import UserRepository
from app.auth.security import hash_password
from app.incidents.manager_database import create_database as create_incidents_database
from app.incidents.manager_models import IncidentCreate
from app.incidents.manager_repository import IncidentRepository
from app.inventory.database import get_engine
from app.inventory.models import Asset, AssetEntry


DATA_DIR = Path("/var/lib/nexova-mcp-test")
READY_MARKER = DATA_DIR / ".fixture-ready"


def required_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing required fixture setting: {name}")
    return value


def main() -> None:
    if READY_MARKER.exists():
        print("mcp_test_fixture=already_ready")
        return

    expected_paths = [
        DATA_DIR / "auth.json",
        DATA_DIR / "incidents.json",
        DATA_DIR / "inventory.sqlite3",
    ]
    if any(path.exists() and path.stat().st_size for path in expected_paths):
        raise RuntimeError(
            "Test data volume is partially initialized; refusing to overwrite it."
        )

    auth_db = create_auth_database()
    try:
        users = UserRepository(auth_db)
        fixture_admin = users.create_with_attrs(
            UserCreate(
                email=required_env("MCP_TEST_ADMIN_EMAIL"),
                password=required_env("MCP_TEST_ADMIN_PASSWORD"),
            ),
            hash_password(required_env("MCP_TEST_ADMIN_PASSWORD")),
            role=UserRole.ADMIN,
        )
    finally:
        auth_db.close()

    incidents_db = create_incidents_database()
    try:
        IncidentRepository(incidents_db).create(
            IncidentCreate(
                title="MCP Playground isolated test ticket",
                description="Fictional record reserved for MCP Playground tests.",
                category="technical_failure",
                status="open",
                origin="internal",
                branch="central",
            )
        )
    finally:
        incidents_db.close()

    engine = get_engine()
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        laptop = Asset(
            name="MCP Test Laptop",
            sku="NXV-MCP-TEST-1",
            category="IT",
            office="Valencia",
            currency="EUR",
        )
        zero_stock_mouse = Asset(
            name="MCP Test Mouse",
            sku="NXV-MCP-TEST-2",
            category="IT",
            office="Valencia",
            currency="EUR",
        )
        duplicate_name_laptop = Asset(
            name="MCP Test Laptop",
            sku="NXV-MCP-TEST-3",
            category="IT",
            office="Valencia",
            currency="EUR",
        )
        session.add_all([laptop, zero_stock_mouse, duplicate_name_laptop])
        session.commit()
        session.refresh(laptop)
        session.refresh(duplicate_name_laptop)
        session.add_all(
            [
                AssetEntry(
                    asset_id=laptop.id,
                    quantity=7,
                    unit_cost=1.0,
                    supplier="MCP isolated fixture",
                    office="Valencia",
                    currency="EUR",
                    user_uuid=fixture_admin.user_uuid,
                ),
                AssetEntry(
                    asset_id=duplicate_name_laptop.id,
                    quantity=4,
                    unit_cost=1.0,
                    supplier="MCP isolated fixture",
                    office="Valencia",
                    currency="EUR",
                    user_uuid=fixture_admin.user_uuid,
                ),
            ]
        )
        session.commit()

    READY_MARKER.write_text("synthetic MCP test data ready\n", encoding="utf-8")
    print("mcp_test_fixture=ready")


if __name__ == "__main__":
    main()
