from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from .documents import KnowledgeChunk
from .generation import generate_answer
from .retrieval import retrieve


class KnowledgeState(TypedDict, total=False):
    """Minimal state passed between the knowledge-graph nodes."""

    question: str
    context_chunks: list[KnowledgeChunk]
    answer: str


def retrieve_context(state: KnowledgeState) -> KnowledgeState:
    """Retrieve relevant chunks for the input question."""
    return {"context_chunks": retrieve(state["question"])}


def generate_response(state: KnowledgeState) -> KnowledgeState:
    """Generate an answer from the question and retrieved chunks."""
    return {
        "answer": generate_answer(
            state["question"], state.get("context_chunks", [])
        )
    }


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

    result = knowledge_graph.invoke({"question": question})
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
            )
        except TraceStorageUnavailable:
            # Tracing must not make the existing support-answer path unavailable.
            pass
    return answer
