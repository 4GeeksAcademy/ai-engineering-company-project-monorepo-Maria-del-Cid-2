import pytest
from pydantic import ValidationError

from app.rfp.schemas import DepartmentKeyAspects


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("talent_selection", "seleccion"),
        ("Talent Selection", "seleccion"),
        ("talent-selection-operations", "seleccion"),
        ("worker_de_talent_selection", "seleccion"),
        ("seleccion", "seleccion"),
        ("corporate_training", "capacitacion"),
        ("customer_support_outsourcing", "soporte"),
    ],
)
def test_department_worker_aliases_normalize_to_contract_ids(raw, expected):
    result = DepartmentKeyAspects.model_validate(
        {"department_id": raw, "key_aspects": {}, "missing_information": []}
    )
    assert result.department_id == expected


def test_unknown_department_still_fails_contract_validation():
    with pytest.raises(ValidationError):
        DepartmentKeyAspects.model_validate(
            {"department_id": "unmapped_team", "key_aspects": {}}
        )
