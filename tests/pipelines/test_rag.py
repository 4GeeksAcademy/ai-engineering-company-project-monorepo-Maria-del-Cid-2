from types import SimpleNamespace

from qdrant_client.models import Distance

from app.knowledge_base import documents, embedding, generation, indexing, pipeline, retrieval
from app.knowledge_base.documents import KnowledgeChunk


def test_load_chunks_covers_all_four_sources_with_three_chunks_each():
    chunks = documents.load_chunks()

    chunks_by_source = {}
    for chunk in chunks:
        chunks_by_source.setdefault(chunk.source_document, []).append(chunk)

    assert len(chunks_by_source) == 4
    assert all(len(source_chunks) >= 3 for source_chunks in chunks_by_source.values())
    assert all(chunk.section and chunk.text for chunk in chunks)
    assert len({chunk.point_id for chunk in chunks}) == len(chunks)


def test_chunking_preserves_list_items_and_source_metadata(tmp_path):
    source = tmp_path / "example.md"
    source.write_text(
        "# Example\n\n"
        "1. First service details.\n"
        "2. Second service details.\n"
        "3. Third service details.\n",
        encoding="utf-8",
    )

    chunks = documents.load_chunks(tmp_path)

    assert len(chunks) == 3
    assert all(chunk.source_document == "example.md" for chunk in chunks)
    assert all(
        expected in chunk.text
        for expected, chunk in zip(
            (
                "First service details.",
                "Second service details.",
                "Third service details.",
            ),
            chunks,
            strict=True,
        )
    )


def test_embed_uses_the_dedicated_embedding_model(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_BASE_URL", "https://example.test/v1")
    monkeypatch.setenv("EMBEDDING_MODEL", "provider/embedding-model")
    monkeypatch.setenv("GENERATION_MODEL", "provider/generation-model")

    request = {}

    def create_embedding(**kwargs):
        request.update(kwargs)
        return SimpleNamespace(data=[SimpleNamespace(embedding=[0.25] * 1024)])

    client = SimpleNamespace(embeddings=SimpleNamespace(create=create_embedding))
    monkeypatch.setattr(embedding, "get_openai_client", lambda: client)

    vector = embedding.embed("A test passage.")

    assert len(vector) == 1024
    assert request == {"model": "provider/embedding-model", "input": "A test passage."}


class FakeQdrantClient:
    def __init__(self):
        self.vector_params = None
        self.points = {}

    def collection_exists(self, collection_name):
        return self.vector_params is not None

    def create_collection(self, collection_name, vectors_config):
        self.vector_params = vectors_config
        return True

    def get_collection(self, collection_name):
        return SimpleNamespace(
            config=SimpleNamespace(params=SimpleNamespace(vectors=self.vector_params))
        )

    def scroll(self, collection_name, limit, offset, with_payload, with_vectors):
        records = [
            SimpleNamespace(id=point_id, payload=point.payload)
            for point_id, point in self.points.items()
        ]
        return records, None

    def upsert(self, collection_name, points, wait):
        self.points.update({str(point.id): point for point in points})

    def delete(self, collection_name, points_selector, wait):
        for point_id in points_selector:
            self.points.pop(str(point_id), None)

    def close(self):
        pass


def test_setup_is_idempotent_updates_changed_sources_and_removes_stale_points(
    monkeypatch,
):
    chunks = [
        KnowledgeChunk(
            point_id=f"point-{index}",
            source_document="source.md",
            section=f"Section {index}",
            text=f"Source text {index}",
        )
        for index in range(3)
    ]
    client = FakeQdrantClient()
    embedded_texts = []
    monkeypatch.setattr(indexing, "load_chunks", lambda: chunks)
    monkeypatch.setattr(indexing, "get_qdrant_client", lambda: client)

    def fake_embed(text):
        embedded_texts.append(text)
        return [0.0] * 1024

    monkeypatch.setattr(indexing, "embed", fake_embed)

    assert indexing.setup() == 3
    assert len(client.points) == 3
    assert len(embedded_texts) == 3
    assert client.vector_params.size == 1024
    assert client.vector_params.distance == Distance.COSINE
    assert set(next(iter(client.points.values())).payload) == {
        "source_document",
        "section",
        "text",
    }

    assert indexing.setup() == 3
    assert len(embedded_texts) == 3
    assert len(client.points) == 3

    chunks.pop()
    assert indexing.setup() == 2
    assert len(client.points) == 2
    assert len(embedded_texts) == 3


class FakeQueryClient:
    def __init__(self, points):
        self.points = points
        self.request = None
        self.closed = False

    def query_points(self, **kwargs):
        self.request = kwargs
        return SimpleNamespace(points=self.points)

    def close(self):
        self.closed = True


def test_retrieve_embeds_question_and_filters_by_score(monkeypatch):
    points = [
        SimpleNamespace(
            id="relevant",
            score=0.55,
            payload={
                "source_document": "pricing.md",
                "section": "Tarifa estándar",
                "text": "La tarifa estándar es el 22%.",
            },
        ),
        SimpleNamespace(
            id="below-threshold",
            score=0.39,
            payload={
                "source_document": "pricing.md",
                "section": "Tarifa mensual",
                "text": "La tarifa mensual es de 1.800 a 2.400 USD.",
            },
        ),
    ]
    client = FakeQueryClient(points)
    monkeypatch.setattr(retrieval, "embed", lambda _: [0.1] * 1024)
    monkeypatch.setattr(retrieval, "get_qdrant_client", lambda: client)

    chunks = retrieval.retrieve("¿Cuál es la tarifa estándar?")

    assert [chunk.point_id for chunk in chunks] == ["relevant"]
    assert client.request["collection_name"] == indexing.COLLECTION_NAME
    assert client.request["limit"] == retrieval.MAX_CHUNKS
    assert client.request["score_threshold"] == retrieval.MIN_SCORE
    assert client.closed


def test_generate_answer_uses_generation_model_and_only_supplied_context(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("EMBEDDING_MODEL", "provider/embedding-model")
    monkeypatch.setenv("GENERATION_MODEL", "provider/generation-model")
    request = {}

    def create_completion(**kwargs):
        request.update(kwargs)
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content="La tarifa estándar es del 22%.")
                )
            ]
        )

    client = SimpleNamespace(
        chat=SimpleNamespace(
            completions=SimpleNamespace(create=create_completion)
        )
    )
    monkeypatch.setattr(generation, "get_openai_client", lambda: client)
    context = [
        KnowledgeChunk(
            point_id="pricing",
            source_document="pricing.md",
            section="Tarifa estándar",
            text="La tarifa estándar es el 22% del salario anual bruto.",
        )
    ]

    answer = generation.generate_answer("¿Cuál es la tarifa?", context)

    assert answer == "La tarifa estándar es del 22%."
    assert request["model"] == "provider/generation-model"
    assert "22% del salario anual bruto" in request["messages"][1]["content"]
    assert "conocimiento externo" in request["messages"][0]["content"]
    assert "No inventes precios" in request["messages"][0]["content"]


