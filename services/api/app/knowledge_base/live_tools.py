"""Support ticket and inventory tools through the authenticated Nexova MCP server."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

import httpx
from pydantic import TypeAdapter, ValidationError

from app.incidents.manager_models import Incident

from .tool_contracts import (
    AmbiguousProduct,
    InventoryLookup,
    InventoryResult,
    LookupFailure,
    ProductById,
    ProductByName,
    ProductBySku,
    TicketFound,
    TicketCreate,
    TicketLookup,
    TicketResult,
    TicketStatusChange,
)

logger = logging.getLogger(__name__)
MCP_SERVER_NAME = "nexova_support"
MCP_AGENT_SCOPES = "incidents:read incidents:create incidents:status inventory:read"
TOKEN_REQUEST_TIMEOUT_SECONDS = 3.0
DEFAULT_MCP_TIMEOUT_SECONDS = 30.0
DEFAULT_MCP_DISCOVERY_TIMEOUT_SECONDS = 30.0
_TOKEN_REFRESH_MARGIN_SECONDS = 30.0

_cached_access_token: str | None = None
_token_expires_at = 0.0
_token_lock = asyncio.Lock()
_cached_tools_key: tuple[str, str] | None = None
_cached_tools: dict[str, Any] = {}
_tool_discovery_lock = asyncio.Lock()
_inventory_result_adapter = TypeAdapter(InventoryResult)


class _MCPCallError(Exception):
    def __init__(self, outcome: str):
        super().__init__(outcome)
        self.outcome = outcome


def _setting(name: str) -> str:
    return os.environ.get(name, "").strip()


def _is_https_or_local(url: str) -> bool:
    try:
        parsed = urlsplit(url)
        return parsed.scheme == "https" or (
            parsed.scheme == "http"
            and parsed.hostname in {"localhost", "127.0.0.1", "::1", "host.docker.internal"}
        )
    except ValueError:
        return False


def _timeout_seconds() -> float:
    try:
        value = float(os.environ.get("SUPPORT_MCP_TIMEOUT_SECONDS", DEFAULT_MCP_TIMEOUT_SECONDS))
    except (TypeError, ValueError):
        return DEFAULT_MCP_TIMEOUT_SECONDS
    return value if 0 < value <= 30 else DEFAULT_MCP_TIMEOUT_SECONDS


def _discovery_timeout_seconds() -> float:
    try:
        value = float(os.environ.get(
            "SUPPORT_MCP_DISCOVERY_TIMEOUT_SECONDS",
            DEFAULT_MCP_DISCOVERY_TIMEOUT_SECONDS,
        ))
    except (TypeError, ValueError):
        return DEFAULT_MCP_DISCOVERY_TIMEOUT_SECONDS
    return value if 0 < value <= 60 else DEFAULT_MCP_DISCOVERY_TIMEOUT_SECONDS


async def _get_agent_token() -> str:
    global _cached_access_token, _token_expires_at

    token_url = _setting("SUPPORT_MCP_TOKEN_URL")
    client_id = _setting("SUPPORT_MCP_CLIENT_ID") or "nexova-support-agent"
    client_secret = _setting("SUPPORT_MCP_CLIENT_SECRET")
    if not token_url or not client_secret or not _is_https_or_local(token_url):
        raise _MCPCallError("unavailable")

    now = time.monotonic()
    if _cached_access_token and _token_expires_at - _TOKEN_REFRESH_MARGIN_SECONDS > now:
        return _cached_access_token

    async with _token_lock:
        now = time.monotonic()
        if _cached_access_token and _token_expires_at - _TOKEN_REFRESH_MARGIN_SECONDS > now:
            return _cached_access_token
        try:
            async with asyncio.timeout(TOKEN_REQUEST_TIMEOUT_SECONDS):
                async with httpx.AsyncClient(
                    timeout=TOKEN_REQUEST_TIMEOUT_SECONDS,
                    follow_redirects=False,
                    trust_env=False,
                ) as client:
                    response = await client.post(
                        token_url,
                        data={
                            "grant_type": "client_credentials",
                            "client_id": client_id,
                            "client_secret": client_secret,
                            "scope": MCP_AGENT_SCOPES,
                        },
                    )
        except (TimeoutError, httpx.TimeoutException) as exc:
            raise _MCPCallError("timeout") from exc
        except (httpx.RequestError, httpx.InvalidURL) as exc:
            raise _MCPCallError("unavailable") from exc

        if response.status_code in (401, 403):
            raise _MCPCallError("access_denied")
        if response.status_code != 200:
            raise _MCPCallError("unavailable")
        try:
            payload = response.json()
            access_token = payload["access_token"]
            expires_in = float(payload["expires_in"])
            if not isinstance(access_token, str) or not access_token or expires_in <= 0:
                raise ValueError("Invalid token response")
        except (KeyError, TypeError, ValueError) as exc:
            raise _MCPCallError("invalid_response") from exc

        _cached_access_token = access_token
        _token_expires_at = time.monotonic() + expires_in
        return access_token


def _new_mcp_client(server_url: str, access_token: str, *, timeout: float | None = None):
    # Imported lazily so RAG-only deployments do not need a live MCP connection
    # merely to import or run the knowledge graph.
    from langchain_mcp_adapters.client import MultiServerMCPClient

    return MultiServerMCPClient(
        {
            MCP_SERVER_NAME: {
                "transport": "streamable_http",
                "url": server_url,
                "headers": {"Authorization": f"Bearer {access_token}"},
                "timeout": timeout if timeout is not None else _timeout_seconds(),
            }
        },
        handle_tool_errors=False,
    )


async def _get_mcp_tool(name: str, server_url: str, access_token: str):
    global _cached_tools_key, _cached_tools

    key = (server_url, access_token)
    if _cached_tools_key == key:
        return _cached_tools.get(name)

    async with _tool_discovery_lock:
        if _cached_tools_key != key:
            try:
                async with asyncio.timeout(_discovery_timeout_seconds()):
                    client = _new_mcp_client(
                        server_url,
                        access_token,
                        timeout=_discovery_timeout_seconds(),
                    )
                    tools = await client.get_tools(server_name=MCP_SERVER_NAME)
            except _MCPCallError:
                raise
            except Exception as exc:
                raise _MCPCallError(_error_outcome(exc)) from exc
            _cached_tools_key = key
            _cached_tools = {tool.name: tool for tool in tools}
        return _cached_tools.get(name)


def _error_outcome(error: BaseException) -> str:
    if isinstance(error, (TimeoutError, asyncio.TimeoutError, httpx.TimeoutException)):
        return "timeout"
    message = str(error).upper()
    if "NOT_FOUND" in message or "404" in message:
        return "not_found"
    if "INVALID_STATUS_TRANSITION" in message:
        return "invalid_transition"
    if "INVALID_ARGUMENTS" in message or "422" in message:
        return "invalid_arguments"
    if any(marker in message for marker in ("401", "403", "UNAUTHORIZED", "INSUFFICIENT_SCOPE")):
        return "access_denied"
    return "unavailable"


def _structured_payload(value: Any) -> object:
    """Extract structured content across the adapter's 0.3.x result shape."""
    candidates = list(value) if isinstance(value, tuple) else [value]
    for candidate in candidates:
        artifact = getattr(candidate, "artifact", None)
        structured = getattr(artifact, "structured_content", None)
        if structured is None and isinstance(artifact, Mapping):
            structured = artifact.get("structured_content")
        if structured is not None:
            return structured
        if isinstance(candidate, Mapping):
            structured = candidate.get("structured_content", candidate)
            if structured is not None:
                return structured

    for candidate in candidates:
        content = getattr(candidate, "content", candidate)
        if isinstance(content, str):
            try:
                return json.loads(content)
            except ValueError:
                continue
        if isinstance(content, list):
            text = "\n".join(
                item.get("text", "") if isinstance(item, Mapping)
                else getattr(item, "text", "")
                for item in content
            )
            try:
                return json.loads(text)
            except ValueError:
                continue
    raise _MCPCallError("invalid_response")


