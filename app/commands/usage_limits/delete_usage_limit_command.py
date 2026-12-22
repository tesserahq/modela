from sqlalchemy.orm import Session

from app.models.usage_limit import UsageLimit
from app.repositories.usage_limit_repository import UsageLimitRepository


class DeleteUsageLimitCommand:
    """Remove a scope's limits: a project falls back to the global default,
    a ModelConfig to no cap of its own, and without a global row projects
    without their own row are unlimited."""

    def __init__(self, db: Session):
        self.repository = UsageLimitRepository(db)

    def execute(self, record: UsageLimit) -> None:
        self.repository.delete_record(record.id)
