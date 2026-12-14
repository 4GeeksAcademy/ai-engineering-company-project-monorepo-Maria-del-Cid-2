"""Authorization boundary for the MCP's internal Nexova API identity."""

from __future__ import annotations

import unittest
from datetime import datetime, timezone

from fastapi import HTTPException

from app.auth.dependencies import _enforce_mcp_identity_access
from app.auth.models import User, UserRole


class MCPReadonlyRoleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.user = User(
            id=1,
            email="mcp-readonly@example.invalid",
            hashed_password="not-used",
            role=UserRole.MCP_READONLY,
            created_at=datetime.now(timezone.utc),
        )

    def test_only_incident_and_product_get_routes_are_allowed(self) -> None:
        allowed = [
            ("GET", "/api/incidents/42"),
            ("GET", "/api/inventory/products/7"),
            ("GET", "/api/inventory/products/lookup"),
        ]
        for method, path in allowed:
            with self.subTest(method=method, path=path):
                _enforce_mcp_identity_access(self.user, method, path)

    def test_writes_lists_and_other_routes_are_denied(self) -> None:
        denied = [
            ("POST", "/api/incidents"),
            ("PATCH", "/api/incidents/42/status"),
            ("GET", "/api/incidents"),
            ("GET", "/api/inventory/products"),
            ("POST", "/api/inventory/orders/outbound"),
            ("GET", "/api/auth/me"),
        ]
        for method, path in denied:
            with self.subTest(method=method, path=path):
                with self.assertRaises(HTTPException) as raised:
                    _enforce_mcp_identity_access(self.user, method, path)
                self.assertEqual(raised.exception.status_code, 403)

    def test_regular_user_policy_is_unchanged(self) -> None:
        self.user.role = UserRole.USER
        _enforce_mcp_identity_access(self.user, "POST", "/api/incidents")

    def test_incident_writer_is_limited_to_ticket_writes(self) -> None:
        self.user.role = UserRole.MCP_INCIDENT_WRITER
        for method, path in [
            ("POST", "/api/incidents"),
            ("PATCH", "/api/incidents/42/status"),
        ]:
            with self.subTest(method=method, path=path):
                _enforce_mcp_identity_access(self.user, method, path)
        for method, path in [
            ("GET", "/api/incidents/42"),
            ("PATCH", "/api/incidents/42"),
            ("POST", "/api/inventory/orders/outbound"),
        ]:
            with self.subTest(method=method, path=path):
                with self.assertRaises(HTTPException) as raised:
                    _enforce_mcp_identity_access(self.user, method, path)
                self.assertEqual(raised.exception.status_code, 403)


if __name__ == "__main__":
    unittest.main()
