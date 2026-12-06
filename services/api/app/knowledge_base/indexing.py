from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams

from .config import get_qdrant_client
from .documents import KnowledgeChunk, load_chunks
from .embedding import EMBEDDING_DIMENSION, embed


COLLECTION_NAME = "nexova_knowledge"
_SCROLL_PAGE_SIZE = 100


def _ensure_collection(client: QdrantClient) -> None:
    if not client.collection_exists(COLLECTION_NAME):
        client.create_collection(
            collection_name=COLLECTION_NAME,
            vectors_config=VectorParams(
                size=EMBEDDING_DIMENSION,
                distance=Distance.COSINE,
            ),
        )
        return

    vectors = client.get_collection(COLLECTION_NAME).config.params.vectors
    if (
        not isinstance(vectors, VectorParams)
        or vectors.size != EMBEDDING_DIMENSION
        or vectors.distance != Distance.COSINE
    ):
        raise ValueError(
            f"Collection {COLLECTION_NAME!r} must use a single "
            f"{EMBEDDING_DIMENSION}-dimension cosine vector."
        )


def _read_existing_points(client: QdrantClient) -> dict[str, object]:
    existing: dict[str, object] = {}
    offset = None

    while True:
        records, offset = client.scroll(
            collection_name=COLLECTION_NAME,
            limit=_SCROLL_PAGE_SIZE,
            offset=offset,
            with_payload=True,
            with_vectors=False,
        )
        existing.update(
            {str(record.id): record.payload or {} for record in records}
        )
        if offset is None:
            return existing


def _payload(chunk: KnowledgeChunk) -> dict[str, str]:
    return {
        "source_document": chunk.source_document,
        "section": chunk.section,
        "text": chunk.text,
    }


def setup() -> int:
    chunks = load_chunks()
    client = get_qdrant_client()

    try:
        _ensure_collection(client)
        existing = _read_existing_points(client)
        expected_ids: set[str] = set()
        points_to_upsert: list[PointStruct] = []

        for chunk in chunks:
            expected_ids.add(chunk.point_id)
            payload = _payload(chunk)
            if existing.get(chunk.point_id) == payload:
                continue

            points_to_upsert.append(
                PointStruct(
                    id=chunk.point_id,
                    vector=embed(chunk.text),
                    payload=payload,
                )
            )

        if points_to_upsert:
            client.upsert(
                collection_name=COLLECTION_NAME,
                points=points_to_upsert,
                wait=True,
            )

        stale_ids = [point_id for point_id in existing if point_id not in expected_ids]
        if stale_ids:
            client.delete(
                collection_name=COLLECTION_NAME,
                points_selector=stale_ids,
                wait=True,
            )
        return len(chunks)
    finally:
        client.close()
