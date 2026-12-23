"""Local intent routing: operational questions never need a model to select a tool."""

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

from .tool_contracts import (
    InventoryLookup,
    ProductById,
    ProductByName,
    ProductBySku,
    TicketCreate,
    TicketLookup,
    TicketStatusChange,
)


@dataclass(frozen=True)
class RequestPart:
    source: Literal["rag", "ticket", "inventory", "create_ticket", "update_ticket", "clarify", "guardrail"]
    text: str
    selector: TicketLookup | InventoryLookup | TicketCreate | TicketStatusChange | None = None


_TICKET = r"\b(?:tickets?|incidencias?|incidentes?)\b"
_CREATE_TICKET = re.compile(
    rf"\b(?:crea|crear|registra|registrar)\b.{{0,50}}{_TICKET}", re.I
)
_UPDATE_TICKET = re.compile(
    rf"\b(?:cambia|cambiar|actualiza|actualizar|marca|marcar|pon|poner|pasa|pasar|"
    rf"mueve|mover|resuelve|resolver|descarta|descartar)\b.{{0,80}}{_TICKET}", re.I
)
_PRODUCT = r"\b(?:stock|existencias|inventario|unidades|disponibilidad|disponibles?|sku|productos?|quedan)\b"
_POLICY = r"\b(?:pol[ií]ticas?|procedimientos?|protocolos?|manual|documentaci[oó]n|sla|normativa|c[oó]mo se (?:abre|crea|gestiona|consulta|calcula)|c[oó]mo (?:puedo |debo )?(?:abrir|crear|gestionar|consultar|calcular))\b"
_MEMORY_SIGNAL = re.compile(
    r"\b(?:en realidad|correcci[oó]n|corrijo|corrige|ha cambiado|cambi[oó]|cambio|"
    r"actualizamos|se actualiz[oó]|desde este mes|a partir de|ya no|prefiere|"
    r"prefieren|siempre (?:pide|prefiere|requiere|escalan|va|debe|deben)|"
    r"suelen? (?:escalar|ir|preferir|pedir)|deben ir directos?|debe ir directo|"
    r"nuevo criterio)\b",
    re.IGNORECASE,
)
_ID = r"\s*(?:con\s+)?(?:(?:n[uú]mero|n[º°.]|id)\s*)?[:#-]?\s*([1-9]\d{0,17})(?![\w.-])"
_JOIN = re.compile(
    rf"[;?\n]+\s*(?:y\s+)?|\s+(?:y|adem[aá]s de)\s+(?=(?:(?:consulta|comprueba|revisa|dime)\s+)?(?:(?:el|la|los|las|del|de la)\s+)?"
    rf"(?:{_TICKET}|{_PRODUCT}|{_POLICY}|estado\b|qu[eé]\b|cu[aá]l|cu[aá]nt|hay\b|si\b|c[oó]mo\b|tarifas?\b|precios?\b))",
    re.I,
)


_TICKET_FIELDS = {
    "status": r"\bestado\b|c[oó]mo (?:est[aá]|va)\b",
    "title": r"\bt[ií]tulo\b|c[oó]mo se (?:titula|llama)\b|de qu[eé] (?:se )?trata\b",
    "description": r"\b(?:descripci[oó]n|describe|descr[ií]beme)\b|de qu[eé] (?:se )?trata\b|qu[eé] (?:pas[oó]|ocurri[oó])\b",
    "created_at": r"\b(?:creaci[oó]n|apertura|alta|cre[oó]|cread[oa]|abri[oó]|registr[oó])\b",
    "updated_at": r"\b(?:actualizaci[oó]n|actualiz[oó]|actualizad[oa]|modificaci[oó]n|modific[oó])\b|[uú]ltimo cambio\b",
    "origin": r"\borigen\b|de d[oó]nde (?:viene|procede)\b",
    "category": r"\bcategor[ií]a\b|\btipo (?:de|del) (?:ticket|incidencia|incidente)\b",
}


def ticket_fields(text: str) -> list[str]:
    if re.search(r"\b(?:detalles|ficha|resumen)\b|(?:toda la informaci[oó]n|todos los datos)\b", text, re.I):
        return list(_TICKET_FIELDS)
    return [key for key, pattern in _TICKET_FIELDS.items() if re.search(pattern, text, re.I)]


