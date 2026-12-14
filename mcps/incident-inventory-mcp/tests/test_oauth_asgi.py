import asyncio
import json
import unittest

import httpx
from mcpauth.types import AuthInfo

from incident_inventory_mcp.auth import create_mcp_auth
from incident_inventory_mcp.config import Settings
from incident_inventory_mcp.server import MAX_MCP_REQUEST_BYTES, ScopeHTTPGate, create_app


class OAuthASGITests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.settings = Settings(
            "https://id.example.invalid/realms/test", "nexova-support-mcp",
            "https://mcp.example.invalid/mcp", "http://api.example.invalid",
            "mcp-user", "secret",
        )

    async def test_resource_metadata_is_public_and_mcp_requires_bearer(self):
        app = create_app(self.settings, api=object())
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            metadata = await client.get("/.well-known/oauth-protected-resource/mcp")
            denied = await client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        self.assertEqual(metadata.status_code, 200)
        self.assertEqual(metadata.json()["resource"], self.settings.mcp_public_url)
        self.assertEqual(denied.status_code, 401)
        self.assertIn("resource_metadata=", denied.headers.get("www-authenticate", ""))

    async def test_insufficient_tool_scope_is_http_403(self):
        auth = create_mcp_auth(self.settings, ["incidents:read"])
        auth._context_var.set(AuthInfo(
            token="not-logged", issuer=self.settings.keycloak_issuer, client_id="agent-client",
            scopes=["incidents:read"], subject="service-subject", audience=self.settings.mcp_audience,
            claims={},
        ))
        reached_app = False

        async def downstream(scope, receive, send):
            nonlocal reached_app
            reached_app = True

        gate = ScopeHTTPGate(downstream, auth, self.settings.mcp_public_url)
        request = {
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "create_incident", "arguments": {}},
        }
        sent = []
        messages = [{"type": "http.request", "body": json.dumps(request).encode(), "more_body": False}]

        async def receive():
            return messages.pop(0)

        async def send(message):
            sent.append(message)

        await gate({"type": "http", "method": "POST", "path": "/mcp"}, receive, send)
        self.assertFalse(reached_app)
        self.assertEqual(sent[0]["status"], 403)
        self.assertIn(b"insufficient_scope", dict(sent[0]["headers"])[b"www-authenticate"])

    async def test_oversized_mcp_body_is_rejected_before_downstream(self):
        auth = create_mcp_auth(self.settings, [])
        reached_app = False

        async def downstream(scope, receive, send):
            nonlocal reached_app
            reached_app = True

        gate = ScopeHTTPGate(downstream, auth, self.settings.mcp_public_url)
        body = b"x" * (MAX_MCP_REQUEST_BYTES + 1)
        messages = [{"type": "http.request", "body": body, "more_body": False}]
        sent = []

        async def receive():
            return messages.pop(0)

        async def send(message):
            sent.append(message)

        await gate({"type": "http", "method": "POST", "path": "/mcp"}, receive, send)
        self.assertFalse(reached_app)
        self.assertEqual(sent[0]["status"], 413)
        self.assertIn(b"request_too_large", sent[1]["body"])


if __name__ == "__main__":
    unittest.main()
