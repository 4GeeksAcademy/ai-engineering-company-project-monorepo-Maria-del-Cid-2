from app.rfp.schemas import RFPClassification


def test_rfp_classification_accepts_common_classifier_field_aliases():
    result = RFPClassification.model_validate({
        "is_valid_rfp": True, "discard_reason": None, "client_name": "Example Buyer",
        "headquarters": "Espa\u00f1a", "services_requested": ["seleccion", "capacitacion"],
        "volumes": {"seleccion": "5 posiciones"}, "deadline": None,
        "budget_reference": None, "relevant_excerpts": {"seleccion": ["Extracto literal"]},
    })
    assert result.client_hq == "Espa\u00f1a"
    assert result.services == ["seleccion", "capacitacion"]
    assert result.requested_volumes == {"seleccion": "5 posiciones"}
    assert result.reference_budget is None
    assert result.relevant_extracts == {"seleccion": ["Extracto literal"]}


def test_rfp_classification_accepts_spanish_field_names_and_maps_other_sede_to_unknown():
    result = RFPClassification.model_validate({
        "is_valid_rfp": True, "nombre_cliente": "Example Buyer", "sede": "Madrid",
        "servicios": ["seleccion"], "volumenes": {"seleccion": "5 posiciones"},
        "fecha_limite": "2026-08-18", "presupuesto_referencia": None,
        "extractos_relevantes": {"seleccion": "Extracto literal"},
    })
    assert result.client_name == "Example Buyer"
    assert result.client_hq is None
    assert result.services == ["seleccion"]
    assert result.deadline == "2026-08-18"
    assert result.relevant_extracts == {"seleccion": ["Extracto literal"]}


def test_rfp_classification_accepts_canonical_field_names():
    result = RFPClassification.model_validate({
        "is_valid_rfp": True, "services": ["soporte"],
        "relevant_extracts": {"soporte": ["Extracto"]},
    })
    assert result.services == ["soporte"]
    assert result.relevant_extracts == {"soporte": ["Extracto"]}


def test_rfp_classification_accepts_service_map_numeric_volumes_and_extract_rows():
    result = RFPClassification.model_validate({
        "is_valid_rfp": True,
        "services": {"seleccion": True, "soporte": False},
        "requested_volumes": {"seleccion": 5},
        "relevant_extracts": [
            {"department": "Talent Selection Operations", "text": "Exacto"},
            {"departamento": "capacitacion", "texto": "Otro"},
        ],
    })
    assert result.services == ["seleccion"]
    assert result.requested_volumes == {"seleccion": "5"}
    assert result.relevant_extracts == {"seleccion": ["Exacto"], "capacitacion": ["Otro"]}


def test_rfp_classification_rejects_unrecognized_extract_instead_of_dropping_it():
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="unsupported department"):
        RFPClassification.model_validate({
            "is_valid_rfp": True,
            "relevant_extracts": [{"department": "unknown", "text": "Evidence"}],
        })


def test_rfp_classification_rejects_non_boolean_service_map_values():
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="Service flags must be booleans"):
        RFPClassification.model_validate({"is_valid_rfp": True, "services": {"seleccion": "yes"}})
