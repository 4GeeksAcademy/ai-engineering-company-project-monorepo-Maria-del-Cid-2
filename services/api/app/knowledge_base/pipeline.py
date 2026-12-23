import asyncio
import logging
from collections.abc import Awaitable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from functools import partial
from typing import Any, TypedDict, TypeVar

from langgraph.graph import END, START, StateGraph
from openai import OpenAIError
from qdrant_client.http.exceptions import ApiException

from .documents import KnowledgeChunk
from .generation import generate_answer
from .guardrails import classify_input
from .guardrail_metrics import record_activation
from .retrieval import retrieve
from .memory_repository import MemoryStorageUnavailable, agent_memory_store
from .live_tools import create_ticket, lookup_inventory, lookup_ticket, update_ticket_status
from .routing import RequestPart, plan_sources, ticket_fields
from .schemas import KnowledgeQueryResponse, MemoryProposal
from .tool_contracts import (
    AmbiguousProduct,
    InventoryResult,
    LookupFailure,
    ProductById,
    ProductByName,
    ProductBySku,
    TicketCreate,
    TicketLookup,
    TicketResult,
    TicketStatusChange,
)


logger = logging.getLogger(__name__)
_trace_events: ContextVar[list[dict[str, Any]] | None] = ContextVar(
    "knowledge_graph_trace_events", default=None
)


def _event(kind: str, **details: Any) -> None:
    events = _trace_events.get()
    if events is not None:
        events.append({
            "sequence": len(events) + 1,
            "type": kind,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            **details,
        })


def _record_node_event(node: str, phase: str, **details: Any) -> None:
    _event("node", node=node, phase=phase, **details)


@contextmanager
def _attempt(source: str) -> Iterator[None]:
    _event("source", source=source, phase="started")
    try:
        yield
    except (Exception, asyncio.CancelledError) as exc:
        _event("source", source=source, phase="failed", outcome="error", error_type=type(exc).__name__)
        raise


ToolResult = TypeVar("ToolResult", bound=TicketResult | InventoryResult)


async def _observe_tool(source: str, call: Awaitable[ToolResult]) -> ToolResult:
    with _attempt(source):
        result = await call
    _event("source", source=source, phase="failed" if isinstance(result, LookupFailure) else "completed",
           outcome=result.outcome)
    return result


class KnowledgeState(TypedDict, total=False):
    """Minimal state passed between the knowledge-graph nodes."""

    question: str
    context_chunks: list[KnowledgeChunk]
    answer: str
    memory_proposal: MemoryProposal
    approved_memories: list[dict[str, Any]]
    memory_user_id: int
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
    return {"context_chunks": chunks}


async def retrieve_approved_memories(state: KnowledgeState) -> KnowledgeState:
    """Read approved memories explicitly for this authenticated support turn."""
    user_id = state.get("memory_user_id")
    if user_id is None:
        return {"approved_memories": []}
    _record_node_event("retrieve_approved_memories", "started", user_id=user_id)
    try:
        memories = await asyncio.to_thread(
            agent_memory_store.read_relevant, state["question"]
        )
    except MemoryStorageUnavailable as exc:
        logger.warning("Approved memory was unavailable; continuing without it")
        _record_node_event(
            "retrieve_approved_memories", "failed", error_type=type(exc).__name__
        )
        return {"approved_memories": []}
    _record_node_event(
        "retrieve_approved_memories", "completed", result_count=len(memories)
    )
    return {"approved_memories": memories}


def generate_response(state: KnowledgeState) -> KnowledgeState:
    """Generate an answer from the question and retrieved chunks."""
    _event("transition", source="retrieve_context", target="generate_response")
    _record_node_event("generate_response", "started")
    try:
        def observe_output_guardrail(category: str, reason: str) -> None:
            record_activation(state.get("memory_user_id"), category)
            _event("guardrail", category=category, reason=reason)

        generated = generate_answer(
            state["question"],
            state.get("context_chunks", []),
            state.get("approved_memories", []),
            on_guardrail=observe_output_guardrail,
        )
    except Exception as exc:
        _record_node_event("generate_response", "failed", error_type=type(exc).__name__)
        raise
    _record_node_event("generate_response", "completed")
    if isinstance(generated, str):
        # Keep compatibility with callers and existing model adapters that
        # still return only an answer.
        return {"answer": generated}
    result: KnowledgeState = {"answer": generated.answer}
    if generated.memory_proposal is not None:
        result["memory_proposal"] = generated.memory_proposal
    return result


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
    _event("transition", source="retrieve_approved_memories", target="route")
    decision = classify_input(state["question"])
    if decision.kind != "allow":
        metric_category = (
            "security" if decision.kind == "security"
            else "content" if decision.kind == "content"
            else "structural"
        )
        record_activation(state.get("memory_user_id"), metric_category)
        _event("guardrail", category=metric_category, reason=decision.reason)
        return {"requests": [RequestPart("guardrail", decision.answer or "")], "parts": [], "problem": ""}
    return {"requests": plan_sources(state["question"]), "parts": [], "problem": ""}


