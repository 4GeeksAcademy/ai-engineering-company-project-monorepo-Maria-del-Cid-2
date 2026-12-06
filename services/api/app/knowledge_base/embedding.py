import os

from .config import get_openai_client


EMBEDDING_DIMENSION = 1024


def embed(text: str) -> list[float]:
    if not text.strip():
        raise ValueError("Text to embed cannot be empty.")

    model = os.getenv("EMBEDDING_MODEL")
    if not model:
        raise RuntimeError("Required environment variable EMBEDDING_MODEL is not set.")

    response = get_openai_client().embeddings.create(model=model, input=text)
    vector = response.data[0].embedding
    if len(vector) != EMBEDDING_DIMENSION:
        raise ValueError(
            f"Embedding model returned {len(vector)} dimensions; "
            f"{EMBEDDING_DIMENSION} are required."
        )
    return [float(value) for value in vector]
