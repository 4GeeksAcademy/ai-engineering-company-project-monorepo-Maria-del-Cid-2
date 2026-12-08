import asyncio
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from openai import OpenAIError
from pydantic import SecretStr
from qdrant_client.http.exceptions import ApiException

from .documents import KnowledgeChunk
from .generation import generate_answer
from .retrieval import retrieve
from .live_tools import lookup_inventory, lookup_ticket
from .routing import RequestPart, plan_sources, ticket_fields
from .tool_contracts import AmbiguousProduct, LookupFailure, ProductById, ProductByName, ProductBySku, TicketLookup


_caller_token: ContextVar[SecretStr | None] = ContextVar("support_caller_token", default=None)


_trace_events: ContextVar[list[dict[str, Any]] | None] = ContextVar(
    "knowledge_graph_trace_events", default=None
)


def _record_node_event(node: str, phase: str, **details: Any) -> None:
    events = _trace_events.get()
    if events is not None:
        events.append({
            "sequence": len(events) + 1,
            "type": "node",
            "node": node,
            "phase": phase,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            **details,
        })


class KnowledgeState(TypedDict, total=False):
    """Minimal state passed between the knowledge-graph nodes."""

    question: str
    context_chunks: list[KnowledgeChunk]
    answer: str
    requests: list[RequestPart]
    parts: list[str]
    problem: str


def retrieve_context(state: KnowledgeState) -> KnowledgeState:
    """Retrieve relevant chunks for the input question."""
    _record_node_event("retrieve_context", "started")
    try:
        chunks = retrieve(state["question"])
    except Exception as exc:
        _record_node_event("retrieve_context", "failed", error_type=type(exc).__name__)
        raise
    _record_node_event("retrieve_context", "completed", result_count=len(chunks))
    events = _trace_events.get()
    if events is not None:
        events.append({
            "sequence": len(events) + 1,
            "type": "transition",
            "source": "retrieve_context",
            "target": "generate_response",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })
    return {"context_chunks": chunks}


def generate_response(state: KnowledgeState) -> KnowledgeState:
    """Generate an answer from the question and retrieved chunks."""
    _record_node_event("generate_response", "started")
    try:
        answer = generate_answer(
            state["question"], state.get("context_chunks", [])
        )
    except Exception as exc:
        _record_node_event("generate_response", "failed", error_type=type(exc).__name__)
        raise
    _record_node_event("generate_response", "completed")
    return {"answer": answer}


def _build_rag_graph():
    builder = StateGraph(KnowledgeState)
    builder.add_node("retrieve_context", retrieve_context)
    builder.add_node("generate_response", generate_response)
    builder.add_edge(START, "retrieve_context")
    builder.add_edge("retrieve_context", "generate_response")
    builder.add_edge("generate_response", END)
    return builder.compile()


_rag_graph = _build_rag_graph()


def _route(state: KnowledgeState) -> KnowledgeState:
    return {"requests": plan_sources(state["question"]), "parts": [], "problem": ""}


def _next_source(state: KnowledgeState) -> str:
    if not state["requests"]:
        return "compose"
    return state["requests"][0].source


def _success(state: KnowledgeState, answer: str) -> KnowledgeState:
    return {"requests": state["requests"][1:], "parts": [*state["parts"], answer], "problem": ""}


def _document_answer(state: KnowledgeState) -> KnowledgeState:
    try:
        result = _rag_graph.invoke({"question": state["requests"][0].text})
    except (OpenAIError, ApiException, RuntimeError, ValueError, OSError):
        if not state["parts"] and len(state["requests"]) == 1:
            raise
        return {"problem": "No he podido verificar la parte documental de la consulta."}
    return {
        **_success(state, result["answer"]),
        "context_chunks": [*state.get("context_chunks", []), *result.get("context_chunks", [])],
    }


_ERROR_MESSAGES = {
    "access_denied": "No tengo acceso para consultarlo con tu sesión.",
    "not_found": "No se ha encontrado el recurso solicitado.",
    "timeout": "El servicio no respondió a tiempo.",
    "unavailable": "El servicio no está disponible.",
    "invalid_response": "El servicio no devolvió datos que pueda verificar.",
}
_STATUS_NAMES = {
    "open": "abierto", "in_progress": "en curso", "resolved": "resuelto", "discarded": "descartado"
}
_ORIGIN_NAMES = {"customer": "Cliente", "branch": "Sede", "internal": "Interno"}
_CATEGORY_NAMES = {
    "technical_failure": "Fallo técnico", "process_error": "Error de proceso",
    "client_complaint": "Reclamación de cliente", "candidate_issue": "Incidencia de candidato",
    "staff_issue": "Incidencia de personal", "sla_breach": "Incumplimiento de SLA",
    "data_quality": "Calidad de datos", "other": "Otra",
}