def _plain_text(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


_CREATE_FIELD_LABELS = (
    "title|t[ií]tulo|description|descripci[oó]n|category|categor[ií]a|origin|origen|"
    "branch|sede|sucursal"
)
_CREATE_FIELD_NAMES = {
    "title": "title", "titulo": "title",
    "description": "description", "descripcion": "description",
    "category": "category", "categoria": "category",
    "origin": "origin", "origen": "origin",
    "branch": "branch", "sede": "branch", "sucursal": "branch",
}
_CATEGORY_ALIASES = {
    "fallo tecnico": "technical_failure", "problema tecnico": "technical_failure",
    "error de proceso": "process_error", "reclamacion de cliente": "client_complaint",
    "incidencia de candidato": "candidate_issue", "incidencia de personal": "staff_issue",
    "incumplimiento de sla": "sla_breach", "calidad de datos": "data_quality", "otra": "other",
}
_ORIGIN_ALIASES = {"cliente": "customer", "sede": "branch", "interno": "internal"}
_BRANCH_ALIASES = {
    "valencia": "valencia_operations", "operaciones valencia": "valencia_operations",
    "miami": "miami_office", "oficina miami": "miami_office",
    "remoto": "remote", "central": "central",
}


def _create_ticket_from_text(text: str) -> TicketCreate | None:
    fields: dict[str, str] = {}
    for match in re.finditer(
        rf"(?<!\w)({_CREATE_FIELD_LABELS})\s*:\s*(.+?)"
        rf"(?=\s+(?:{_CREATE_FIELD_LABELS})\s*:|[;\n]|$)",
        text,
        re.I | re.S,
    ):
        field = _CREATE_FIELD_NAMES.get(_plain_text(match.group(1)))
        if field:
            fields[field] = match.group(2).strip(" ;,.:!?\n")
    if not {"title", "description", "category", "origin", "branch"}.issubset(fields):
        return None
    fields["category"] = _CATEGORY_ALIASES.get(_plain_text(fields["category"]), _plain_text(fields["category"]))
    fields["origin"] = _ORIGIN_ALIASES.get(_plain_text(fields["origin"]), _plain_text(fields["origin"]))
    fields["branch"] = _BRANCH_ALIASES.get(_plain_text(fields["branch"]), _plain_text(fields["branch"]))
    try:
        return TicketCreate.model_validate(fields)
    except ValueError:
        return None


_STATUS_ALIASES = {
    "abierto": "open", "abierta": "open", "open": "open",
    "en curso": "in_progress", "en progreso": "in_progress",
    "in progress": "in_progress", "in_progress": "in_progress",
    "resuelto": "resolved", "resuelta": "resolved", "resolved": "resolved",
    "descartado": "discarded", "descartada": "discarded", "discarded": "discarded",
}


def _status_from_text(text: str) -> str | None:
    normalized = _plain_text(text)
    matches = list(re.finditer(
        r"\b(?:en curso|en progreso|in progress|in_progress|abiert[oa]|open|"
        r"resuelt[oa]|resolved|descartad[oa]|discarded)\b",
        normalized,
    ))
    return _STATUS_ALIASES[matches[-1].group(0)] if matches else None


def _ticket_write_request(text: str) -> RequestPart | None:
    normalized = _plain_text(text)
    asks_how_to = bool(re.search(
        r"\b(?:como|how)\b.{0,35}\b(?:crear|abrir|registrar|cambiar|actualizar|modificar)\b",
        normalized,
    ))
    if _CREATE_TICKET.search(normalized) and not asks_how_to:
        return RequestPart("create_ticket", text, _create_ticket_from_text(text))
    if _UPDATE_TICKET.search(normalized) and not asks_how_to:
        ticket_id = re.search(_TICKET + _ID, text, re.I)
        status = _status_from_text(text)
        if status is None and re.search(r"\b(?:resuelve|resolver)\b", normalized):
            status = "resolved"
        elif status is None and re.search(r"\b(?:descarta|descartar)\b", normalized):
            status = "discarded"
        request = None
        if ticket_id and status:
            try:
                request = TicketStatusChange(incident_id=int(ticket_id[1]), status=status)
            except ValueError:
                pass
        return RequestPart("update_ticket", text, request)
    return None


def _classify(text: str) -> RequestPart:
    ticket = re.search(_TICKET, text, re.I)
    ticket_id = re.search(_TICKET + _ID, text, re.I)
    product = re.search(_PRODUCT, text, re.I)
    if re.search(_POLICY, text, re.I) and not ticket_id:
        return RequestPart("rag", text)
    if ticket:
        return RequestPart("ticket", text, TicketLookup(incident_id=int(ticket_id[1])) if ticket_id else None)
    if not product:
        return RequestPart("rag", text)

    sku = re.search(r"\bsku\s*[:#]?\s*[\"«']?([\w.-]+)", text, re.I)
    asset_id = re.search(r"\b(?:producto|art[ií]culo|id)" + _ID, text, re.I)
    quoted = re.search(r"""["«“']([^"»”']+)["»”']""", text)
    name = (
        re.search(r"\bproducto(?:\s+(?:llamado|denominado))?\s+(.+)", text, re.I)
        or re.search(r"\b(?:stock|existencias|unidades|inventario|disponibilidad)\s+(?:de|del)\s+(.+)", text, re.I)
        or re.search(r"\bcu[aá]nt[oa]s\s+(.+?)\s+(?:quedan|hay)\b", text, re.I)
        or re.search(r"\b(?:quedan|hay)\s+(.+)", text, re.I)
    )
    selector: InventoryLookup | None = None
    if sku and sku[1].rstrip("."):
        selector = ProductBySku(sku=sku[1].rstrip("."))
    elif asset_id:
        selector = ProductById(asset_id=int(asset_id[1]))
    elif quoted and quoted[1].strip():
        selector = ProductByName(name=quoted[1])
    elif name:
        value = re.split(r"\s+(?:disponibles?|en stock|quedan|hay|ahora|hoy)\b", name[1], flags=re.I)[0]
        value = re.sub(r"^(?:(?:el|la|los|las|producto)\s+)+", "", value.strip(), flags=re.I).strip(" ¿?.,!")
        if value and not re.fullmatch(r"(?:stock|inventario|existencias|unidades|productos?|sku|id|disponibles?)", value, re.I):
            selector = ProductByName(name=value)
    return RequestPart("inventory", text, selector)


def plan_sources(question: str) -> list[RequestPart]:
    write_request = _ticket_write_request(question)
    if write_request is not None:
        return [write_request]
    clauses = [s.strip(" ¿¡.,!") for s in _JOIN.split(question) if s.strip(" ¿¡.,!")]
    # Keep adjacent field requests attached to their ticket instead of sending
    # "cuál es su origen" to the document generator as a separate question.
    grouped: list[str] = []
    pending: list[str] = []
    for clause in clauses:
        if re.search(_TICKET, clause, re.I):
            grouped.append(" y ".join([*pending, clause]))
            pending.clear()
        elif ticket_fields(clause) and not re.search(rf"{_PRODUCT}|{_POLICY}|\b(?:precios?|tarifas?)\b", clause, re.I):
            if grouped and _classify(grouped[-1]).source == "ticket":
                grouped[-1] += f" y {clause}"
            else:
                pending.append(clause)
        else:
            grouped.extend([*pending, clause])
            pending.clear()
    grouped.extend(pending)
    parts: list[RequestPart] = []
    for text in grouped:
        # Likely support corrections and recurring rules use RAG's generation
        # call, which returns the answer and proposal together. A specific
        # ticket lookup remains a live MCP read and cannot become a reusable
        # memory candidate.
        has_ticket_id = re.search(_TICKET + _ID, text, re.I) is not None
        if _MEMORY_SIGNAL.search(text) and not has_ticket_id:
            part = RequestPart("rag", text)
        else:
            part = _classify(text)
        if part not in parts:
            parts.append(part)
    if not parts or all(p.source == "rag" for p in parts):
        return [RequestPart("rag", question)]
    if len(parts) > 5:
        return [RequestPart("clarify", "Divide la consulta en un máximo de cinco preguntas.")]
    rag_parts = [part for part in parts if part.source == "rag"]
    if len(rag_parts) > 1:
        first_rag_index = parts.index(rag_parts[0])
        merged_rag = RequestPart("rag", "\n".join(part.text for part in rag_parts))
        parts = [part for part in parts if part.source != "rag"]
        parts.insert(first_rag_index, merged_rag)
    return parts
