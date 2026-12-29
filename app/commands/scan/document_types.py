"""Scanning against the caller's catalog of document types (#162).

The model picks a type from the catalog or proposes a new key, so the catalog
can grow without a developer. The answer is checked here and never rejected: a
bad key must not cost a second request, or the fields that were read.
"""

import re
from typing import Any

from app.schemas.scan import CatalogDocumentType, DocumentTypeCatalog

DOCUMENT_TYPE = "document_type"
PROPOSED_TYPE = "proposed_type"
# What the scan returns when it neither recognised nor named the document.
OTHER = "other"

# {country}.{domain}.{name}
_PROPOSED_KEY = re.compile(r"[a-z]{2}\.[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*")
_MAX_KEY_LENGTH = 100
_MAX_LABEL_LENGTH = 120

_PROPOSED_TYPE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "key": {"type": "string"},
        "label_en": {"type": "string"},
        "label_es": {"type": "string"},
    },
}


def with_document_type(output_schema: dict[str, Any]) -> dict[str, Any]:
    """The ModelConfig's schema, returning a document type and maybe a proposal."""
    required = output_schema.get("required", [])
    return {
        **output_schema,
        "properties": {
            **output_schema.get("properties", {}),
            DOCUMENT_TYPE: {"type": "string"},
            PROPOSED_TYPE: _PROPOSED_TYPE_SCHEMA,
        },
        "required": [
            *(name for name in required if name not in (DOCUMENT_TYPE, PROPOSED_TYPE)),
            DOCUMENT_TYPE,
        ],
    }


def catalog_instructions(catalog: DocumentTypeCatalog) -> str:
    return "\n".join(
        [
            "Identify the document with the catalog below. For the document type and",
            "the fields to read, these instructions replace any earlier ones.",
            "",
            f"Country of the catalog: {catalog.country}",
            "Catalog (key: label; fields to read):",
            *(_line(t) for t in catalog.types),
            *([] if catalog.types else ["(empty)"]),
            "",
            f"- Prefer a type from the catalog: copy its key into {DOCUMENT_TYPE}, and",
            f"  leave {PROPOSED_TYPE} out. Read only the fields listed for it.",
            f"- If none fits, propose a new type. Put the same key in {DOCUMENT_TYPE}",
            f"  and in {PROPOSED_TYPE}.key, in the form country.domain.name: the",
            "  issuing country's two-letter code, what the document is about, and its",
            "  name, in lower case with underscores, like es.vehicle.itv_card.",
            f"  Give {PROPOSED_TYPE}.label_en and {PROPOSED_TYPE}.label_es, a short",
            "  name of the document in English and in Spanish.",
            "- A key or label names the kind of document. Never put a person's name, a",
            "  number or anything else from this particular document in it.",
            f"- If you can't tell what the document is, use {OTHER}.",
            "- Never guess a field you can't read.",
        ]
    )


def _line(document_type: CatalogDocumentType) -> str:
    fields = ", ".join(document_type.fields) or "none"
    return f"- {document_type.key}: {document_type.label}; {fields}"


def resolve_document_type(
    data: dict[str, Any], catalog: DocumentTypeCatalog
) -> dict[str, Any]:
    """The answer with a type the caller can rely on.

    `document_type` is a key of the catalog, a well-formed proposed key, or
    `other`. `proposed_type` is set only for a proposed key.
    """
    known = {t.key for t in catalog.types}
    proposal = data.get(PROPOSED_TYPE) or {}
    candidates = [
        _normalized_key(data.get(DOCUMENT_TYPE)),
        _normalized_key(proposal.get("key")),
    ]

    for key in candidates:
        if key in known:
            return {**data, DOCUMENT_TYPE: key, PROPOSED_TYPE: None}

    labels = {
        "en": _clean_label(proposal.get("label_en")),
        "es": _clean_label(proposal.get("label_es")),
    }
    # The proposal's own key first: it is the one its labels describe.
    for key in reversed(candidates):
        if (
            len(key) <= _MAX_KEY_LENGTH
            and _PROPOSED_KEY.fullmatch(key)
            and all(labels.values())
        ):
            return {
                **data,
                DOCUMENT_TYPE: key,
                PROPOSED_TYPE: {"key": key, "labels": labels},
            }
    return {**data, DOCUMENT_TYPE: OTHER, PROPOSED_TYPE: None}


def _normalized_key(value: Any) -> str:
    return re.sub(r"[\s-]+", "_", str(value or "").strip().lower())


def _clean_label(value: Any) -> str:
    label = " ".join(str(value or "").split())
    return label if len(label) <= _MAX_LABEL_LENGTH else ""
