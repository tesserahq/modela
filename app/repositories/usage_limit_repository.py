from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.models.completion_request import CompletionRequest
from app.models.usage_limit import UsageLimit, UsageLimitScope
from app.repositories.soft_delete_repository import SoftDeleteRepository


class UsageLimitRepository(SoftDeleteRepository[UsageLimit]):
    def __init__(self, db: Session):
        super().__init__(db, UsageLimit)

    def list_query(self) -> Select:
        return select(UsageLimit).order_by(UsageLimit.scope, UsageLimit.created_at)

    def get_global(self) -> UsageLimit | None:
        return self._first(UsageLimit.scope == UsageLimitScope.GLOBAL)

    def get_for_project(self, project_id: str) -> UsageLimit | None:
        return self._first(
            UsageLimit.scope == UsageLimitScope.PROJECT,
            UsageLimit.project_id == project_id,
        )

    def get_for_model_config(self, model_config_id: UUID) -> UsageLimit | None:
        return self._first(
            UsageLimit.scope == UsageLimitScope.MODEL_CONFIG,
            UsageLimit.model_config_id == model_config_id,
        )

    def get_for_target(
        self,
        scope: str,
        *,
        project_id: str | None = None,
        model_config_id: UUID | None = None,
    ) -> UsageLimit | None:
        if scope == UsageLimitScope.PROJECT:
            return self.get_for_project(project_id)
        if scope == UsageLimitScope.MODEL_CONFIG:
            return self.get_for_model_config(model_config_id)
        return self.get_global()

    def add(self, record: UsageLimit) -> UsageLimit:
        self.db.add(record)
        self.db.flush()
        self.db.refresh(record)
        return record

    def _first(self, *conditions) -> UsageLimit | None:
        return self.db.execute(
            select(UsageLimit).where(*conditions, UsageLimit.deleted_at.is_(None))
        ).scalar_one_or_none()


class UsageTotals:
    """Token and cost sums from the usage log for one scope and window."""

    def __init__(self, tokens: int, cost_usd: Decimal) -> None:
        self.tokens = tokens
        self.cost_usd = cost_usd


def usage_since(
    db: Session,
    since: datetime,
    *,
    project_id: str | None = None,
    model_config_slug: str | None = None,
) -> UsageTotals:
    """Sum tokens and estimated cost logged at or after ``since``."""
    query = select(
        func.coalesce(
            func.sum(
                func.coalesce(CompletionRequest.input_tokens, 0)
                + func.coalesce(CompletionRequest.output_tokens, 0)
            ),
            0,
        ),
        func.coalesce(func.sum(CompletionRequest.cost_estimate_usd), 0),
    ).where(CompletionRequest.created_at >= since)
    if project_id is not None:
        query = query.where(CompletionRequest.project_id == project_id)
    if model_config_slug is not None:
        query = query.where(CompletionRequest.model_config_slug == model_config_slug)
    tokens, cost = db.execute(query).one()
    return UsageTotals(int(tokens), Decimal(cost))
