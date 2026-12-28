"""add log_content to model_configs

Revision ID: 9d3f5a7c1e28
Revises: c4e81b7a2d59
Create Date: 2026-12-28 00:00:00.000000

Additive only (expand/contract rule in AGENTS.md): one column with a server
default, so every existing ModelConfig is off.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "9d3f5a7c1e28"
down_revision: str | None = "c4e81b7a2d59"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "model_configs",
        sa.Column(
            "log_content",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("model_configs", "log_content")
