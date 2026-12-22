import uuid

from sqlalchemy import (
    CheckConstraint,
    Column,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import UUID

from app.db import Base
from app.models.mixins import SoftDeleteMixin, TimestampMixin


class UsageLimitScope:
    GLOBAL = "global"
    PROJECT = "project"
    MODEL_CONFIG = "model_config"

    ALL = (GLOBAL, PROJECT, MODEL_CONFIG)


class UsageLimit(Base, TimestampMixin, SoftDeleteMixin):
    """Rate limits, token quotas and a monthly USD budget for one scope.

    The ``global`` row is the default for every project: a project without its
    own row is held to it, counting that project's usage. A ``model_config``
    row caps one ModelConfig across all projects, on top of the project's
    limits. A null limit means unlimited.
    """

    __tablename__ = "usage_limits"
    __table_args__ = (
        CheckConstraint(
            "(scope = 'global' AND project_id IS NULL AND model_config_id IS NULL)"
            " OR (scope = 'project' AND project_id IS NOT NULL"
            " AND model_config_id IS NULL)"
            " OR (scope = 'model_config' AND model_config_id IS NOT NULL"
            " AND project_id IS NULL)",
            name="ck_usage_limits_scope_target",
        ),
        Index(
            "uq_usage_limits_global",
            "scope",
            unique=True,
            postgresql_where=text("scope = 'global' AND deleted_at IS NULL"),
        ),
        Index(
            "uq_usage_limits_project",
            "project_id",
            unique=True,
            postgresql_where=text("scope = 'project' AND deleted_at IS NULL"),
        ),
        Index(
            "uq_usage_limits_model_config",
            "model_config_id",
            unique=True,
            postgresql_where=text("scope = 'model_config' AND deleted_at IS NULL"),
        ),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    scope = Column(String(20), nullable=False)
    project_id = Column(String(255), nullable=True)
    model_config_id = Column(
        UUID(as_uuid=True), ForeignKey("model_configs.id"), nullable=True
    )
    rpm_limit = Column(Integer, nullable=True)
    daily_token_limit = Column(Integer, nullable=True)
    monthly_token_limit = Column(Integer, nullable=True)
    monthly_budget_usd = Column(Numeric(12, 2), nullable=True)
