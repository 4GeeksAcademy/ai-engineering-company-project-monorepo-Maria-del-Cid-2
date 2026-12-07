from qdrant_client import QdrantClient

from .config import get_qdrant_client
from .documents import KnowledgeChunk
from .embedding import embed
from .indexing import COLLECTION_NAME


MIN_SCORE = 0.4
MAX_CHUNKS = 3


def retrieve(
    question: str,
    *,
    limit: int = MAX_CHUNKS,
    min_score: float = MIN_SCORE,
) -> list[KnowledgeChunk]:
    if not question.strip():
        raise ValueError("Question cannot be empty.")
    if limit < 1:
        raise ValueError("Retrieval limit must be at least 1.")
    if not 0.0 <= min_score <= 1.0:
        raise ValueError("Minimum cosine score must be between 0 and 1.")

    vector = embed(question)
    client: QdrantClient = get_qdrant_client()
    try:
        result = client.query_points(
            collection_name=COLLECTION_NAME,
            query=vector,
            limit=limit,
            with_payload=True,
            score_threshold=min_score,
        )
        chunks: list[KnowledgeChunk] = []
        for point in result.points:
            if point.score is None:
                raise ValueError(f"Qdrant point {point.id!r} has no similarity score.")
            if point.score < min_score:
                continue

            payload = point.payload
            if not isinstance(payload, dict):
                raise ValueError(f"Qdrant point {point.id!r} has no valid payload.")
            source_document = payload.get("source_document")
            section = payload.get("section")
            text = payload.get("text")
            if not all(
                isinstance(value, str) and value.strip()
                for value in (source_document, section, text)
            ):
                raise ValueError(f"Qdrant point {point.id!r} has an invalid payload.")

            chunks.append(
                KnowledgeChunk(
                    point_id=str(point.id),
                    source_document=source_document,
                    section=section,
                    text=text,
                )
            )
        return chunks
    finally:
        client.close()
