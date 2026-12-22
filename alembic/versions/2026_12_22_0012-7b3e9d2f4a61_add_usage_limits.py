"""add usage limits

Revision ID: 7b3e9d2f4a61
Revises: 5e8a2c4d1f70
Create Date: 2026-12-22 00:00:00.000000

Additive only (expand/contract rule in AGENTS.md): a new table, and two
indexes on completion_requests for the usage sums the limit check runs.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7b3e9d2f4a61"
down_revision: str | None = "5e8a2c4d1f70"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "usage_limits",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("scope", sa.String(length=20), nullable=False),
        sa.Column("project_id", sa.String(length=255), nullable=True),
        sa.Column("model_config_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("rpm_limit", sa.Integer(), nullable=True),
        sa.Column("daily_token_limit", sa.Integer(), nullable=True),
        sa.Column("monthly_token_limit", sa.Integer(), nullable=True),
        sa.Column("monthly_budget_usd", sa.Numeric(12, 2), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint(
            "(scope = 'global' AND project_id IS NULL AND model_config_id IS NULL)"
            " OR (scope = 'project' AND project_id IS NOT NULL"
            " AND model_config_id IS NULL)"
            " OR (scope = 'model_config' AND model_config_id IS NOT NULL"
            " AND project_id IS NULL)",
            name="ck_usage_limits_scope_target",
        ),
        sa.ForeignKeyConstraint(["model_config_id"], ["model_configs.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_usage_limits_deleted_at"), "usage_limits", ["deleted_at"])
    op.create_index(
        "uq_usage_limits_global",
        "usage_limits",
        ["scope"],
        unique=True,
        postgresql_where=sa.text("scope = 'global' AND deleted_at IS NULL"),
    )
    op.create_index(
        "uq_usage_limits_project",
        "usage_limits",
        ["project_id"],
        unique=True,
        postgresql_where=sa.text("scope = 'project' AND deleted_at IS NULL"),
    )
    op.create_index(
        "uq_usage_limits_model_config",
        "usage_limits",
        ["model_config_id"],
        unique=True,
        postgresql_where=sa.text("scope = 'model_config' AND deleted_at IS NULL"),
    )
    op.create_index(
        "ix_completion_requests_project_id_created_at",
        "completion_requests",
        ["project_id", "created_at"],
    )
    op.create_index(
        "ix_completion_requests_model_config_slug_created_at",
        "completion_requests",
        ["model_config_slug", "created_at"],
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(
        "ix_completion_requests_model_config_slug_created_at",
        table_name="completion_requests",
    )
    op.drop_index(
        "ix_completion_requests_project_id_created_at",
        table_name="completion_requests",
    )
    op.drop_index("uq_usage_limits_model_config", table_name="usage_limits")
    op.drop_index("uq_usage_limits_project", table_name="usage_limits")
    op.drop_index("uq_usage_limits_global", table_name="usage_limits")
    op.drop_index(op.f("ix_usage_limits_deleted_at"), table_name="usage_limits")
    op.drop_table("usage_limits")