async def _invoke_mcp_tool(name: str, arguments: dict[str, object]) -> object:
    server_url = _setting("SUPPORT_MCP_URL")
    if not server_url or not _is_https_or_local(server_url):
        raise _MCPCallError("unavailable")
    access_token = await _get_agent_token()

    tool = await _get_mcp_tool(name, server_url, access_token)
    if tool is None:
        raise _MCPCallError("invalid_response")
    try:
        async with asyncio.timeout(_timeout_seconds()):
            result = await tool.ainvoke(arguments)
            if getattr(result, "status", None) == "error":
                raise _MCPCallError(_error_outcome(RuntimeError(str(getattr(result, "content", "")))))
            return _structured_payload(result)
    except _MCPCallError:
        raise
    except BaseException as exc:
        if isinstance(exc, (KeyboardInterrupt, SystemExit, asyncio.CancelledError)):
            raise
        raise _MCPCallError(_error_outcome(exc)) from exc


async def _lookup(name: str, arguments: dict[str, object]) -> object | LookupFailure:
    try:
        result = await _invoke_mcp_tool(name, arguments)
    except _MCPCallError as exc:
        logger.info("support_mcp_lookup tool=%s outcome=%s", name, exc.outcome)
        return LookupFailure(outcome=exc.outcome)
    return result