def _dispatch(state: KnowledgeState, *, origin: str) -> str:
    target: str = state["requests"][0].source if state["requests"] else "compose"
    if target == "clarify" or state.get("problem"):
        target = "recover"
    _event("transition", source=origin, target=target)
    return target


def _success(state: KnowledgeState, answer: str) -> KnowledgeState:
    return {"requests": state["requests"][1:], "parts": [*state["parts"], answer], "problem": ""}


def _document_answer(state: KnowledgeState) -> KnowledgeState:
    try:
        with _attempt("rag"):
            result = _rag_graph.invoke({
                "question": state["requests"][0].text,
                "approved_memories": state.get("approved_memories", []),
                **(
                    {"memory_user_id": state["memory_user_id"]}
                    if "memory_user_id" in state else {}
                ),
            })
    except (OpenAIError, ApiException, RuntimeError, ValueError, OSError):
        if not state["parts"] and len(state["requests"]) == 1:
            raise
        return {"problem": "No he podido verificar la parte documental de la consulta."}
    _event("source", source="rag", phase="completed", outcome="ok")
    return {
        **_success(state, result["answer"]),
        "context_chunks": [*state.get("context_chunks", []), *result.get("context_chunks", [])],
        **(
            {"memory_proposal": result["memory_proposal"]}
            if result.get("memory_proposal") is not None else {}
        ),
    }


_ERROR_MESSAGES = {
    "access_denied": "No se pudo autorizar la consulta de este recurso.",
    "not_found": "No se ha encontrado el recurso solicitado.",
    "timeout": "El servicio no respondió a tiempo.",
    "unavailable": "El servicio no está disponible.",
    "invalid_response": "El servicio no devolvió datos que pueda verificar.",
}
_ERROR_MESSAGES.update({
    "invalid_arguments": "Faltan datos validos para realizar la operacion.",
    "invalid_transition": "El Incident Manager no permite esa transicion de estado.",
})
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
        _event("source", source="ticket", phase="skipped", outcome="missing_identifier")
        return {"problem": "Indica el ID numérico del ticket que quieres consultar."}
    result = await _observe_tool("ticket", lookup_ticket(selector))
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


async def _ticket_create_answer(state: KnowledgeState) -> KnowledgeState:
    request = state["requests"][0].selector
    if not isinstance(request, TicketCreate):
        return _success(
            state,
            "Para crear el ticket necesito todos estos campos: titulo, descripcion, "
            "categoria, origen y sede. Categorias: technical_failure, process_error, "
            "client_complaint, candidate_issue, staff_issue, sla_breach, data_quality u other. "
            "Origen: customer, branch o internal. Sede: central, valencia_operations, "
            "miami_office o remote.",
        )
    result = await _observe_tool("ticket_create", create_ticket(request))
    if isinstance(result, LookupFailure):
        return _success(state, f"No he podido crear el ticket: {_ERROR_MESSAGES[result.outcome]}")
    return _success(
        state,
        f"Ticket creado con ID {result.incident_id}. Estado: {_STATUS_NAMES[result.status]}.",
    )


async def _ticket_update_answer(state: KnowledgeState) -> KnowledgeState:
    request = state["requests"][0].selector
    if not isinstance(request, TicketStatusChange):
        return _success(
            state,
            "Indica el ID numerico del ticket y el estado de destino: open, in_progress, "
            "resolved o discarded.",
        )
    result = await _observe_tool("ticket_status_update", update_ticket_status(request))
    if isinstance(result, LookupFailure):
        return _success(
            state,
            f"No he podido actualizar el ticket {request.incident_id}: "
            f"{_ERROR_MESSAGES[result.outcome]}",
        )
    return _success(
        state,
        f"Ticket {result.incident_id} actualizado. Nuevo estado: {_STATUS_NAMES[result.status]}.",
    )


