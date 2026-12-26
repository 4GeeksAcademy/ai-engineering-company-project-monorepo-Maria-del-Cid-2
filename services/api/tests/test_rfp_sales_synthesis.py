from app.rfp.schemas import SalesSynthesis


def test_sales_synthesis_accepts_structured_key_aspects_from_model():
    result = SalesSynthesis.model_validate({
        "requested_summary": "Necesita cubrir puestos y formar equipos.",
        "questions_for_sales": [],
        "workstreams": [
            {"department_id": "seleccion", "key_aspects": {"roles a cubrir": "Búsqueda de perfiles"}},
            {"department_id": "capacitacion", "key_aspects": {"programas": "Formación inicial"}},
        ],
    })
    assert isinstance(result.workstreams[0]["key_aspects"], dict)
    assert isinstance(result.workstreams[1]["key_aspects"], dict)
