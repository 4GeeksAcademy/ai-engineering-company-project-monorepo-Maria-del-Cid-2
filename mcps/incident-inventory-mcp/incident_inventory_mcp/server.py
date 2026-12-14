"""MCP service, OAuth resource-server setup, tools, and invocation audit."""

from __future__ import annotations

import logging
import uuid
from typing import Annotated, Any
from urllib.parse import urlparse

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.middleware import Middleware, MiddlewareContext
from mcpauth import MCPAuth
from pydantic import Field
from starlette.applications import Starlette
from starlette.routing import Mount
from starlette.types import ASGIApp, Receive, Scope, Send

from .api_client import APIError, NexovaAPI, NexovaIncidentWriter
from .auth import create_mcp_auth
from .config import Settings
from .contracts import (
    IncidentCreate,
    IncidentCategory,
    IncidentOrigin,
    IncidentBranch,
    IncidentStatus,
    InventoryLookup,
    InventoryResponseError,
    StatusUpdate,
    normalize_inventory_stock,
)

logger = logging.getLogger("nexova.mcp.audit")

TOOL_SCOPES = {
    "get_incident": "incidents:read",
    "create_incident": "incidents:create",
    "update_incident_status": "incidents:status",
    "get_inventory_stock": "inventory:read",
}
PUBLIC_TOOLS = frozenset(TOOL_SCOPES)
MAX_MCP_REQUEST_BYTES = 64 * 1024


class ToolAuthorizationMiddleware(Middleware):
    """Hide unauthorized tools and recheck permission on every invocation."""

    def __init__(self, auth: MCPAuth):
        self.auth = auth

    def _identity(self) -> tuple[str, set[str]]:
        info = self.auth.auth_info
        if info is None:
            return "unverified", set()
        return info.client_id or info.subject, set(info.scopes)

    async def on_list_tools(self, context: MiddlewareContext, call_next):
        tools = await call_next(context)
        _, scopes = self._identity()
        return [
            tool for tool in tools
            if tool.name in PUBLIC_TOOLS and TOOL_SCOPES[tool.name] in scopes
        ]

    async def on_call_tool(self, context: MiddlewareContext, call_next):
        name = getattr(context.message, "name", "")
        client, scopes = self._identity()
        correlation_id = str(uuid.uuid4())
        if name == "write_inventory":
            logger.info(
                "mcp_tool_invocation tool=%s client=%s outcome=denied code=INVENTORY_READ_ONLY correlation_id=%s",
                name, client, correlation_id,
            )
            raise ToolError("INVENTORY_READ_ONLY: inventory is read-only through this MCP service")
        required_scope = TOOL_SCOPES.get(name)
        if required_scope is None:
            logger.info(
                "mcp_tool_invocation tool=%s client=%s outcome=denied code=INVALID_ARGUMENTS correlation_id=%s",
                name or "unknown", client, correlation_id,
            )
            raise ToolError("INVALID_ARGUMENTS: unknown tool")
        if required_scope not in scopes:
            logger.info(
                "mcp_tool_invocation tool=%s client=%s outcome=denied code=FORBIDDEN correlation_id=%s",
                name, client, correlation_id,
            )
            raise ToolError(f"FORBIDDEN: {required_scope} is required")
        try:
            result = await call_next(context)
        except Exception as exc:
            code = exc.code if isinstance(exc, APIError) else "TOOL_ERROR"
            logger.info(
                "mcp_tool_invocation tool=%s client=%s outcome=error code=%s correlation_id=%s",
                name, client, code, correlation_id,
            )
            raise
        is_error = bool(getattr(result, "isError", False))
        logger.info(
            "mcp_tool_invocation tool=%s client=%s outcome=%s code=%s correlation_id=%s",
            name, client, "error" if is_error else "allowed",
            "TOOL_ERROR" if is_error else "OK", correlation_id,
        )
        return result


