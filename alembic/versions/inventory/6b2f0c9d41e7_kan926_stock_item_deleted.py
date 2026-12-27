"""stock_item: a free pipeline car can be deleted, and the row stays (KAN-926)

`deleted_at`, `deleted_by` and `deleted_by_label` (FR-I-04, ADR-NEW-926), and the CHECK that a deleted
row is a free car never bought: nothing can reserve, buy or sell it afterwards. The columns are new and
null on every row, so nothing is backfilled and the CHECK holds for every existing row.

The unique indexes that free the car's VIN and configuration are the next revision's (built
CONCURRENTLY, so in a migration of their own).

The downgrade refuses while a deleted car exists: without the column the car would be back in stock.

Revision ID: 6b2f0c9d41e7
Revises: 40d23521f852
Create Date: 2026-12-26 22:55:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

import app.core.types
from alembic import context, op

# revision identifiers, used by Alembic.
revision: str = "6b2f0c9d41e7"
down_revision: str | Sequence[str] | None = "40d23521f852"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "stock_item"
_CHECK = "ck_stock_item_deleted_is_a_free_pipeline_car"


def upgrade() -> None:
    op.add_column(_TABLE, sa.Column("deleted_at", app.core.types.UTCDateTime(timezone=True), nullable=True))
    op.add_column(
        _TABLE,
        sa.Column(
            "deleted_by",
            app.core.types.GUID(),
            nullable=True,
            comment="Owned by the platform context (User.id). No DB-level FK.",
        ),
    )
    op.add_column(_TABLE, sa.Column("deleted_by_label", sa.String(length=200), nullable=True))
    op.create_check_constraint(
        _CHECK,
        _TABLE,
        "deleted_at IS NULL OR (lifecycle_status = 'pipeline' AND reservation_state = 'none' "
        "AND active_reservation_id IS NULL AND reserved_by_contract_id IS NULL AND vehicle_id IS NULL "
        "AND in_stock_at IS NULL AND purchase_price IS NULL AND left_stock_at IS NULL)",
    )


def downgrade() -> None:
    if context.is_offline_mode():
        op.execute("-- check for deleted cars skipped: it reads rows and needs a live database")
    else:
        deleted = op.get_bind().execute(sa.text(f"SELECT count(*) FROM {_TABLE} WHERE deleted_at IS NOT NULL")).scalar()
        if deleted:
            raise RuntimeError(
                f"{deleted} deleted stock item(s) would be back in stock without `deleted_at`: decide on each before "
                "downgrading (KAN-926)."
            )
    op.drop_constraint(_CHECK, _TABLE, type_="check")
    op.drop_column(_TABLE, "deleted_by_label")
    op.drop_column(_TABLE, "deleted_by")
    op.drop_column(_TABLE, "deleted_at")
