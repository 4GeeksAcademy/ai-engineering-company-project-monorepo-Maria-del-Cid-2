from __future__ import annotations

from typing import Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator

DepartmentId = Literal["seleccion", "capacitacion", "soporte"]


class RFPClassification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="before")
    @classmethod
    def normalize_classifier_payload(cls, value):
        if not isinstance(value, dict):
            return value

        payload = dict(value)
        aliases = {
            "cliente": "client_name", "nombre_cliente": "client_name",
            "headquarters": "client_hq", "client_headquarters": "client_hq",
            "location": "client_hq", "sede": "client_hq",
            "services_requested": "services", "requested_services": "services",
            "servicios_solicitados": "services", "servicios": "services",
            "volumes": "requested_volumes", "volumenes": "requested_volumes",
            "fecha_limite": "deadline", "budget_reference": "reference_budget",
            "presupuesto_referencia": "reference_budget",
            "relevant_excerpts": "relevant_extracts", "extractos_relevantes": "relevant_extracts",
            "extracts_relevant": "relevant_extracts", "extracts": "relevant_extracts",
            "extractos_por_departamento": "relevant_extracts",
        }
        for alias, canonical in aliases.items():
            if alias in payload:
                payload.setdefault(canonical, payload.pop(alias))

        headquarters = payload.get("client_hq")
        if headquarters not in (None, "Espa\u00f1a", "Miami/EE. UU."):
            payload["client_hq"] = None

        services = payload.get("services")
        if isinstance(services, dict):
            if any(not isinstance(enabled, bool) for enabled in services.values()):
                raise ValueError("Service flags must be booleans")
            payload["services"] = [name for name, enabled in services.items() if enabled]

        volumes = payload.get("requested_volumes")
        if isinstance(volumes, str):
            payload["requested_volumes"] = {"general": volumes}
        elif isinstance(volumes, dict):
            payload["requested_volumes"] = {
                key: str(item) if isinstance(item, (int, float)) and not isinstance(item, bool) else item
                for key, item in volumes.items()
            }

        extracts = payload.get("relevant_extracts")
        if isinstance(extracts, list):
            normalized = {}
            departments = {
                "seleccion": "seleccion", "selecci\u00f3n": "seleccion", "selection": "seleccion",
                "talent selection operations": "seleccion", "worker de talent selection operations": "seleccion",
                "recursos humanos": "seleccion", "rrhh": "seleccion",
                "capacitacion": "capacitacion", "capacitaci\u00f3n": "capacitacion",
                "training": "capacitacion", "corporate training": "capacitacion",
                "worker de corporate training": "capacitacion", "formacion": "capacitacion",
                "formaci\u00f3n": "capacitacion", "soporte": "soporte", "support": "soporte",
                "customer support": "soporte", "customer support outsourcing": "soporte",
                "worker de customer support outsourcing": "soporte",
            }
            for item in extracts:
                if not isinstance(item, dict):
                    raise ValueError("Each extract must be an object")
                department = item.get("department") or item.get("departamento")
                text = item.get("text") or item.get("extract") or item.get("texto")
                key = departments.get(str(department).strip().lower())
                if key is None or not isinstance(text, str) or not text.strip():
                    raise ValueError("Extract has unsupported department or missing text")
                normalized.setdefault(key, []).append(text.strip())
            payload["relevant_extracts"] = normalized

        extracts = payload.get("relevant_extracts")
        if isinstance(extracts, dict):
            department_names = {
                "seleccion": "seleccion", "selecci\u00f3n": "seleccion", "selection": "seleccion",
                "capacitacion": "capacitacion", "capacitaci\u00f3n": "capacitacion", "training": "capacitacion",
                "soporte": "soporte", "support": "soporte",
            }
            normalized = {}
            for department, items in extracts.items():
                key = department_names.get(str(department).strip().lower())
                if key is None:
                    raise ValueError("Extract has unsupported department")
                normalized[key] = items if isinstance(items, list) else [items]
            payload["relevant_extracts"] = normalized
        return payload

    is_valid_rfp: bool
    discard_reason: str | None = None
    client_name: str | None = None
    client_hq: Literal["Espa\u00f1a", "Miami/EE. UU."] | None = None
    services: list[DepartmentId] = Field(default_factory=list)
    requested_volumes: dict[str, str | None] = Field(default_factory=dict)
    deadline: str | None = None
    reference_budget: str | None = None
    relevant_extracts: dict[str, list[str]] = Field(default_factory=dict)


class DepartmentKeyAspects(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="before")
    @classmethod
    def normalize_department_id(cls, value):
        if isinstance(value, dict):
            payload = dict(value)
            aliases = {
                "talent_selection_operations": "seleccion",
                "corporate_training": "capacitacion",
                "customer_support": "soporte",
                "customer_support_outsourcing": "soporte",
                "recursos_humanos": "seleccion",
                "formacion_corporativa": "capacitacion",
                "worker_de_talent_selection_operations": "seleccion",
                "worker_de_corporate_training": "capacitacion",
                "worker_de_customer_support_outsourcing": "soporte",
                "worker_de_customer_support_outsourcing": "soporte",
            }
            department = payload.get("department_id")
            normalized = str(department).strip().lower().replace(" ", "_").replace("-", "_")
            if normalized in aliases:
                payload["department_id"] = aliases[normalized]
            return payload
        return value

    department_id: DepartmentId
    key_aspects: dict[str, str | None]
    missing_information: list[str] = Field(default_factory=list)


class SalesSynthesis(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requested_summary: str
    questions_for_sales: list[str] = Field(default_factory=list)
    workstreams: list[dict[str, str | None]] = Field(default_factory=list)
