"""Local intent routing: operational questions never need a model to select a tool."""

import re
from dataclasses import dataclass
from typing import Literal

from .tool_contracts import InventoryLookup, ProductById, ProductByName, ProductBySku, TicketLookup


@dataclass(frozen=True)
class RequestPart:
    source: Literal["rag", "ticket", "inventory", "clarify"]
    text: str
    selector: TicketLookup | InventoryLookup | None = None


_TICKET = r"\b(?:tickets?|incidencias?|incidentes?)\b"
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
