"""Public MCP contracts, aligned with the API's Incident and Inventory models."""

from __future__ import annotations

from typing import Literal, TypeAlias

from pydantic import BaseModel, ConfigDict, Field, ValidationError


IncidentCategory: TypeAlias = Literal[
    "technical_failure", "process_error", "client_complaint", "candidate_issue",
    "staff_issue", "sla_breach", "data_quality", "other",
]
IncidentOrigin: TypeAlias = Literal["customer", "branch", "internal"]
IncidentBranch: TypeAlias = Literal[
    "central", "valencia_operations", "miami_office", "remote",
]
IncidentStatus: TypeAlias = Literal["open", "in_progress", "resolved", "discarded"]


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class IncidentCreate(StrictInput):
    title: str = Field(min_length=1, max_length=120, description="Short incident title")
    description: str = Field(
        min_length=1, max_length=4000, description="Incident details (up to 4000 characters)"
    )
    category: IncidentCategory
    origin: IncidentOrigin
    branch: IncidentBranch
    status: IncidentStatus = "open"


class StatusUpdate(StrictInput):
    status: IncidentStatus


class InventoryLookup(StrictInput):
    asset_id: int | None = Field(default=None, gt=0, description="Numeric inventory product ID")
    sku: str | None = Field(
        default=None, min_length=1, max_length=128, description="Exact product SKU (up to 128 characters)"
    )
    name: str | None = Field(
        default=None, min_length=1, max_length=200, description="Exact product name (up to 200 characters)"
    )

    def selected_key(self) -> tuple[str, int | str]:
        values = [(key, value) for key, value in self.model_dump().items() if value is not None]
        if len(values) != 1:
            raise ValueError("Provide exactly one of asset_id, sku or name")
        key, value = values[0]
        if isinstance(value, str) and not value.strip():
            raise ValueError(f"{key} cannot be blank")
        return key, value


class _InventoryProduct(StrictInput):
    """Fields required from the API's AssetWithStockResponse for MCP output."""

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    id: int = Field(gt=0)
    sku: str = Field(min_length=1)
    name: str = Field(min_length=1)
    current_stock: float = Field(ge=0, allow_inf_nan=False)


class InventoryResponseError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def normalize_inventory_stock(payload: object) -> dict[str, object]:
    """Validate API stock data and return a stable found/ambiguous MCP result."""

    if isinstance(payload, list):
        if not payload:
            raise InventoryResponseError("NOT_FOUND", "No matching product")
        if len(payload) > 10:
            raise InventoryResponseError(
                "INVALID_UPSTREAM_RESPONSE", "Inventory lookup returned more than ten matches"
            )
        products_payload = payload
    else:
        products_payload = [payload]

    try:
        products = [_InventoryProduct.model_validate(item) for item in products_payload]
    except (ValidationError, TypeError) as exc:
        raise InventoryResponseError(
            "INVALID_UPSTREAM_RESPONSE", "Inventory API returned an invalid stock record"
        ) from exc

    if len(products) > 1:
        return {
            "outcome": "ambiguous",
            "candidates": [
                {"asset_id": item.id, "sku": item.sku, "name": item.name}
                for item in products
            ],
        }

    product = products[0]
    return {
        "outcome": "found",
        "asset_id": product.id,
        "sku": product.sku,
        "name": product.name,
        "current_stock": product.current_stock,
    }
