from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from .documents import KnowledgeChunk
from .generation import generate_answer
from .retrieval import retrieve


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


def _build_graph():
    builder = StateGraph(KnowledgeState)
    builder.add_node("retrieve_context", retrieve_context)
    builder.add_node("generate_response", generate_response)
    builder.add_edge(START, "retrieve_context")
    builder.add_edge("retrieve_context", "generate_response")
    builder.add_edge("generate_response", END)
    return builder.compile()


# Compile during module initialization so structural errors surface before
# a request attempts to execute the workflow.
knowledge_graph = _build_graph()


def query(question: str, *, user_id: int | None = None) -> str:
    if not question.strip():
        raise ValueError("Question cannot be empty.")

    events: list[dict[str, Any]] = []
    token = _trace_events.set(events)
    try:
        result = knowledge_graph.invoke({"question": question})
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
            trace_repository.save(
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
