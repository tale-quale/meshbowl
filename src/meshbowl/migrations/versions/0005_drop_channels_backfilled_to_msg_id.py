"""drop channels.backfilled_to_msg_id

Revision ID: 0005
Revises: 0004
Create Date: 2026-10-05
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Unused since `0001`: nothing reads or writes it, and the gap design refused
    # to reuse it (ADR-107, ADR-117).
    op.drop_column("channels", "backfilled_to_msg_id")


def downgrade() -> None:
    op.add_column("channels", sa.Column("backfilled_to_msg_id", sa.BigInteger(), nullable=True))
