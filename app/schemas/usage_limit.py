from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

UsageLimitScopeName = Literal["global", "project", "model_config"]
# What a limit counts: a project's usage (its own row or the global default)
# or one ModelConfig's usage across all projects.
CountedScope = Literal["project", "model_config"]
LimitType = Literal["rpm", "daily_tokens", "monthly_tokens", "monthly_budget_usd"]


class UsageLimitSet(BaseModel):
    """The limits for one scope. A null or missing limit means unlimited.

    Setting a scope replaces all four limits, so a field left out is cleared.
    """

    rpm_limit: int | None = Field(default=None, ge=1)
    daily_token_limit: int | None = Field(default=None, ge=1)
    monthly_token_limit: int | None = Field(default=None, ge=1)
    monthly_budget_usd: Decimal | None = Field(
        default=None, ge=0, max_digits=12, decimal_places=2
    )


class UsageLimitResponse(UsageLimitSet):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    scope: UsageLimitScopeName
    project_id: str | None
    model_config_id: UUID | None
    created_at: datetime
    updated_at: datetime


class UsageLimitExceededResponse(BaseModel):
    """Body of a 429 (rate limit) or 402 (token quota or budget) response."""

    detail: str
    code: Literal["usage_limit_exceeded"] = "usage_limit_exceeded"
    limit_type: LimitType
    scope: CountedScope
    limit: Decimal
    used: Decimal
    reset_at: datetime
