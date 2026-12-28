import uuid

from sqlalchemy import Column, ForeignKey, Index, Integer, Numeric, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.db import Base
from app.models.mixins import TimestampMixin


class CompletionRequest(Base, TimestampMixin):
    __tablename__ = "completion_requests"
    __table_args__ = (
        Index("ix_completion_requests_project_id", "project_id"),
        # Usage sums for the limit check (app/services/usage_limits.py).
        Index(
            "ix_completion_requests_project_id_created_at", "project_id", "created_at"
        ),
        Index(
            "ix_completion_requests_model_config_slug_created_at",
            "model_config_slug",
            "created_at",
        ),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    request_id = Column(String(255), nullable=False, index=True)
    project_id = Column(String(255), nullable=False, default="*")
    model_config_slug = Column(String(255), nullable=True)
    provider = Column(String(100), nullable=False)
    model = Column(String(255), nullable=False)
    input_tokens = Column(Integer, nullable=True)
    output_tokens = Column(Integer, nullable=True)
    latency_ms = Column(Integer, nullable=True)
    cost_estimate_usd = Column(Numeric(12, 8), nullable=False, default=0)
    # Why the provider stopped: `length` means the output was cut short.
    finish_reason = Column(String(50), nullable=True)
    # Attribution the caller sends (app/inference/attribution.py).
    job = Column(String(100), nullable=True)
    prompt_version = Column(String(100), nullable=True)
    account_hash = Column(String(64), nullable=True)
    created_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_by = relationship("User", backref="completion_requests")
