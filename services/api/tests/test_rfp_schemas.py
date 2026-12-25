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
    assert result.client_hq == "Espa\u00f1a"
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


def test_rfp_classification_normalizes_department_aliases_in_extract_map():
    result = RFPClassification.model_validate({
        "is_valid_rfp": True,
        "services": ["seleccion", "soporte"],
        "relevant_extracts": {
            "Worker de Talent Selection Operations": ["Extracto de selección"],
            "Customer Support Outsourcing": ["Extracto de soporte"],
        },
    })
    assert result.relevant_extracts == {
        "seleccion": ["Extracto de selección"],
        "soporte": ["Extracto de soporte"],
    }


def test_rfp_classification_ignores_out_of_scope_department_keys_but_keeps_supported_extracts():
    result = RFPClassification.model_validate({
        "is_valid_rfp": True,
        "services": ["seleccion", "capacitacion"],
        "relevant_extracts": {
            "Talent Selection Operations": ["Extracto de selección"],
            "Corporate Training": ["Extracto de formación"],
            "commercial proposal review": ["Out of scope"],
        },
    })
    assert result.relevant_extracts == {
        "seleccion": ["Extracto de selección"],
        "capacitacion": ["Extracto de formación"],
    }


def test_rfp_classification_ignores_unrecognized_optional_extract():
    result = RFPClassification.model_validate({
        "is_valid_rfp": True,
        "relevant_extracts": [{"department": "unknown", "text": "Evidence"}],
    })
    assert result.relevant_extracts == {}


def test_rfp_classification_rejects_non_boolean_service_map_values():
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="Service flags must be booleans"):
        RFPClassification.model_validate({"is_valid_rfp": True, "services": {"seleccion": "yes"}})


def test_rfp_classification_normalizes_structured_volumes_to_text():
    result = RFPClassification.model_validate({
        "is_valid_rfp": True,
        "requested_volumes": {
            "seleccion": {"posiciones": 5},
            "capacitacion": {"participantes": 40},
            "soporte": {"agentes": 12, "turnos": ["ma?ana", "tarde"]},
            "general": None,
        },
    })
    assert result.requested_volumes == {
        "seleccion": "5 posiciones",
        "capacitacion": "40 participantes",
        "soporte": "12 agentes; turnos: ma?ana; tarde",
        "general": None,
    }


def test_rfp_classification_normalizes_service_aliases_and_deduplicates():
    result = RFPClassification.model_validate({
        "is_valid_rfp": True,
        "services": ["Talent Selection", "seleccion", "Corporate Training", "Customer Support Outsourcing"],
        "relevant_extracts": [
            {"department": "unknown team", "text": "optional unsupported evidence"},
            {"department_id": "talent_selection", "text": "Supported quote"},
            {"department": "capacitacion", "text": "  "},
        ],
    })
    assert result.services == ["seleccion", "capacitacion", "soporte"]
    assert result.relevant_extracts == {"seleccion": ["Supported quote"]}


def test_rfp_classification_rejects_unknown_requested_service():
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="Unsupported requested service"):
        RFPClassification.model_validate({"is_valid_rfp": True, "services": ["unknown department"]})


def test_rfp_classification_normalizes_service_aliases_and_deduplicates():
    result = RFPClassification.model_validate({
        "is_valid_rfp": True,
        "services": ["Talent Selection", "seleccion", "Corporate Training", "Customer Support Outsourcing"],
        "relevant_extracts": [
            {"department": "unknown team", "text": "optional unsupported evidence"},
            {"department_id": "talent_selection", "text": "Supported quote"},
            {"department": "capacitacion", "text": "  "},
        ],
    })
    assert result.services == ["seleccion", "capacitacion", "soporte"]
    assert result.relevant_extracts == {"seleccion": ["Supported quote"]}


def test_rfp_classification_rejects_unknown_requested_service():
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="Unsupported requested service"):
        RFPClassification.model_validate({"is_valid_rfp": True, "services": ["unknown department"]})


def test_headquarters_normalizes_explicit_supported_locations_only():
    assert RFPClassification.model_validate({"is_valid_rfp": True, "client_hq": "Madrid"}).client_hq == "Espa\u00f1a"
    assert RFPClassification.model_validate({"is_valid_rfp": True, "client_hq": "Miami, Florida"}).client_hq == "Miami/EE. UU."
    for ambiguous in ("United States", "Florida", "Chicago", "unknown"):
        assert RFPClassification.model_validate({"is_valid_rfp": True, "client_hq": ambiguous}).client_hq is None


def test_rfp_classification_allows_missing_volumes_and_extracts_scope():
    result = RFPClassification.model_validate({"is_valid_rfp": True, "services": ["soporte"], "requested_volumes": None, "scope": "Soporte externalizado"})
    assert result.requested_volumes == {}
    assert result.scope == "Soporte externalizado"
