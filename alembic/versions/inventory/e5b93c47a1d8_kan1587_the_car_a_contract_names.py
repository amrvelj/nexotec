"""inventory_sales_contract: the stock car a contract names (KAN-1587, ADR-420 (4))

Stock's projection of Sales' contracts learns which stock car each contract names, and whether it was
ever told. Three columns and a CHECK: a car that is not known is never named.

Rows that exist take their car from Stock's own reservations: the one item a contract reserves today is
the car it names. A contract that reserves none, or more than one, stays unknown. No row of Sales is
read (ADR-131). `named_stock_item_stated_at` stays null for them, so the next fact replaces the value.

Revision ID: e5b93c47a1d8
Revises: d17a5e8c3f60
Create Date: 2026-12-28 22:10:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

import app.core.types
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e5b93c47a1d8"
down_revision: str | Sequence[str] | None = "d17a5e8c3f60"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "inventory_sales_contract"
_CHECK = "ck_inventory_sales_contract_named_stock_item_known"


def upgrade() -> None:
    op.add_column(_TABLE, sa.Column("named_stock_item_id", app.core.types.GUID(), nullable=True))
    op.add_column(
        _TABLE, sa.Column("named_stock_item_known", sa.Boolean(), server_default=sa.text("false"), nullable=False)
    )
    op.add_column(_TABLE, sa.Column("named_stock_item_stated_at", app.core.types.UTCDateTime(), nullable=True))
    op.create_check_constraint(_CHECK, _TABLE, "named_stock_item_id IS NULL OR named_stock_item_known")
    op.execute(
        """
        UPDATE inventory_sales_contract AS contract
        SET named_stock_item_id = held.stock_item_id, named_stock_item_known = true
        FROM (
            SELECT tenant_id, reserved_by_contract_id, (array_agg(id))[1] AS stock_item_id
            FROM stock_item
            WHERE reservation_state = 'reserved' AND reserved_by_contract_id IS NOT NULL
            GROUP BY tenant_id, reserved_by_contract_id
            HAVING count(*) = 1
        ) AS held
        WHERE held.tenant_id = contract.tenant_id AND held.reserved_by_contract_id = contract.contract_id
        """
    )


def downgrade() -> None:
    op.drop_constraint(_CHECK, _TABLE, type_="check")
    op.drop_column(_TABLE, "named_stock_item_stated_at")
    op.drop_column(_TABLE, "named_stock_item_known")
    op.drop_column(_TABLE, "named_stock_item_id")
