"""Authenticated, read-only HTTP tools for the support graph."""

import asyncio
import os
from collections.abc import Callable
from typing import TypeVar

import httpx
from pydantic import SecretStr

from app.incidents.manager_models import Incident
from app.inventory.schemas import AssetWithStockResponse

from .tool_contracts import (
    AmbiguousProduct, InventoryLookup, InventoryResult, LookupFailure, ProductById,
    ProductBySku, ProductIdentity, StockFound, TicketFound, TicketLookup, TicketResult,
)

TOOL_TIMEOUT_SECONDS = 3.0
T = TypeVar("T")


async def _read(
    path: str, token: SecretStr, decode: Callable[[object], T], *,
    params: dict[str, str] | None = None,
) -> T | LookupFailure:
    if not token.get_secret_value().strip():
        return LookupFailure(outcome="access_denied")
    try:
        async with asyncio.timeout(TOOL_TIMEOUT_SECONDS):
            async with httpx.AsyncClient(
                base_url=os.environ.get("SUPPORT_API_BASE_URL", "http://127.0.0.1:8000"),
                timeout=TOOL_TIMEOUT_SECONDS, follow_redirects=False, trust_env=False,
            ) as client:
                response = await client.get(
                    path, params=params,
                    headers={
                        "Authorization": f"Bearer {token.get_secret_value()}",
                        "Cache-Control": "no-cache, no-store",
                    },
                )
    except (TimeoutError, httpx.TimeoutException):
        return LookupFailure(outcome="timeout")
    except (httpx.RequestError, httpx.InvalidURL):
        return LookupFailure(outcome="unavailable")

    if response.status_code in (401, 403):
        return LookupFailure(outcome="access_denied")
    if response.status_code == 404:
        return LookupFailure(outcome="not_found")
    if response.status_code != 200:
        return LookupFailure(outcome="unavailable")
    try:
        return decode(response.json())
    except ValueError:
        return LookupFailure(outcome="invalid_response")


async def lookup_ticket(request: TicketLookup, *, token: SecretStr) -> TicketResult:
    def decode(payload: object) -> TicketFound:
        incident = Incident.model_validate(payload, strict=False)
        if incident.id != request.incident_id:
            raise ValueError("Unexpected incident ID")
        return TicketFound(
            incident_id=incident.id, status=incident.status, title=incident.title,
            description=incident.description, origin=incident.origin, category=incident.category,
            created_at=incident.created_at, updated_at=incident.updated_at,
        )

    return await _read(f"/api/incidents/{request.incident_id}", token, decode)


async def lookup_inventory(request: InventoryLookup, *, token: SecretStr) -> InventoryResult:
    def decode(payload: object) -> InventoryResult:
        if isinstance(request, ProductById):
            asset = AssetWithStockResponse.model_validate(payload, strict=True)
            if asset.id != request.asset_id:
                raise ValueError("Unexpected asset ID")
        else:
            if not isinstance(payload, list):
                raise ValueError("Expected inventory matches")
            if not payload:
                return LookupFailure(outcome="not_found")
            assets = [AssetWithStockResponse.model_validate(row, strict=True) for row in payload]
            if len(assets) > 1:
                return AmbiguousProduct(candidates=[
                    ProductIdentity(asset_id=item.id, name=item.name, sku=item.sku)
                    for item in assets
                ])
            asset = assets[0]
        return StockFound(
            asset_id=asset.id, sku=asset.sku, name=asset.name, current_stock=asset.current_stock
        )

    if isinstance(request, ProductById):
        return await _read(f"/api/inventory/products/{request.asset_id}", token, decode)
    params = (
        {"field": "sku", "value": request.sku} if isinstance(request, ProductBySku)
        else {"field": "name", "value": request.name}
    )
    return await _read("/api/inventory/products/lookup", token, decode, params=params)
