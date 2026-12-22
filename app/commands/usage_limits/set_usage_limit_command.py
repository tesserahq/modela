from uuid import UUID

from sqlalchemy.orm import Session

from app.models.usage_limit import UsageLimit
from app.repositories.usage_limit_repository import UsageLimitRepository
from app.schemas.usage_limit import UsageLimitSet


class SetUsageLimitCommand:
    """Create or replace the limits for one scope: global, a project or a ModelConfig."""

    def __init__(self, db: Session):
        self.db = db
        self.repository = UsageLimitRepository(db)

    def execute(
        self,
        scope: str,
        payload: UsageLimitSet,
        *,
        project_id: str | None = None,
        model_config_id: UUID | None = None,
    ) -> UsageLimit:
        record = self.repository.get_for_target(
            scope, project_id=project_id, model_config_id=model_config_id
        )
        if record is None:
            return self.repository.add(
                UsageLimit(
                    scope=scope,
                    project_id=project_id,
                    model_config_id=model_config_id,
                    **payload.model_dump(),
                )
            )
        for field, value in payload.model_dump().items():
            setattr(record, field, value)
        self.db.flush()
        self.db.refresh(record)
        return record