class ScopeHTTPGate:
    """Return OAuth HTTP 403 for denied tool scopes after mcpauth verifies JWT."""

    def __init__(self, app: ASGIApp, auth: MCPAuth, resource: str):
        self.app = app
        self.auth = auth
        self.resource = resource

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("method") != "POST":
            await self.app(scope, receive, send)
            return
        body_messages: list[dict[str, Any]] = []
        body = bytearray()
        while True:
            message = await receive()
            body_messages.append(message)
            body.extend(message.get("body", b""))
            if len(body) > MAX_MCP_REQUEST_BYTES:
                payload = b'{"error":"request_too_large","max_bytes":65536}'
                await send({
                    "type": "http.response.start", "status": 413,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(payload)).encode()),
                    ],
                })
                await send({"type": "http.response.body", "body": payload})
                return
            if not message.get("more_body", False):
                break

        required: list[tuple[str, str]] = []
        try:
            import json

            decoded = json.loads(body)
            requests = decoded if isinstance(decoded, list) else [decoded]
            for item in requests:
                if not isinstance(item, dict) or item.get("method") != "tools/call":
                    continue
                params = item.get("params")
                tool_name = params.get("name") if isinstance(params, dict) else None
                tool_scope = TOOL_SCOPES.get(tool_name)
                if tool_scope:
                    required.append((tool_name, tool_scope))
        except (ValueError, TypeError):
            pass

        if required:
            client, scopes = ToolAuthorizationMiddleware(self.auth)._identity()
            denied = [(name, needed) for name, needed in required if needed not in scopes]
            if denied:
                tool_name, needed = denied[0]
                correlation_id = str(uuid.uuid4())
                logger.info(
                    "mcp_tool_invocation tool=%s client=%s outcome=denied code=FORBIDDEN correlation_id=%s",
                    tool_name, client, correlation_id,
                )
                path = urlparse(self.resource).path
                metadata_url = (
                    f"{urlparse(self.resource).scheme}://{urlparse(self.resource).netloc}"
                    f"/.well-known/oauth-protected-resource{path}"
                )
                challenge = (
                    'Bearer error="insufficient_scope", '
                    f'scope="{needed}", resource_metadata="{metadata_url}"'
                )
                payload = (
                    '{"error":"insufficient_scope","error_description":"Required scope is missing"}'
                ).encode()
                await send({
                    "type": "http.response.start", "status": 403,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(payload)).encode()),
                        (b"www-authenticate", challenge.encode()),
                    ],
                })
                await send({"type": "http.response.body", "body": payload})
                return

        replay_index = 0

        async def replay_receive():
            nonlocal replay_index
            if replay_index < len(body_messages):
                message = body_messages[replay_index]
                replay_index += 1
                return message
            return await receive()

        await self.app(scope, replay_receive, send)


