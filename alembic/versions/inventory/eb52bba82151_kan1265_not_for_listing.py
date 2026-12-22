"""stock_item «Nicht inserieren» — when and by whom a car was marked not to be listed (KAN-1265 PR 5)

Three nullable columns on `stock_item`: the time, the user id (platform's,
no FK) and the name as it stood. Every existing car is unmarked (all null),
so nothing is backfilled and it renders under `--sql` too.

Revision ID: eb52bba82151
Revises: 9b1e4d7c2a60
Create Date: 2026-12-22 13:20:03.244515

"""

from collections.abc import Sequence

import sqlalchemy as sa

import app.core.types
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "eb52bba82151"
down_revision: str | Sequence[str] | None = "9b1e4d7c2a60"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("stock_item", sa.Column("not_for_listing_at", app.core.types.UTCDateTime(timezone=True), nullable=True))
    op.add_column(
        "stock_item",
        sa.Column(
            "not_for_listing_by",
            app.core.types.GUID(),
            nullable=True,
            comment="Owned by the platform context (User.id). No DB-level FK.",
        ),
    )
    op.add_column("stock_item", sa.Column("not_for_listing_by_label", sa.String(length=200), nullable=True))


def downgrade() -> None:
    op.drop_column("stock_item", "not_for_listing_by_label")
    op.drop_column("stock_item", "not_for_listing_by")
    op.drop_column("stock_item", "not_for_listing_at")
