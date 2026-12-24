from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

DepartmentId = Literal["seleccion", "capacitacion", "soporte"]


class RFPClassification(BaseModel):
    model_config = ConfigDict(extra="forbid")
    is_valid_rfp: bool
    discard_reason: str | None = None
    client_name: str | None = None
    client_hq: Literal["España", "Miami/EE. UU."] | None = None
    services: list[DepartmentId] = Field(default_factory=list)
    requested_volumes: dict[str, str | None] = Field(default_factory=dict)
    deadline: str | None = None
    reference_budget: str | None = None
    relevant_extracts: dict[str, list[str]] = Field(default_factory=dict)


class DepartmentKeyAspects(BaseModel):
    model_config = ConfigDict(extra="forbid")
    department_id: DepartmentId
    key_aspects: dict[str, str | None]
    missing_information: list[str] = Field(default_factory=list)


class SalesSynthesis(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requested_summary: str
    questions_for_sales: list[str] = Field(default_factory=list)
    workstreams: list[dict[str, str | None]] = Field(default_factory=list)
