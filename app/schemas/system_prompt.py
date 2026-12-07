"""Pydantic schemas for system prompt and version API."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.schemas.partial_update import reject_explicit_nulls


class SystemPromptRead(BaseModel):
    """Response schema for a system prompt (metadata)."""

    id: UUID
    name: str
    current_version_id: UUID | None
    current_version: SystemPromptVersionRead | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class SystemPromptCreate(BaseModel):
    """Request schema for creating a new system prompt."""

    name: str = Field(..., min_length=1, max_length=64)
    content: str = Field("", description="Initial markdown content")
    note: str | None = Field(None, max_length=512)


class SystemPromptUpdate(BaseModel):
    """Request schema for updating a system prompt metadata and/or current content."""

    name: str | None = Field(None, min_length=1, max_length=64)
    content: str | None = Field(
        None, description="Optional markdown body for a new current version"
    )
    note: str | None = Field(
        None, max_length=512, description="Optional change note for the new version"
    )

    @model_validator(mode="after")
    def _reject_explicit_nulls(self) -> SystemPromptUpdate:
        reject_explicit_nulls(self, ("name", "content"))
        return self

    @model_validator(mode="after")
    def validate_has_mutation(self) -> SystemPromptUpdate:
        """Require at least one updatable field."""
        if self.name is None and self.content is None:
            raise ValueError("At least one of 'name' or 'content' must be provided")
        return self


class SystemPromptVersionRead(BaseModel):
    """Response schema for a single system prompt version."""

    id: UUID
    system_prompt_id: UUID
    content: str
    version_number: int
    created_at: datetime
    note: str | None = None

    model_config = {"from_attributes": True}


class SystemPromptVersionCreate(BaseModel):
    """Request schema for creating a new system prompt version."""

    content: str = Field(..., description="Markdown body of the system prompt")
    note: str | None = Field(None, max_length=512, description="Optional change reason")


class SystemPromptCurrentRead(BaseModel):
    """Response schema for the current system prompt (content + version info)."""

    content: str
    version_id: UUID
    version_number: int
    updated_at: datetime


class SystemPromptCompact(BaseModel):
    """Compact embed for system prompt on ModelConfigResponse."""

    id: UUID
    name: str
    content: str | None = None

    model_config = {"from_attributes": True}

    @model_validator(mode="before")
    @classmethod
    def flatten_current_version(cls, v: object) -> object:
        if hasattr(v, "current_version"):
            cv = v.current_version
            return {
                "id": v.id,
                "name": v.name,
                "content": cv.content if cv is not None else None,
            }
        return v
