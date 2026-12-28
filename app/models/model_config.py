import uuid

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import relationship

from app.db import Base
from app.models.mixins import SoftDeleteMixin, TimestampMixin

model_config_mcp_servers = Table(
    "model_config_mcp_servers",
    Base.metadata,
    Column(
        "model_config_id",
        UUID(as_uuid=True),
        ForeignKey("model_configs.id"),
        primary_key=True,
    ),
    Column(
        "mcp_server_id",
        UUID(as_uuid=True),
        ForeignKey("mcp_servers.id"),
        primary_key=True,
    ),
    Column("created_at", DateTime(), nullable=False, server_default=text("now()")),
)


class ModelConfig(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "model_configs"
    __table_args__ = (
        Index(
            "uq_model_configs_slug",
            "slug",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    slug = Column(String(255), nullable=False)
    name = Column(String(255), nullable=False)
    provider = Column(String(100), nullable=False)
    model = Column(String(255), nullable=False)
    system_prompt_id = Column(
        UUID(as_uuid=True),
        ForeignKey("system_prompts.id", ondelete="RESTRICT"),
        nullable=True,
    )
    temperature = Column(Float, nullable=True)
    max_tokens = Column(Integer, nullable=True)
    top_p = Column(Float, nullable=True)
    output_schema = Column(JSONB, nullable=True)
    params = Column(JSONB, nullable=True)
    config_type = Column(String(50), nullable=False, default="chat")
    is_default = Column(Boolean, nullable=False, default=False, index=True)
    max_tool_rounds = Column(Integer, nullable=True)
    enabled_tools = Column(ARRAY(String), nullable=True)
    # Opt-in for the Chat Completions `events` channel (PRD 0022): callers may
    # receive validated MCP domain events only when the config owner allows it.
    expose_events = Column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # Opt-in for storing prompts and responses. Nothing stores them today; PRD
    # 0017 must check this before any content leaves the request. Linden's
    # configs stay off: its calls are memoryless.
    log_content = Column(Boolean, nullable=False, default=False, server_default="false")
    # Opt-in for the provider's strict mode on `output_schema`. Off by default:
    # providers refuse schemas over their complexity limits, and some configs
    # (the scans) are over Anthropic's.
    strict_output = Column(
        Boolean, nullable=False, default=False, server_default="false"
    )

    system_prompt = relationship(
        "SystemPrompt",
        foreign_keys=[system_prompt_id],
        lazy="select",
    )

    mcp_servers = relationship(
        "MCPServer",
        secondary=model_config_mcp_servers,
        lazy="select",
    )
