import unittest
from types import SimpleNamespace

from fastmcp.exceptions import ToolError
from mcpauth.types import AuthInfo

from incident_inventory_mcp.auth import create_mcp_auth
from incident_inventory_mcp.config import Settings
from incident_inventory_mcp.server import TOOL_SCOPES, ToolAuthorizationMiddleware


class PermissionMatrixTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.settings = Settings(
            "https://id.example.invalid/realms/test", "nexova-support-mcp",
            "https://mcp.example.invalid/mcp", "http://api.example.invalid",
            "mcp-user", "secret",
        )

    def _middleware(self, client_id: str, scopes: set[str]) -> ToolAuthorizationMiddleware:
        auth = create_mcp_auth(self.settings, sorted(set(TOOL_SCOPES.values())))
        auth._context_var.set(AuthInfo(
            token="test-token", issuer=self.settings.keycloak_issuer,
            client_id=client_id, scopes=sorted(scopes), subject=f"{client_id}-subject",
            audience=self.settings.mcp_audience, claims={},
        ))
        return ToolAuthorizationMiddleware(auth)

    async def test_agent_and_playground_list_and_call_permissions(self):
        matrix = {
            "nexova-support-agent": {
                "incidents:read", "incidents:create", "incidents:status", "inventory:read"
            },
            "mcp-playground-test": set(TOOL_SCOPES.values()),
        }
        registered_tools = [SimpleNamespace(name=name) for name in TOOL_SCOPES]

        for client_id, scopes in matrix.items():
            with self.subTest(client_id=client_id):
                middleware = self._middleware(client_id, scopes)

                async def list_next(_context):
                    return registered_tools

                visible = await middleware.on_list_tools(None, list_next)
                expected = {
                    name for name, required in TOOL_SCOPES.items() if required in scopes
                }
                self.assertEqual({tool.name for tool in visible}, expected)

                for name, required_scope in TOOL_SCOPES.items():
                    reached_tool = False
                    context = SimpleNamespace(message=SimpleNamespace(name=name))

                    async def call_next(_context):
                        nonlocal reached_tool
                        reached_tool = True
                        return SimpleNamespace(isError=False)

                    if required_scope in scopes:
                        await middleware.on_call_tool(context, call_next)
                        self.assertTrue(reached_tool)
                    else:
                        with self.assertRaises(ToolError):
                            await middleware.on_call_tool(context, call_next)
                        self.assertFalse(reached_tool)

    async def test_inventory_write_is_denied_even_with_all_scopes(self):
        middleware = self._middleware("mcp-playground-test", set(TOOL_SCOPES.values()))
        context = SimpleNamespace(message=SimpleNamespace(name="write_inventory"))
        reached_tool = False

        async def call_next(_context):
            nonlocal reached_tool
            reached_tool = True
            return SimpleNamespace(isError=False)

        with self.assertRaisesRegex(ToolError, "INVENTORY_READ_ONLY"):
            await middleware.on_call_tool(context, call_next)
        self.assertFalse(reached_tool)


if __name__ == "__main__":
    unittest.main()
