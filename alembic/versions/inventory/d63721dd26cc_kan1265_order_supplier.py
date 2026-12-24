"""stock_item «Bestellt bei» — the contact a car not yet bought was ordered from (KAN-1265 PR 9a-1)

Three nullable columns on `stock_item`, the three-column pattern (rule 2):
the contact's id (contact's, no FK), its name and when the name was last
read. Separate from `supplier_*`, which a storno clears. Every existing car
names no order supplier (all null), so nothing is backfilled and it renders
under `--sql` too.

Revision ID: d63721dd26cc
Revises: eb52bba82151
Create Date: 2026-12-24 10:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

import app.core.types
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d63721dd26cc"
down_revision: str | Sequence[str] | None = "eb52bba82151"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "stock_item",
        sa.Column(
            "ordered_from_contact_id",
            app.core.types.GUID(),
            nullable=True,
            comment="Owned by the contact context (Contact.id). No DB-level FK.",
        ),
    )
    op.add_column("stock_item", sa.Column("ordered_from_label", sa.String(length=200), nullable=True))
    op.add_column(
        "stock_item",
        sa.Column("ordered_from_label_refreshed_at", app.core.types.UTCDateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("stock_item", "ordered_from_label_refreshed_at")
    op.drop_column("stock_item", "ordered_from_label")
    op.drop_column("stock_item", "ordered_from_contact_id")
