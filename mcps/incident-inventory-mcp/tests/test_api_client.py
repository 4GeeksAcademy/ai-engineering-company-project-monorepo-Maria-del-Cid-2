import base64
import json
import time
import unittest

import httpx

from incident_inventory_mcp.api_client import APIError, NexovaAPI, NexovaIncidentWriter
from incident_inventory_mcp.config import Settings


def _token() -> str:
    claims = base64.urlsafe_b64encode(json.dumps({"exp": time.time() + 3600}).encode()).decode().rstrip("=")
    return f"header.{claims}.signature"


class APIClientTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.requests = []
        self.settings = Settings(
            "https://id.example.invalid/realms/test", "nexova-support-mcp",
            "https://mcp.example.invalid/mcp", "http://api.example.invalid",
            "mcp-user", "secret",
            "mcp-writer", "writer-secret",
        )

    async def test_login_is_separate_and_write_is_sent_once(self):
        def handler(request):
            self.requests.append((request.method, request.url.path, request.content))
            if request.url.path == "/api/auth/login":
                return httpx.Response(200, json={"access_token": _token()})
            return httpx.Response(400, json={"field": "status", "message": "Transition not allowed"})

        async with httpx.AsyncClient(
            base_url=self.settings.api_base_url, transport=httpx.MockTransport(handler)
        ) as client:
            api = NexovaAPI(self.settings, client=client)
            with self.assertRaisesRegex(APIError, "Transition not allowed") as raised:
                await api.request("PATCH", "/api/incidents/42001/status", json={"status": "resolved"})
            self.assertEqual(raised.exception.code, "INVALID_STATUS_TRANSITION")
        self.assertEqual(
            [(method, path) for method, path, _ in self.requests],
            [("POST", "/api/auth/login"), ("PATCH", "/api/incidents/42001/status")],
        )
        submitted = json.loads(self.requests[1][2])
        self.assertEqual(submitted, {"status": "resolved"})

    async def test_incident_writes_use_the_separate_writer_identity(self):
        bodies = []

        def handler(request):
            if request.url.path == "/api/auth/login":
                from urllib.parse import parse_qsl

                payload = dict(parse_qsl(request.content.decode()))
                bodies.append((request.url.path, payload))
                return httpx.Response(200, json={"access_token": _token()})
            bodies.append((request.url.path, {}))
            return httpx.Response(201, json={"id": 42001, "status": "open"})

        async with httpx.AsyncClient(
            base_url=self.settings.api_base_url, transport=httpx.MockTransport(handler)
        ) as client:
            writer = NexovaIncidentWriter(self.settings, client=client)
            await writer.request("POST", "/api/incidents", json={"title": "Demo"})
        self.assertIn(("/api/auth/login", {"username": "mcp-writer", "password": "writer-secret"}), bodies)


if __name__ == "__main__":
    unittest.main()
