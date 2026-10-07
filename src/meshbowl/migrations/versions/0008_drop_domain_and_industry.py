"""delete the axes domain and industry

Revision ID: 0008
Revises: 0007
Create Date: 2026-10-07
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Keywords and groups replaced the two axes, and the owner accepted the groups
    # (ADR-125, ADR-130, ADR-131). Deleting the two `facets` rows is the whole delete:
    # their values, aliases, item assignments and proposals go by the cascades of `0001`.
    op.execute("DELETE FROM facets WHERE key IN ('domain', 'industry')")
    op.drop_constraint("ck_facets_key", "facets", type_="check")
    op.create_check_constraint("ck_facets_key", "facets", "key IN ('event_type', 'geo')")


def downgrade() -> None:
    # The two axes come back empty, with the flags `configs/facets.yaml` gave them. What
    # the upgrade deleted is not restored: the old code fills the axes again from the
    # cached answers (ADR-131).
    op.drop_constraint("ck_facets_key", "facets", type_="check")
    op.create_check_constraint(
        "ck_facets_key", "facets", "key IN ('domain', 'industry', 'event_type', 'geo')"
    )
    op.execute(
        "INSERT INTO facets (key, label_ru, is_multi, is_required, max_values) VALUES "
        "('domain', 'Область', true, true, 3), "
        "('industry', 'Отрасль применения', true, false, 2)"
    )
