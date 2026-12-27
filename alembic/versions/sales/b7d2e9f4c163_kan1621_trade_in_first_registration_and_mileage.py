"""KAN-1621: the trade-in car's first registration and mileage on the offer and the contract

`sales_offer` and `sales_contract` gain `trade_in_first_registration` and `trade_in_mileage`: what the
trade-in valuation holds, frozen with the deal and printed on both documents. Nullable, nothing
backfilled: the figures are the valuation context's, which a Sales migration does not read. An unsigned
deal takes them from its valuation when it is next printed or signed; a contract signed before this
stays as it was signed.

Downgrade drops the columns.

Revision ID: b7d2e9f4c163
Revises: e4a1c7d93b20
Create Date: 2026-12-27 21:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b7d2e9f4c163"
down_revision: str | Sequence[str] | None = "e4a1c7d93b20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLES = ("sales_offer", "sales_contract")


def upgrade() -> None:
    for table in _TABLES:
        op.add_column(table, sa.Column("trade_in_first_registration", sa.Date(), nullable=True))
        op.add_column(table, sa.Column("trade_in_mileage", sa.Integer(), nullable=True))


def downgrade() -> None:
    for table in _TABLES:
        op.drop_column(table, "trade_in_mileage")
        op.drop_column(table, "trade_in_first_registration")
