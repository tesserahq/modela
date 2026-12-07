from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class LiveProviderModel(BaseModel):
    """A model id as currently reported by a provider's live models endpoint."""

    id: str
    created_at: datetime


class ParameterSpec(BaseModel):
    default: float | int | None = None
    min: float | None = None
    max: float | None = None


class ProviderParameters(BaseModel):
    temperature: ParameterSpec | None = None
    top_p: ParameterSpec | None = None
    max_tokens: ParameterSpec | None = None
    exclusive_parameter_groups: list[list[str]] | None = None


class ProviderModelSchema(BaseModel):
    id: str
    name: str
    description: str | None = None
    # Real $/million-token rates from genai_prices, populated at request time.
    # Null when the model isn't in genai_prices' dataset yet (e.g. a very
    # recently released id).
    input_price_per_mtok: Decimal | None = None
    output_price_per_mtok: Decimal | None = None


class ProviderSchema(BaseModel):
    id: str
    name: str
    models: list[ProviderModelSchema]
    embedding_models: list[ProviderModelSchema] = []
    parameters: ProviderParameters | None = None


class ProviderCatalogCheckResponse(BaseModel):
    """Response schema for POST /providers/check-catalog."""

    task_id: str
    status: str = "queued"


class ProviderCatalogCheckStatus(BaseModel):
    """Response schema for GET /providers/check-catalog/{task_id}.

    ``pending`` covers both a queued check and an unknown or expired task id:
    the Celery result backend cannot tell them apart. ``succeeded`` means the
    run finished; a provider whose model list could not be fetched is recorded
    as a ``check_failed`` catalog change, not as a failed run.
    """

    task_id: str
    status: Literal["pending", "running", "succeeded", "failed"]


class ProviderCatalogChangeRead(BaseModel):
    """One recorded change in a provider's model list, or one failed check."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    provider_id: str
    kind: str
    model_id: str | None
    error_category: str | None
    detected_at: datetime
    reviewed_at: datetime | None
    reviewed_by_id: UUID | None


class ProviderCatalogChangeReview(BaseModel):
    """Body for PATCH /providers/catalog-changes/{entry_id}."""

    reviewed: bool
