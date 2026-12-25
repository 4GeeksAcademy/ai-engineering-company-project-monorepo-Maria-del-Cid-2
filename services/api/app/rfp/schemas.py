from __future__ import annotations

from typing import Any, Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator

DepartmentId = Literal["seleccion", "capacitacion", "soporte"]


def _canonical_department(value: object) -> str | None:
    """Map known Spanish/English department labels to stable internal IDs."""
    import re
    import unicodedata

    label = unicodedata.normalize("NFKD", str(value).strip().lower())
    label = "".join(char for char in label if not unicodedata.combining(char))
    label = re.sub(r"[^a-z0-9]+", " ", label).strip()
    compact = f" {label} "
    aliases = {
        "seleccion": ("seleccion", "selection", "talent selection", "human resources", "recursos humanos", "rrhh"),
        "capacitacion": ("capacitacion", "training", "corporate training", "formacion"),
        "soporte": ("soporte", "support", "customer support", "outsourcing support"),
    }
    matches = [
        department
        for department, terms in aliases.items()
        if any(f" {term} " in compact for term in terms)
    ]
    return matches[0] if len(matches) == 1 else None


def _normalize_headquarters(value: object) -> str | None:
    """Map explicit cities/regions to the two supported headquarters; never guess."""
    import re
    import unicodedata

    if value is None:
        return None
    label = unicodedata.normalize("NFKD", str(value).strip().lower())
    label = "".join(char for char in label if not unicodedata.combining(char))
    label = re.sub(r"[^a-z0-9]+", " ", label).strip()
    spain = {"espana", "spain", "madrid", "barcelona", "valencia", "sevilla", "bilbao", "malaga", "zaragoza", "alicante", "murcia", "granada", "palma", "pais vasco", "cataluna", "andalucia", "comunidad de madrid"}
    miami = {"miami", "miami florida", "miami fl", "miami usa", "miami us", "miami ee uu", "miami estados unidos", "miami florida usa"}
    if label in spain:
        return "Espa\u00f1a"
    if label in miami:
        return "Miami/EE. UU."
    return None


def _volume_to_text(value: object) -> str | None:
    """Convert structured volume values to concise text without losing labels."""
    if value is None:
        return None
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, (int, float, str)):
        return str(value)
    if isinstance(value, list):
        parts = [_volume_to_text(item) for item in value]
        return "; ".join(part for part in parts if part is not None)
    if isinstance(value, dict):
        parts = []
        for label, item in value.items():
            text = _volume_to_text(item)
            if text is not None:
                parts.append(f"{text} {label}" if isinstance(item, (int, float)) and not isinstance(item, bool) else f"{label}: {text}")
        return "; ".join(parts)
    return str(value)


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
            "alcance": "scope", "scope_summary": "scope",
            "presupuesto_referencia": "reference_budget",
            "relevant_excerpts": "relevant_extracts", "extractos_relevantes": "relevant_extracts",
            "extracts_relevant": "relevant_extracts", "extracts": "relevant_extracts",
            "extractos_por_departamento": "relevant_extracts",
        }
        for alias, canonical in aliases.items():
            if alias in payload:
                payload.setdefault(canonical, payload.pop(alias))

        payload["client_hq"] = _normalize_headquarters(payload.get("client_hq"))

        services = payload.get("services")
        if isinstance(services, dict):
            if any(not isinstance(enabled, bool) for enabled in services.values()):
                raise ValueError("Service flags must be booleans")
            services = [name for name, enabled in services.items() if enabled]
        if isinstance(services, str):
            services = [services]
        if isinstance(services, list):
            normalized_services = []
            for service in services:
                canonical = _canonical_department(service)
                if canonical is None:
                    raise ValueError("Unsupported requested service")
                if canonical not in normalized_services:
                    normalized_services.append(canonical)
            payload["services"] = normalized_services

        volumes = payload.get("requested_volumes")
        if volumes is None:
            payload["requested_volumes"] = {}
        elif isinstance(volumes, str):
            payload["requested_volumes"] = {"general": volumes}
        elif isinstance(volumes, dict):
            payload["requested_volumes"] = {
                str(key): _volume_to_text(item) for key, item in volumes.items()
            }

        extracts = payload.get("relevant_extracts")
        if isinstance(extracts, list):
            normalized = {}
            for item in extracts:
                if not isinstance(item, dict):
                    # Optional evidence must not invalidate an otherwise usable classification.
                    continue
                department = item.get("department") or item.get("departamento") or item.get("department_id")
                text = item.get("text") or item.get("extract") or item.get("texto")
                key = _canonical_department(department)
                if key is None or not isinstance(text, str) or not text.strip():
                    continue
                normalized.setdefault(key, []).append(text.strip())
            payload["relevant_extracts"] = normalized

        extracts = payload.get("relevant_extracts")
        if isinstance(extracts, dict):
            normalized = {}
            for department, items in extracts.items():
                key = _canonical_department(department)
                if key is None:
                    # Optional evidence; canonical services determine worker execution.
                    continue
                values = items if isinstance(items, list) else [items]
                valid_values = [item.strip() for item in values if isinstance(item, str) and item.strip()]
                if valid_values:
                    normalized.setdefault(key, []).extend(valid_values)
            payload["relevant_extracts"] = normalized

        return payload

    is_valid_rfp: bool
    discard_reason: str | None = None
    client_name: str | None = None
    scope: str | None = None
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
                "talent_selection": "seleccion",
                "talent_selection_operation": "seleccion",
                "talent_selection_operations": "seleccion",
                "seleccion": "seleccion",
                "selection": "seleccion",
                "corporate_training": "capacitacion",
                "customer_support": "soporte",
                "customer_support_outsourcing": "soporte",
                "recursos_humanos": "seleccion",
                "formacion_corporativa": "capacitacion",
                "worker_de_talent_selection": "seleccion",
                "worker_de_talent_selection_operation": "seleccion",
                "worker_de_talent_selection_operations": "seleccion",
                "worker_de_seleccion": "seleccion",
                "worker_de_corporate_training": "capacitacion",
                "worker_de_customer_support": "soporte",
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
    workstreams: list[dict[str, Any]] = Field(default_factory=list)
