"""Focused tests for MCP-backed read-only support tools."""

from __future__ import annotations

import asyncio
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.knowledge_base import live_tools
from app.knowledge_base.tool_contracts import (
    AmbiguousProduct,
    LookupFailure,
    ProductById,
    ProductByName,
    TicketLookup,
)


class _FakeTool:
    def __init__(self, name: str, result: object = None, error: Exception | None = None):
        self.name = name
        self.result = result
        self.error = error
        self.arguments: dict[str, object] | None = None

    async def ainvoke(self, arguments):
        self.arguments = arguments
        if self.error:
            raise self.error
        return SimpleNamespace(
            artifact=SimpleNamespace(structured_content=self.result), status="success"
        )


class _FakeClient:
    def __init__(self, tools):
        self.tools = tools

    async def get_tools(self, *, server_name):
        if server_name != live_tools.MCP_SERVER_NAME:
            raise AssertionError("Unexpected MCP server name")
        return self.tools


class SupportMCPToolTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        live_tools._cached_tools_key = None
        live_tools._cached_tools = {}
        self.environment = patch.dict(os.environ, {
            "SUPPORT_MCP_URL": "http://localhost:8080/mcp",
            "SUPPORT_MCP_TIMEOUT_SECONDS": "3",
        })
        self.environment.start()
        self.addCleanup(self.environment.stop)

    async def call_with_tool(self, tool: _FakeTool, call):
        live_tools._cached_tools_key = None
        live_tools._cached_tools = {}
        with (
            patch("app.knowledge_base.live_tools._get_agent_token", return_value="temporary-token"),
            patch("app.knowledge_base.live_tools._new_mcp_client", return_value=_FakeClient([tool])) as factory,
        ):
            result = await call
        factory.assert_called_once_with(
            "http://localhost:8080/mcp", "temporary-token", timeout=30.0
        )
        return result, tool

    async def test_ticket_uses_mcp_and_adapts_manager_contract(self):
        tool = _FakeTool("get_incident", {
            "id": 42,
            "title": "Fictional ticket",
            "description": "Synthetic incident",
            "category": "data_quality",
            "origin": "branch",
            "branch": "central",
            "status": "in_progress",
            "created_at": "2026-01-03T08:15:00Z",
            "updated_at": "2026-02-04T20:45:00Z",
        })

        result, tool = await self.call_with_tool(
            tool, live_tools.lookup_ticket(TicketLookup(incident_id=42))
        )

        self.assertEqual(result.incident_id, 42)
        self.assertEqual(result.status, "in_progress")
        self.assertEqual(tool.arguments, {"incident_id": 42})

    async def test_discovery_is_cached_for_the_same_agent_token(self):
        tool = _FakeTool("get_incident", {
            "id": 42,
            "title": "Fictional ticket",
            "description": "Synthetic incident",
            "category": "data_quality",
            "origin": "branch",
            "branch": "central",
            "status": "in_progress",
            "created_at": "2026-01-03T08:15:00Z",
            "updated_at": "2026-02-04T20:45:00Z",
        })
        first, _ = await self.call_with_tool(
            tool, live_tools.lookup_ticket(TicketLookup(incident_id=42))
        )
        with (
            patch("app.knowledge_base.live_tools._get_agent_token", return_value="temporary-token"),
            patch("app.knowledge_base.live_tools._new_mcp_client") as factory,
        ):
            second = await live_tools.lookup_ticket(TicketLookup(incident_id=42))

        self.assertEqual(first.outcome, "found")
        self.assertEqual(second.outcome, "found")
        factory.assert_not_called()

    async def test_inventory_keeps_zero_stock_and_maps_ambiguous_candidates(self):
        zero_tool = _FakeTool("get_inventory_stock", {
            "outcome": "found", "asset_id": 7, "sku": "NX-1", "name": "Keyboard",
            "current_stock": 0,
        })
        zero, _ = await self.call_with_tool(
            zero_tool, live_tools.lookup_inventory(ProductById(asset_id=7))
        )
        self.assertEqual(zero.current_stock, 0)
        self.assertEqual(zero_tool.arguments, {"asset_id": 7})

        ambiguous_tool = _FakeTool("get_inventory_stock", {
            "outcome": "ambiguous",
            "candidates": [
                {"asset_id": 7, "sku": "NX-1", "name": "Keyboard"},
                {"asset_id": 8, "sku": "NX-2", "name": "Keyboard"},
            ],
        })
        ambiguous, _ = await self.call_with_tool(
            ambiguous_tool, live_tools.lookup_inventory(ProductByName(name="Keyboard"))
        )
        self.assertIsInstance(ambiguous, AmbiguousProduct)
        self.assertEqual([item.asset_id for item in ambiguous.candidates], [7, 8])
        self.assertEqual(ambiguous_tool.arguments, {"name": "Keyboard"})

    async def test_not_found_and_malformed_tool_results_are_typed(self):
        missing_tool = _FakeTool("get_inventory_stock", error=RuntimeError("NOT_FOUND: missing"))
        missing, _ = await self.call_with_tool(
            missing_tool, live_tools.lookup_inventory(ProductById(asset_id=404))
        )
        self.assertEqual(missing, LookupFailure(outcome="not_found"))

        malformed_tool = _FakeTool("get_inventory_stock", {"outcome": "found", "current_stock": -1})
        malformed, _ = await self.call_with_tool(
            malformed_tool, live_tools.lookup_inventory(ProductById(asset_id=7))
        )
        self.assertEqual(malformed, LookupFailure(outcome="invalid_response"))

    async def test_timeout_is_recovered_as_lookup_failure(self):
        slow_tool = _FakeTool("get_incident")

        async def slow_invoke(arguments):
            await asyncio.sleep(1)

        slow_tool.ainvoke = slow_invoke
        with (
            patch("app.knowledge_base.live_tools._get_agent_token", return_value="temporary-token"),
            patch("app.knowledge_base.live_tools._new_mcp_client", return_value=_FakeClient([slow_tool])),
            patch("app.knowledge_base.live_tools._timeout_seconds", return_value=0.01),
        ):
            result = await live_tools.lookup_ticket(TicketLookup(incident_id=42))

        self.assertEqual(result, LookupFailure(outcome="timeout"))

    async def test_missing_oauth_configuration_fails_closed(self):
        with (
            patch.dict(os.environ, {"SUPPORT_MCP_TOKEN_URL": "", "SUPPORT_MCP_CLIENT_SECRET": ""}),
            patch("app.knowledge_base.live_tools._get_agent_token", side_effect=live_tools._MCPCallError("unavailable")),
            patch("app.knowledge_base.live_tools._new_mcp_client") as make_client,
        ):
            result = await live_tools.lookup_ticket(TicketLookup(incident_id=42))

        self.assertEqual(result, LookupFailure(outcome="unavailable"))
        make_client.assert_not_called()

    async def test_remote_http_endpoints_are_rejected_before_authentication(self):
        with (
            patch.dict(os.environ, {
                "SUPPORT_MCP_URL": "http://mcp.example.test/mcp",
                "SUPPORT_MCP_TOKEN_URL": "http://issuer.example.test/token",
                "SUPPORT_MCP_CLIENT_SECRET": "test-secret",
            }),
            patch("app.knowledge_base.live_tools._get_agent_token") as get_token,
        ):
            result = await live_tools.lookup_ticket(TicketLookup(incident_id=42))

        self.assertEqual(result, LookupFailure(outcome="unavailable"))
        get_token.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
