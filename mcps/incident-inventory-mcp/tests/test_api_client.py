import base64
import json
import time
import unittest

import httpx

from incident_inventory_mcp.api_client import APIError, NexovaAPI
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


if __name__ == "__main__":
    unittest.main()