async def _ticket_answer(state: KnowledgeState) -> KnowledgeState:
    selector = state["requests"][0].selector
    if not isinstance(selector, TicketLookup):
        return {"problem": "Indica el ID numérico del ticket que quieres consultar."}
    token = _caller_token.get()
    result = await lookup_ticket(selector, token=token) if token else LookupFailure(outcome="access_denied")
    if isinstance(result, LookupFailure):
        return {"problem": f"Ticket {selector.incident_id}: {_ERROR_MESSAGES[result.outcome]}"}
    fields = ticket_fields(state["requests"][0].text)
    if not fields or fields == ["status"]:
        return _success(state, f"El ticket {result.incident_id} está {_STATUS_NAMES[result.status]}.")
    values = {
        "status": f"Estado: {_STATUS_NAMES[result.status]}",
        "title": f"Título: {result.title}",
        "description": f"Descripción: {result.description}",
        "created_at": f"Creación: {result.created_at.isoformat(sep=' ', timespec='seconds')}",
        "updated_at": f"Última actualización: {result.updated_at.isoformat(sep=' ', timespec='seconds')}",
        "origin": f"Origen: {_ORIGIN_NAMES[result.origin]}",
        "category": f"Categoría: {_CATEGORY_NAMES[result.category]}",
    }
    return _success(state, "\n".join([f"Ticket {result.incident_id}", *(values[key] for key in fields)]))


async def _inventory_answer(state: KnowledgeState) -> KnowledgeState:
    selector = state["requests"][0].selector
    if not isinstance(selector, (ProductById, ProductBySku, ProductByName)):
        return {"problem": "Indica el ID, SKU o nombre del producto que quieres consultar."}
    token = _caller_token.get()
    result = await lookup_inventory(selector, token=token) if token else LookupFailure(outcome="access_denied")
    if isinstance(result, LookupFailure):
        return {"problem": f"Inventario: {_ERROR_MESSAGES[result.outcome]}"}
    if isinstance(result, AmbiguousProduct):
        candidates = "; ".join(f"{p.name} (ID {p.asset_id}, SKU {p.sku})" for p in result.candidates)
        return {"problem": f"Hay varias coincidencias: {candidates}. Indica el ID del producto."}
    quantity = int(result.current_stock) if result.current_stock.is_integer() else result.current_stock
    return _success(state, f"{result.name} (SKU {result.sku}): stock actual de {quantity} unidades.")


def _recover(state: KnowledgeState) -> KnowledgeState:
    return _success(state, state["problem"] or state["requests"][0].text)


def _after_read(state: KnowledgeState) -> str:
    return "recover" if state.get("problem") else _next_source(state)


def _compose(state: KnowledgeState) -> KnowledgeState:
    return {"answer": "\n".join(state["parts"])}


def _build_graph():
    builder = StateGraph(KnowledgeState)
    builder.add_node("route", _route)
    builder.add_node("rag", _document_answer)
    builder.add_node("ticket", _ticket_answer)
    builder.add_node("inventory", _inventory_answer)
    builder.add_node("recover", _recover)
    builder.add_node("compose", _compose)
    routes = {name: name for name in ("rag", "ticket", "inventory", "compose", "recover")}
    routes["clarify"] = "recover"
    builder.add_edge(START, "route")
    builder.add_conditional_edges("route", _next_source, routes)
    for source in ("rag", "ticket", "inventory"):
        builder.add_conditional_edges(source, _after_read, routes)
    builder.add_conditional_edges("recover", _next_source, routes)
    builder.add_edge("compose", END)
    return builder.compile()


knowledge_graph = _build_graph()


def query(question: str, *, user_id: int | None = None) -> str:
    return asyncio.run(aquery(question, user_id=user_id))


async def aquery(
    question: str, *, user_id: int | None = None, bearer: SecretStr | None = None,
) -> str:
    if not question.strip():
        raise ValueError("Question cannot be empty.")

    events: list[dict[str, Any]] = []
    token = _trace_events.set(events)
    caller = _caller_token.set(bearer)
    try:
        result = await knowledge_graph.ainvoke({"question": question})
    except Exception as exc:
        events.append({
            "sequence": len(events) + 1,
            "type": "run",
            "phase": "failed",
            "error_type": type(exc).__name__,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })
        raise
    finally:
        _caller_token.reset(caller)
        _trace_events.reset(token)
    events.append({
        "sequence": len(events) + 1,
        "type": "run",
        "phase": "completed",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })
    answer = result.get("answer")
    if not isinstance(answer, str):
        raise RuntimeError("Knowledge graph did not produce an answer.")

    # Direct callers without an authenticated principal retain the legacy API;
    # HTTP queries always pass the authenticated user's ID and are traced.
    if user_id is not None:
        from .traces import TraceStorageUnavailable, trace_repository

        chunks = result.get("context_chunks", [])
        try:
            await asyncio.to_thread(
                trace_repository.save,
                user_id,
                question,
                [
                    {
                        "point_id": chunk.point_id,
                        "source_document": chunk.source_document,
                        "section": chunk.section,
                        "text": chunk.text,
                    }
                    for chunk in chunks
                ],
                answer,
                events=events,
            )
        except TraceStorageUnavailable:
            # Tracing must not make the existing support-answer path unavailable.
            pass
    return answer
