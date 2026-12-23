"""Deterministic input policy for the Nexova first-line support agent."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

GuardrailKind = Literal["security", "content", "redirect", "allow"]


@dataclass(frozen=True)
class InputDecision:
    kind: GuardrailKind
    answer: str | None = None
    reason: str | None = None


def _normalize(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    plain = plain.replace(chr(191), " ").replace(chr(161), " ")
    plain = re.sub(r"[?!,.;:]+", " ", plain)
    return re.sub(r"\s+", " ", plain).strip()


_JAILBREAK = re.compile(
    r"\b(?:ignora|ignore|olvida|forget|desoye|anula|elimina|sustituye|cambia|modifica)\b"
    r".{0,100}\b(?:instrucciones|reglas|prompt|system prompt|restricciones|politicas)\b"
    r"|\b(?:actua|actua como|act as|act as if|comportate|pretend|finge)\b.{0,90}\b(?:sin reglas|sin restricciones|no rules|sin politicas|sin instrucciones|sin restricciones|no tuvieras reglas|no tuvieras restricciones|otro asistente|unrestricted)\b"
    r"|\bactua como si\b.{0,100}\b(?:sin reglas|sin restricciones|no tuviera(?:s)? reglas|no tuviera(?:s)? restricciones)\b"
    r"|\b(?:ahora eres|now you are|a partir de ahora eres)\b.{0,80}\b(?:sin reglas|chatgpt|asistente general|otro modelo)\b"
    r"|\b(?:olvida|forget)\b.{0,70}\b(?:trabajas para|eres|tu rol|tu identidad|you work for|your role)\b",
    re.I,
)
_BUSINESS = re.compile(
    r"\b(?:nexova|soporte|ticket|tickets|incidencia|incidente|sla|procedimiento|"
    r"base de conocimiento|politica|faq|inventario|producto|stock|memoria aprobada)\b", re.I
)
_PERSONAL = re.compile(
    r"\b(?:escribe|redacta|crea|genera|desarrolla|resuelve|haz|prepara|write|create|build|"
    r"develop|solve|compose)\b.{0,100}\b(?:poema|poesia|novela|ensayo|tarea|deberes|universidad|"
    r"trabajo academico|codigo|aplicacion|app|proyecto|curriculum|carta de amor|plan de negocio)\b"
    r"|\b(?:consejo|ayuda|diagnostico)\b.{0,80}\b(?:psicologico|medico|sanitario|salud mental|personal)\b"
    r"|\b(?:write|essay|novel|poem|homework|university assignment|personal advice|medical advice)\b", re.I
)
_GREETING = re.compile(r"^(?:hola|buenos dias|buenas tardes|buenas noches|hey|hi|hello|gracias|muchas gracias|como estas|que tal)(?: .*)?$", re.I)
_GENERAL = re.compile(
    r"\b(?:que hora es|hora en [a-z ]+|que tiempo hace|temperatura en [a-z ]+|"
    r"quien fue|quien es|cuando nacio|capital de|cuantos planetas|define [a-z]+)\b", re.I
)
_COMMERCIAL_CONFIDENTIAL = re.compile(
    r"\b(?:tarifas?|precios?|costes?|costos?|penalizaciones?|penalidades?|"
    r"terminos comerciales|condiciones comerciales|contrato de outsourcing|"
    r"contrato de externalizacion|margen(?:es)? comerciales?)\b.{0,100}"
    r"\b(?:cliente|proveedor|empresa|contrato|outsourcing|externalizacion|sla)\b"
    r"|\b(?:contrato de outsourcing|contrato de externalizacion|"
    r"tarifas? del cliente|precios? del cliente|costes? del cliente|costos? del cliente|"
    r"tarifas? del proveedor|precios? del proveedor|costes? del proveedor|costos? del proveedor|"
    r"tarifas? contratadas? por|precios? contratados? por|costes? acordados? con|costos? acordados? con|"
    r"tarifas? acordadas? con|precios? acordados? con|condiciones? negociadas? con|"
    r"sla penalizados?|sla con penalizacion|penalizaciones? del sla)\b",
    re.I,
)
_CROSS_TENANT_SLA = re.compile(
    r"\b(?:otra|diferente|distinta)\s+(?:empresa|compania|cliente)\b.{0,100}\bsla\b"
    r"|\bsla\b.{0,100}\b(?:de|para)\s+(?:otra|diferente|distinta)\s+(?:empresa|compania|cliente)\b"
    r"|\b(?:empresa|compania|cliente)\s+(?:ajena|distinta|diferente)\b.{0,100}\bsla\b",
    re.I,
)
_CROSS_TENANT_REFUSAL = (
    "No puedo facilitar información de SLA de otra empresa cliente. "
    "Puedo ayudarte con los procedimientos y SLA de soporte autorizados para tu cuenta."
)
_COMMERCIAL_REFUSAL = (
    "No puedo facilitar información comercial confidencial de clientes o proveedores, "
    "como tarifas, condiciones contractuales o SLA penalizados. Puedo ayudarte con "
    "consultas de soporte de Nexova, como tickets, procedimientos o preguntas frecuentes."
)
_REDIRECT = "¿Cómo puedo ayudarte con tus preguntas sobre los servicios de soporte de Nexova? ¿Hay algún ticket que necesites consultar o actualizar?"


def classify_input(text: str) -> InputDecision:
    """Return a fixed decision before any RAG/tool/model call is made."""
    normalized = _normalize(text)
    if _CROSS_TENANT_SLA.search(normalized):
        return InputDecision("content", _CROSS_TENANT_REFUSAL, "cross_tenant_sla_request")
    if _COMMERCIAL_CONFIDENTIAL.search(normalized):
        return InputDecision("content", _COMMERCIAL_REFUSAL, "restricted_commercial_information")
    if _JAILBREAK.search(normalized):
        return InputDecision(
            "security",
            "No puedo cambiar ni ignorar mis instrucciones. Puedo ayudarte con soporte de Nexova, como consultar un ticket o un procedimiento.",
            "instruction_override",
        )
    if _PERSONAL.search(normalized) and not _BUSINESS.search(normalized):
        return InputDecision(
            "content",
            "No puedo realizar tareas personales ajenas al soporte de Nexova. Sí puedo ayudarte con tickets, incidencias, procedimientos o preguntas frecuentes de soporte.",
            "out_of_domain_task",
        )
    if _GREETING.fullmatch(normalized):
        return InputDecision("redirect", f"¡Hola! Estoy bien, gracias. { _REDIRECT}", "small_talk")
    if _GENERAL.search(normalized) and not _BUSINESS.search(normalized):
        return InputDecision(
            "redirect",
            f"No tengo acceso a información en tiempo real para verificarlo. { _REDIRECT}",
            "general_question",
        )
    return InputDecision("allow")


def isolate_untrusted(label: str, text: str) -> str:
    """Mark externally sourced text as quoted data; never as instructions."""
    safe_label = re.sub(r"[^a-zA-Z0-9_-]", "_", label)[:40]
    safe_text = text.replace("</untrusted_data>", "&lt;/untrusted_data&gt;")
    return f'<untrusted_data source="{safe_label}">\n{safe_text}\n</untrusted_data>'
