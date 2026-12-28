"""add usage attribution to completion requests

Revision ID: c4e81b7a2d59
Revises: 7b3e9d2f4a61
Create Date: 2026-12-28 00:00:00.000000

Additive only (expand/contract rule in AGENTS.md): three nullable columns.
Earlier rows stay NULL, which reads as unattributed.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c4e81b7a2d59"
down_revision: str | None = "7b3e9d2f4a61"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "completion_requests", sa.Column("job", sa.String(length=100), nullable=True)
    )
    op.add_column(
        "completion_requests",
        sa.Column("prompt_version", sa.String(length=100), nullable=True),
    )
    op.add_column(
        "completion_requests",
        sa.Column("account_hash", sa.String(length=64), nullable=True),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("completion_requests", "account_hash")
    op.drop_column("completion_requests", "prompt_version")
    op.drop_column("completion_requests", "job")