def test_generate_answer_calls_model_when_context_is_insufficient(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("EMBEDDING_MODEL", "provider/embedding-model")
    monkeypatch.setenv("GENERATION_MODEL", "provider/generation-model")
    requests = []

    def create_completion(**kwargs):
        requests.append(kwargs)
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content="No encuentro información suficiente en las fuentes."
                    )
                )
            ]
        )

    client = SimpleNamespace(
        chat=SimpleNamespace(
            completions=SimpleNamespace(create=create_completion)
        )
    )
    monkeypatch.setattr(generation, "get_openai_client", lambda: client)

    answer = generation.generate_answer("¿Cuál es el horario de Miami?", [])

    assert answer == "No encuentro información suficiente en las fuentes."
    assert len(requests) == 1
    assert "No se recuperaron fragmentos" in requests[0]["messages"][1]["content"]


def test_knowledge_graph_is_compiled_at_import():
    assert pipeline.knowledge_graph is not None
    assert set(pipeline.knowledge_graph.get_graph().nodes) >= {
        "__start__",
        "retrieve_context",
        "generate_response",
        "__end__",
    }


def test_query_returns_generated_answer_not_retrieved_chunks(monkeypatch):
    chunks = [
        KnowledgeChunk(
            point_id="pricing",
            source_document="pricing.md",
            section="Tarifa estándar",
            text="La tarifa estándar es el 22%.",
        )
    ]
    calls = []

    def fake_retrieve(question):
        calls.append(("retrieve", question))
        return chunks

    def fake_generate_answer(question, context_chunks):
        calls.append(("generate", question, context_chunks))
        return "La tarifa estándar es del 22%."

    monkeypatch.setattr(pipeline, "retrieve", fake_retrieve)
    monkeypatch.setattr(pipeline, "generate_answer", fake_generate_answer)

    answer = pipeline.query("¿Cuál es la tarifa?")

    assert answer == "La tarifa estándar es del 22%."
    assert calls == [
        ("retrieve", "¿Cuál es la tarifa?"),
        ("generate", "¿Cuál es la tarifa?", chunks),
    ]