async def lookup_ticket(request: TicketLookup) -> TicketResult:
    payload = await _lookup("get_incident", {"incident_id": request.incident_id})
    if isinstance(payload, LookupFailure):
        return payload
    try:
        incident = Incident.model_validate(payload, strict=False)
        if incident.id != request.incident_id:
            logger.info("support_mcp_lookup tool=get_incident outcome=invalid_response")
            return LookupFailure(outcome="invalid_response")
        logger.info("support_mcp_lookup tool=get_incident outcome=found")
        return TicketFound(
            incident_id=incident.id,
            status=incident.status,
            title=incident.title,
            description=incident.description,
            origin=incident.origin,
            category=incident.category,
            created_at=incident.created_at,
            updated_at=incident.updated_at,
        )
    except (ValidationError, TypeError, ValueError):
        logger.info("support_mcp_lookup tool=get_incident outcome=invalid_response")
        return LookupFailure(outcome="invalid_response")


async def _write_ticket(name: str, arguments: dict[str, object], expected_id: int | None = None) -> TicketResult:
    try:
        payload = await _invoke_mcp_tool(name, arguments)
    except _MCPCallError as exc:
        logger.info("support_mcp_write tool=%s outcome=%s", name, exc.outcome)
        return LookupFailure(outcome=exc.outcome)
    try:
        incident = Incident.model_validate(payload, strict=False)
        if expected_id is not None and incident.id != expected_id:
            raise ValueError("The MCP tool returned a different incident ID")
        logger.info("support_mcp_write tool=%s outcome=success", name)
        return TicketFound(
            incident_id=incident.id,
            status=incident.status,
            title=incident.title,
            description=incident.description,
            origin=incident.origin,
            category=incident.category,
            created_at=incident.created_at,
            updated_at=incident.updated_at,
        )
    except (ValidationError, TypeError, ValueError):
        logger.info("support_mcp_write tool=%s outcome=invalid_response", name)
        return LookupFailure(outcome="invalid_response")


async def create_ticket(request: TicketCreate) -> TicketResult:
    """Create one ticket after the local router has identified an explicit request."""
    return await _write_ticket("create_incident", request.model_dump())


async def update_ticket_status(request: TicketStatusChange) -> TicketResult:
    """Change only the requested ticket status; the Incident Manager validates transitions."""
    return await _write_ticket(
        "update_incident_status",
        {"incident_id": request.incident_id, "status": request.status},
        expected_id=request.incident_id,
    )


async def lookup_inventory(request: InventoryLookup) -> InventoryResult:
    if isinstance(request, ProductById):
        arguments = {"asset_id": request.asset_id}
    elif isinstance(request, ProductBySku):
        arguments = {"sku": request.sku}
    elif isinstance(request, ProductByName):
        arguments = {"name": request.name}
    else:
        return LookupFailure(outcome="invalid_response")

    payload = await _lookup("get_inventory_stock", arguments)
    if isinstance(payload, LookupFailure):
        return payload
    try:
        # JSON APIs may encode an integral quantity as `0` rather than `0.0`.
        result = _inventory_result_adapter.validate_python(payload, strict=False)
    except (ValidationError, TypeError, ValueError):
        logger.info("support_mcp_lookup tool=get_inventory_stock outcome=invalid_response")
        return LookupFailure(outcome="invalid_response")
    logger.info(
        "support_mcp_lookup tool=get_inventory_stock outcome=%s",
        result.outcome,
    )
    return result
