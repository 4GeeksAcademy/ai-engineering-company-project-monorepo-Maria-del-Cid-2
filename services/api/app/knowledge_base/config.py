import os
from functools import lru_cache

from openai import OpenAI
from qdrant_client import QdrantClient


def _required_environment_variable(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Required environment variable {name} is not set.")
    return value


@lru_cache(maxsize=1)
def get_openai_client() -> OpenAI:
    return OpenAI(
        api_key=_required_environment_variable("LLM_API_KEY"),
        base_url=os.getenv("LLM_BASE_URL"),
    )


def get_qdrant_client() -> QdrantClient:
    return QdrantClient(url=os.getenv("QDRANT_URL", "http://localhost:6333"))