def create_app(
    settings: Settings | None = None, api: NexovaAPI | None = None,
    writer: NexovaIncidentWriter | None = None,
) -> Starlette:
    settings = settings or Settings.from_env()
    auth = create_mcp_auth(settings, sorted(set(TOOL_SCOPES.values())))
    api = api or NexovaAPI(settings)
    writer = writer or NexovaIncidentWriter(settings)
    mcp = FastMCP("Nexova Incident and Inventory")
    mcp.add_middleware(ToolAuthorizationMiddleware(auth))

    @mcp.tool
    async def get_incident(incident_id: int) -> dict[str, Any]:
        """Read an Incident Manager ticket by its numeric ID.

        Requires incidents:read. Example: incident_id=42001. Returns the current
        status and fields used by the support agent; it does not change the ticket.
        """
        if incident_id <= 0:
            raise ToolError("INVALID_ARGUMENTS: incident_id must be a positive integer")
        try:
            return await api.request("GET", f"/api/incidents/{incident_id}")
        except APIError as exc:
            raise ToolError(f"{exc.code}: {exc.message}") from exc

    @mcp.tool
    async def create_incident(
        title: Annotated[str, Field(min_length=1, max_length=120)],
        description: Annotated[str, Field(min_length=1, max_length=4000)],
        category: IncidentCategory, origin: IncidentOrigin, branch: IncidentBranch,
        status: IncidentStatus = "open",
    ) -> dict[str, Any]:
        """Create an Incident Manager ticket. Requires incidents:create.

        Required fields: title, description, category, origin and branch. Status
        defaults to open. Categories: technical_failure, process_error,
        client_complaint, candidate_issue, staff_issue, sla_breach, data_quality,
        other. Origins: customer, branch, internal. Branches: central,
        valencia_operations, miami_office, remote. Example values must be fictional.
        This writes a ticket once and is never automatically retried.
        """
        try:
            payload = IncidentCreate(
                title=title, description=description, category=category, origin=origin,
                branch=branch, status=status,
            )
        except Exception as exc:
            raise ToolError(f"INVALID_ARGUMENTS: {exc}") from exc
        try:
            return await writer.request("POST", "/api/incidents", json=payload.model_dump())
        except APIError as exc:
            raise ToolError(f"{exc.code}: {exc.message}") from exc

    @mcp.tool
    async def update_incident_status(incident_id: int, status: IncidentStatus) -> dict[str, Any]:
        """Change only a ticket's status. Requires incidents:status.

        incident_id is the numeric Incident Manager ID. Allowed statuses are
        open, in_progress, resolved and discarded. The API validates transitions.
        Example: incident_id=42001, status="in_progress". This write is not retried.
        """
        if incident_id <= 0:
            raise ToolError("INVALID_ARGUMENTS: incident_id must be a positive integer")
        try:
            payload = StatusUpdate(status=status)
        except Exception as exc:
            raise ToolError(f"INVALID_ARGUMENTS: {exc}") from exc
        try:
            return await writer.request(
                "PATCH", f"/api/incidents/{incident_id}/status", json=payload.model_dump()
            )
        except APIError as exc:
            raise ToolError(f"{exc.code}: {exc.message}") from exc

    @mcp.tool
    async def get_inventory_stock(
        asset_id: int | None = None,
        sku: Annotated[str | None, Field(min_length=1, max_length=128)] = None,
        name: Annotated[str | None, Field(min_length=1, max_length=200)] = None,
    ) -> Any:
        """Read current inventory stock by numeric product ID, exact SKU or name.

        Requires inventory:read. Provide exactly one argument. A stock value of
        zero is a valid result. No match returns NOT_FOUND; multiple name/SKU
        matches return AMBIGUOUS with candidate IDs. Examples: asset_id=812,
        sku="DEMO-CHAIR", or name="Demo folding chair".
        """
        try:
            request = InventoryLookup(asset_id=asset_id, sku=sku, name=name)
            field, value = request.selected_key()
        except Exception as exc:
            raise ToolError(f"INVALID_ARGUMENTS: {exc}") from exc
        if field == "asset_id":
            path, params = f"/api/inventory/products/{value}", None
        else:
            path, params = "/api/inventory/products/lookup", {"field": field, "value": str(value)}
        try:
            payload = await api.request("GET", path, params=params)
        except APIError as exc:
            raise ToolError(f"{exc.code}: {exc.message}") from exc
        try:
            return normalize_inventory_stock(payload)
        except InventoryResponseError as exc:
            raise ToolError(f"{exc.code}: {exc}") from exc

    @mcp.tool(name="write_inventory")
    async def _reject_inventory_write(asset_id: int, quantity: float) -> None:
        """Always rejected; inventory is read-only through this service."""
        raise ToolError("INVENTORY_READ_ONLY: inventory writes are not supported")

    mcp_app = mcp.http_app(path="/mcp", transport="streamable-http")
    mcp_app.add_middleware(ScopeHTTPGate, auth=auth, resource=settings.mcp_public_url)
    auth_middleware = auth.bearer_auth_middleware(
        "jwt", audience=settings.mcp_audience, required_scopes=None,
        leeway=0, resource=settings.mcp_public_url,
    )
    mcp_app.add_middleware(auth_middleware)
    metadata_routes = auth.resource_metadata_router().routes
    app = Starlette(
        routes=[*metadata_routes, Mount("/", app=mcp_app)],
        lifespan=mcp_app.lifespan,
    )
    return app
