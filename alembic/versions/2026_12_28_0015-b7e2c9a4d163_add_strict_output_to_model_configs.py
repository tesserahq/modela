"""add strict_output to model_configs

Revision ID: b7e2c9a4d163
Revises: 9d3f5a7c1e28
Create Date: 2026-12-28 00:00:00.000000

Additive only (expand/contract rule in AGENTS.md): one column with a server
default, so every existing ModelConfig is off.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b7e2c9a4d163"
down_revision: str | None = "9d3f5a7c1e28"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "model_configs",
        sa.Column(
            "strict_output",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("model_configs", "strict_output")
