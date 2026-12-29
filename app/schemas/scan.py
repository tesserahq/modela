from typing import Annotated, Any, Optional
from pydantic import BaseModel, Field, StringConstraints, field_validator

# `passport` or `es.vehicle.itv_card`.
DocumentTypeKey = Annotated[
    str,
    StringConstraints(pattern=r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*$", max_length=100),
]
FieldKey = Annotated[
    str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$", max_length=64)
]


class CatalogDocumentType(BaseModel):
    """A document type the caller knows, and the fields to read from it."""

    key: DocumentTypeKey
    label: str = Field(min_length=1, max_length=120)
    fields: list[FieldKey] = Field(default_factory=list, max_length=50)

    @field_validator("label")
    @classmethod
    def _one_line(cls, label: str) -> str:
        label = " ".join(label.split())
        if not label:
            raise ValueError("label can't be blank")
        return label


class DocumentTypeCatalog(BaseModel):
    """The types a scan chooses from. A scan may propose one that isn't here."""

    country: Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")] = Field(
        description="ISO 3166-1 alpha-2 country the catalog is for"
    )
    types: list[CatalogDocumentType] = Field(default_factory=list, max_length=200)

    @field_validator("types")
    @classmethod
    def _unique_keys(
        cls, types: list[CatalogDocumentType]
    ) -> list[CatalogDocumentType]:
        if len({t.key for t in types}) != len(types):
            raise ValueError("type keys must be unique")
        return types


class ScanFileRequest(BaseModel):
    file_url: str
    mime_type: str = "application/pdf"
    model: Optional[str] = None
    catalog: Optional[DocumentTypeCatalog] = None


class ScanResponse(BaseModel):
    data: dict[str, Any]
    model: str
    request_id: str
