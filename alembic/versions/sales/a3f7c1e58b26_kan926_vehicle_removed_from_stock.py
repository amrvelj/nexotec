"""KAN-926: «Fahrzeug nicht mehr im Lager» on open offers and pending contracts

Stock publishes `inventory.stock_item.deleted` when a dealer deletes a pipeline car; Sales' consumer
stamps `vehicle_removed_from_stock_at` on every draft or open offer and every pending contract on
that car, and on their deal rows. A column beside KAN-553's `vehicle_changed_at`, not a value in it:
a deletion can be neither refreshed nor ignored, only answered with another car.

Nullable, no backfill: no stock car was ever deleted before this. The downgrade drops the three
columns; the nightly check names the deals to mark again after a new upgrade.

Revision ID: a3f7c1e58b26
Revises: cf27666017a8
Create Date: 2026-12-26 23:20:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a3f7c1e58b26"
down_revision: str | Sequence[str] | None = "cf27666017a8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLES = ("sales_offer", "sales_contract", "sales_deal")


def upgrade() -> None:
    for table in _TABLES:
        op.add_column(table, sa.Column("vehicle_removed_from_stock_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    for table in reversed(_TABLES):
        op.drop_column(table, "vehicle_removed_from_stock_at")
