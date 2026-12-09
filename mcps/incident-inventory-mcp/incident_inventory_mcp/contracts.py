"""Public MCP contracts, aligned with the API's Incident and Inventory models."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class IncidentCreate(StrictInput):
    title: str = Field(min_length=1, max_length=120, description="Short incident title")
    description: str = Field(min_length=1, description="Incident details")
    category: Literal[
        "technical_failure", "process_error", "client_complaint", "candidate_issue",
        "staff_issue", "sla_breach", "data_quality", "other",
    ]
    origin: Literal["customer", "branch", "internal"]
    branch: Literal["central", "valencia_operations", "miami_office", "remote"]
    status: Literal["open", "in_progress", "resolved", "discarded"] = "open"


class StatusUpdate(StrictInput):
    status: Literal["open", "in_progress", "resolved", "discarded"]


class InventoryLookup(StrictInput):
    asset_id: int | None = Field(default=None, gt=0, description="Numeric inventory product ID")
    sku: str | None = Field(default=None, min_length=1, description="Exact product SKU")
    name: str | None = Field(default=None, min_length=1, description="Exact product name")

    def selected_key(self) -> tuple[str, int | str]:
        values = [(key, value) for key, value in self.model_dump().items() if value is not None]
        if len(values) != 1:
            raise ValueError("Provide exactly one of asset_id, sku or name")
        key, value = values[0]
        if isinstance(value, str) and not value.strip():
            raise ValueError(f"{key} cannot be blank")
        return key, value
