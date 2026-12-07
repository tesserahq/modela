"""Explicit-null policy shared by partial-update request schemas."""

from collections.abc import Iterable

from pydantic import BaseModel


def reject_explicit_nulls(model: BaseModel, fields: Iterable[str]) -> None:
    """Reject ``null`` for fields that cannot be cleared.

    Update schemas default every field to ``None`` so omission means
    "unchanged". An explicit ``null`` on a non-nullable column would otherwise
    reach the database (HTTP 500) or be silently ignored, depending on the
    endpoint. Reject it as a 422 so clients get one rule: omit to keep.
    """
    nulls = sorted(
        name
        for name in fields
        if name in model.model_fields_set and getattr(model, name) is None
    )
    if nulls:
        raise ValueError(
            f"{', '.join(nulls)} cannot be null; omit the field to leave it unchanged"
        )
