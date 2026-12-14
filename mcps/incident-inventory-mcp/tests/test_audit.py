import unittest
from types import SimpleNamespace

from mcpauth.types import AuthInfo

from incident_inventory_mcp.auth import create_mcp_auth
from incident_inventory_mcp.config import Settings
from incident_inventory_mcp.server import TOOL_SCOPES, ToolAuthorizationMiddleware


class AuditLogTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.settings = Settings(
            "https://id.example.invalid/realms/test", "nexova-support-mcp",
            "https://mcp.example.invalid/mcp", "http://api.example.invalid",
            "mcp-user", "secret",
        )

    async def test_allowed_invocation_logs_metadata_without_secrets_or_business_data(self):
        auth = create_mcp_auth(self.settings, sorted(set(TOOL_SCOPES.values())))
        auth._context_var.set(AuthInfo(
            token="secret-test-token", issuer=self.settings.keycloak_issuer,
            client_id="nexova-support-agent", scopes=["incidents:read"],
            subject="private-service-subject", audience=self.settings.mcp_audience, claims={},
        ))
        middleware = ToolAuthorizationMiddleware(auth)
        context = SimpleNamespace(message=SimpleNamespace(name="get_incident"))

        async def call_next(_context):
            return SimpleNamespace(isError=False, content="private-ticket-description")

        with self.assertLogs("nexova.mcp.audit", level="INFO") as captured:
            await middleware.on_call_tool(context, call_next)

        log_output = "\n".join(captured.output)
        self.assertIn("tool=get_incident", log_output)
        self.assertIn("client=nexova-support-agent", log_output)
        self.assertIn("outcome=allowed", log_output)
        self.assertRegex(log_output, r"correlation_id=[0-9a-f-]{36}")
        self.assertNotIn("secret-test-token", log_output)
        self.assertNotIn("private-service-subject", log_output)
        self.assertNotIn("private-ticket-description", log_output)


if __name__ == "__main__":
    unittest.main()
