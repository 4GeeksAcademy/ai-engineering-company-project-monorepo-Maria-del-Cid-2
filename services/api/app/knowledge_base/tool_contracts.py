"""Inputs and minimal results for live, read-only support lookups."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.incidents.manager_models import (
    IncidentCategory,
    IncidentCreate,
    IncidentOrigin,
    IncidentStatus,
)


class ToolContract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


PositiveId = Annotated[int, Field(gt=0)]
NonBlank = Annotated[str, Field(min_length=1)]


class TicketLookup(ToolContract):
    incident_id: PositiveId


class TicketCreate(IncidentCreate):
    """Validated fields for an explicitly requested Incident Manager ticket."""


class TicketStatusChange(ToolContract):
    incident_id: PositiveId
    status: IncidentStatus


class ProductById(ToolContract):
    asset_id: PositiveId


class ProductBySku(ToolContract):
    sku: NonBlank


class ProductByName(ToolContract):
    name: NonBlank


InventoryLookup = ProductById | ProductBySku | ProductByName


class TicketFound(ToolContract):
    outcome: Literal["found"] = "found"
    incident_id: PositiveId
    status: IncidentStatus
    title: NonBlank
    description: NonBlank
    origin: IncidentOrigin
    category: IncidentCategory
    created_at: datetime
    updated_at: datetime


class ProductIdentity(ToolContract):
    asset_id: PositiveId
    sku: NonBlank
    name: NonBlank


class StockFound(ProductIdentity):
    outcome: Literal["found"] = "found"
    current_stock: float = Field(allow_inf_nan=False)


class AmbiguousProduct(ToolContract):
    outcome: Literal["ambiguous"] = "ambiguous"
    candidates: list[ProductIdentity] = Field(min_length=2)


class LookupFailure(ToolContract):
    outcome: Literal[
        "not_found", "access_denied", "timeout", "unavailable", "invalid_response",
        "invalid_arguments", "invalid_transition",
    ]


TicketResult = TicketFound | LookupFailure
InventoryResult = StockFound | AmbiguousProduct | LookupFailure
