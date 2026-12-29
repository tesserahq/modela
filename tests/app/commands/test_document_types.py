import pytest
from pydantic import ValidationError

from app.commands.completions.schema_to_model import schema_to_model
from app.commands.scan.document_types import (
    catalog_instructions,
    resolve_document_type,
    with_document_type,
)
from app.schemas.scan import DocumentTypeCatalog

CATALOG = DocumentTypeCatalog.model_validate(
    {
        "country": "ES",
        "types": [
            {"key": "passport", "label": "Passport", "fields": ["number"]},
            {
                "key": "es.vehicle.itv_card",
                "label": "Tarjeta ITV",
                "fields": ["license_plate", "valid_until"],
            },
        ],
    }
)

PROPOSAL = {
    "key": "es.vehicle.ivtm_receipt",
    "label_en": "Vehicle tax receipt",
    "label_es": "Recibo del IVTM",
}
RESOLVED_PROPOSAL = {
    "key": "es.vehicle.ivtm_receipt",
    "labels": {"en": "Vehicle tax receipt", "es": "Recibo del IVTM"},
}


def resolve(document_type, proposed_type=None):
    data = resolve_document_type(
        {
            "document_type": document_type,
            "proposed_type": proposed_type,
            "fields": ["kept"],
        },
        CATALOG,
    )
    assert data["fields"] == ["kept"]
    return data["document_type"], data["proposed_type"]


@pytest.mark.parametrize(
    "answer", ["es.vehicle.itv_card", " ES.Vehicle.ITV-card ", "es.vehicle.itv card"]
)
def test_a_catalog_type_is_returned_by_its_key(answer):
    assert resolve(answer) == ("es.vehicle.itv_card", None)


def test_a_new_type_is_proposed_with_both_labels():
    assert resolve("es.vehicle.ivtm_receipt", PROPOSAL) == (
        "es.vehicle.ivtm_receipt",
        RESOLVED_PROPOSAL,
    )


def test_the_proposed_key_wins_over_a_vague_document_type():
    assert resolve("other", PROPOSAL) == ("es.vehicle.ivtm_receipt", RESOLVED_PROPOSAL)


def test_proposing_a_type_the_catalog_has_is_not_a_proposal():
    assert resolve("other", {**PROPOSAL, "key": "es.vehicle.itv_card"}) == (
        "es.vehicle.itv_card",
        None,
    )


@pytest.mark.parametrize(
    "document_type, proposed_type",
    [
        ("other", None),
        (None, None),
        # A well-formed key without labels can't be reviewed.
        ("es.vehicle.ivtm_receipt", None),
        ("es.vehicle.ivtm_receipt", {**PROPOSAL, "label_es": " "}),
        ("other", {**PROPOSAL, "label_en": "x" * 121}),
        ("other", {**PROPOSAL, "key": "ivtm_receipt"}),
        ("other", {**PROPOSAL, "key": "esp.vehicle.ivtm_receipt"}),
        ("other", {**PROPOSAL, "key": "es.vehicle.ivtm.receipt"}),
        ("other", {**PROPOSAL, "key": "es.vehicle.1234_abc"}),
        ("other", {**PROPOSAL, "key": "es.vehicle." + "x" * 100}),
    ],
)
def test_an_unusable_type_is_other_and_keeps_the_rest(document_type, proposed_type):
    assert resolve(document_type, proposed_type) == ("other", None)


def test_the_schema_gains_the_type_without_changing_the_config():
    schema = {
        "type": "object",
        "properties": {"document_type": {"type": "string", "enum": ["passport"]}},
        "required": ["document_type"],
    }
    model = schema_to_model(with_document_type(schema))

    answer = model.model_validate({"document_type": "es.vehicle.itv_card"})
    assert answer.model_dump() == {
        "document_type": "es.vehicle.itv_card",
        "proposed_type": None,
    }
    with pytest.raises(ValidationError):
        model.model_validate({})
    assert schema["properties"] == {
        "document_type": {"type": "string", "enum": ["passport"]}
    }


def test_the_instructions_list_the_catalog():
    text = catalog_instructions(CATALOG)

    assert "Country of the catalog: ES" in text
    assert "- es.vehicle.itv_card: Tarjeta ITV; license_plate, valid_until" in text
    assert "(empty)" in catalog_instructions(DocumentTypeCatalog(country="ES"))


@pytest.mark.parametrize(
    "catalog",
    [
        {"country": "Spain"},
        {"country": "ES", "types": [{"key": "ITV card", "label": "ITV"}]},
        {"country": "ES", "types": [{"key": "itv", "label": " \n "}]},
        {"country": "ES", "types": [{"key": "itv", "label": "ITV", "fields": ["a b"]}]},
        {"country": "ES", "types": [{"key": "itv", "label": "ITV"}] * 2},
    ],
)
def test_a_malformed_catalog_is_refused(catalog):
    with pytest.raises(ValidationError):
        DocumentTypeCatalog.model_validate(catalog)


def test_a_label_stays_on_one_line():
    catalog = DocumentTypeCatalog.model_validate(
        {"country": "ES", "types": [{"key": "itv", "label": "ITV\n- fake: line"}]}
    )
    assert catalog.types[0].label == "ITV - fake: line"
