"""stock_item: the Standtage at the last nightly ageing check (KAN-926, FR-I-14, ADR-NEW-926)

`ageing_checked_days` is what makes the ageing alert fire once per threshold
crossed: the nightly job compares it with today's Standtage. A car in stock
at the upgrade is stamped with the days it has now, counted as the read counts
them (Swiss calendar days from the purchase date, else from the Swiss day it
came on the lot), so the first run does not announce every old car at once.
A car that comes on the lot later starts at null and is told every threshold
it reaches. One plain UPDATE, so it renders under `--sql` too.

Revision ID: 4c7f1e92ab38
Revises: d63721dd26cc
Create Date: 2026-12-25 18:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "4c7f1e92ab38"
down_revision: str | Sequence[str] | None = "d63721dd26cc"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("stock_item", sa.Column("ageing_checked_days", sa.Integer(), nullable=True))
    op.execute(
        "UPDATE stock_item SET ageing_checked_days = GREATEST("
        "(now() AT TIME ZONE 'Europe/Zurich')::date"
        " - COALESCE(purchase_date, (in_stock_at AT TIME ZONE 'Europe/Zurich')::date), 0)"
        " WHERE in_stock_at IS NOT NULL AND left_stock_at IS NULL"
    )


def downgrade() -> None:
    op.drop_column("stock_item", "ageing_checked_days")
