from .documents import KnowledgeChunk
from .generation import generate_answer
from .retrieval import retrieve


def query(question: str) -> str:
    if not question.strip():
        raise ValueError("Question cannot be empty.")

    context_chunks: list[KnowledgeChunk] = retrieve(question)
    return generate_answer(question, context_chunks)
