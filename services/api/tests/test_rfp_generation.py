import json
from types import SimpleNamespace

import pytest

from app.rfp import generation


def _response(payload):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload))) ]
    )


def test_department_generator_uses_part1_handoff_and_returns_structured_draft(monkeypatch):
    handoff = {
        "ticket_id": "ticket-1",
        "metadata": {"client_hq": "Espana", "services": ["seleccion"]},
        "workstreams": [{"department_id": "seleccion", "key_aspects": {"roles": "3"}}],
    }
    calls = []
    payload = {
        "department_id": "seleccion",
        "content": "Propuesta para tres roles. El precio queda pendiente de confirmar.",
        "open_questions": ["¿Cuál es el presupuesto de referencia?"],
        "knowledge_context_used": [],
    }
    monkeypatch.setenv("GENERATION_MODEL", "draft-model")
    monkeypatch.setenv("EMBEDDING_MODEL", "embedding-model")
    monkeypatch.setattr(generation, "retrieve", lambda _query: [])
    monkeypatch.setattr(
        generation,
        "get_openai_client",
        lambda: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(
                    create=lambda **kwargs: (calls.append(kwargs), _response(payload))[1]
                )
            )
        ),
    )

    draft = generation.generate_seleccion_section(
        handoff, feedback_for_generator="Aclara el presupuesto pendiente."
    )

    assert draft.department_id == "seleccion"
    assert draft.open_questions == ["¿Cuál es el presupuesto de referencia?"]
    user_message = calls[0]["messages"][1]["content"]
    assert '"ticket_id": "ticket-1"' in user_message
    assert "Aclara el presupuesto pendiente." in user_message
    assert "PDF original" in user_message


def test_generator_rejects_department_missing_from_handoff_before_model_call(monkeypatch):
    monkeypatch.setattr(generation, "get_openai_client", lambda: pytest.fail("model must not run"))
    with pytest.raises(ValueError, match="no está activo"):
        generation.generate_soporte_section(
            {"ticket_id": "ticket-1", "workstreams": [{"department_id": "seleccion"}]}
        )