async def _inventory_answer(state: KnowledgeState) -> KnowledgeState:
    selector = state["requests"][0].selector
    if not isinstance(selector, (ProductById, ProductBySku, ProductByName)):
        _event("source", source="inventory", phase="skipped", outcome="missing_identifier")
        return {"problem": "Indica el ID, SKU o nombre del producto que quieres consultar."}
    result = await _observe_tool("inventory", lookup_inventory(selector))
    if isinstance(result, LookupFailure):
        return {"problem": f"Inventario: {_ERROR_MESSAGES[result.outcome]}"}
    if isinstance(result, AmbiguousProduct):
        candidates = "; ".join(f"{p.name} (ID {p.asset_id}, SKU {p.sku})" for p in result.candidates)
        return {"problem": f"Hay varias coincidencias: {candidates}. Indica el ID del producto."}
    quantity = int(result.current_stock) if result.current_stock.is_integer() else result.current_stock
    return _success(state, f"{result.name} (SKU {result.sku}): stock actual de {quantity} unidades.")


def _guardrail_answer(state: KnowledgeState) -> KnowledgeState:
    return _success(state, state["requests"][0].text)


def _recover(state: KnowledgeState) -> KnowledgeState:
    _record_node_event("recover", "completed", source=state["requests"][0].source)
    return _success(state, state["problem"] or state["requests"][0].text)


def _compose(state: KnowledgeState) -> KnowledgeState:
    _event("transition", source="compose", target=END)
    return {"answer": "\n".join(state["parts"])}


def _build_graph():
    builder = StateGraph(KnowledgeState)
    builder.add_node("retrieve_approved_memories", retrieve_approved_memories)
    builder.add_node("route", _route)
    builder.add_node("rag", _document_answer)
    builder.add_node("ticket", _ticket_answer)
    builder.add_node("create_ticket", _ticket_create_answer)
    builder.add_node("update_ticket", _ticket_update_answer)
    builder.add_node("inventory", _inventory_answer)
    builder.add_node("recover", _recover)
    builder.add_node("guardrail", _guardrail_answer)
    builder.add_node("compose", _compose)
    routes = {name: name for name in (
        "rag", "ticket", "inventory", "create_ticket", "update_ticket", "compose", "recover", "guardrail"
    )}
    builder.add_edge(START, "retrieve_approved_memories")
    builder.add_edge("retrieve_approved_memories", "route")
    for source in (
        "route", "rag", "ticket", "inventory", "create_ticket", "update_ticket", "recover", "guardrail"
    ):
        builder.add_conditional_edges(source, partial(_dispatch, origin=source), routes)
    builder.add_edge("compose", END)
    return builder.compile()


knowledge_graph = _build_graph()


def query(question: str, *, user_id: int | None = None) -> str:
    return asyncio.run(aquery(question, user_id=user_id))


async def aquery(
    question: str, *, user_id: int | None = None,
) -> str:
    return (await aquery_with_proposal(question, user_id=user_id)).answer


async def aquery_with_proposal(
    question: str, *, user_id: int | None = None,
) -> KnowledgeQueryResponse:
    if not question.strip():
        raise ValueError("Question cannot be empty.")

    events: list[dict[str, Any]] = []
    token = _trace_events.set(events)
    answer = ""
    chunks: list[KnowledgeChunk] = []
    try:
        initial_state: KnowledgeState = {"question": question}
        if user_id is not None:
            initial_state["memory_user_id"] = user_id
        result = await knowledge_graph.ainvoke(initial_state)
        if not isinstance(result.get("answer"), str):
            raise RuntimeError("Knowledge graph did not produce an answer.")
        answer = result["answer"]
        chunks = result.get("context_chunks", [])
        recovered = any(e.get("node") == "recover" for e in events)
        succeeded = any(e["type"] == "source" and e.get("outcome") in {"ok", "found"} for e in events)
        outcome = ("partial" if succeeded else "recovered") if recovered else "success"
        _event("run", phase="completed", outcome=outcome)
        return KnowledgeQueryResponse(
            answer=answer,
            memory_proposal=result.get("memory_proposal"),
        )
    except (Exception, asyncio.CancelledError) as exc:
        _event("run", phase="failed", outcome="failed", error_type=type(exc).__name__)
        raise
    finally:
        _trace_events.reset(token)
        if user_id is not None:
            await _save_trace(user_id, question, chunks, answer, events)


async def _save_trace(
    user_id: int, question: str, chunks: list[KnowledgeChunk], answer: str, events: list[dict[str, Any]],
) -> None:
    from .traces import TraceStorageUnavailable, trace_repository

    try:
        await asyncio.to_thread(
            trace_repository.save, user_id, question, [], "", events=events,
        )
    except TraceStorageUnavailable:
        logger.warning("Support graph trace was not saved: trace storage unavailable")
