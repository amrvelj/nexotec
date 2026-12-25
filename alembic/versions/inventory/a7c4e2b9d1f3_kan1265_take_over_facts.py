"""stock_item take-over facts — keys, tyres, condition and the low-km mark (KAN-1265 PR 12a)

Five nullable columns on `stock_item` (Anto, 25.12.2026, rulings bb–dd): `key_count`, `tyres` (a
StoredEnum with its CHECK), `take_over_condition`, and the mark a booking below an earlier km leaves
(`odometer_earlier_km`, `odometer_earlier_source`, a StoredEnum with its CHECK). Every existing car
holds none of them (all null): nothing is backfilled, so it renders under `--sql` too.

Revision ID: a7c4e2b9d1f3
Revises: d63721dd26cc
Create Date: 2026-12-25 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.core.enum_type import enum_check_condition, enum_check_name

# revision identifiers, used by Alembic.
revision: str = "a7c4e2b9d1f3"
down_revision: str | Sequence[str] | None = "d63721dd26cc"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Literals, as the migration stands (ADR-133): `TakeOverTyres` and `EarlierOdometerSource`.
_TYRES = ["summer_mounted", "summer_and_winter", "winter_mounted"]
_SOURCES = ["valuation", "recorded"]
_TYRES_CHECK = enum_check_name("stock_item", "tyres")
_SOURCE_CHECK = enum_check_name("stock_item", "odometer_earlier_source")


def upgrade() -> None:
    op.add_column("stock_item", sa.Column("key_count", sa.SmallInteger(), nullable=True))
    op.add_column("stock_item", sa.Column("tyres", sa.String(length=24), nullable=True))
    op.create_check_constraint(_TYRES_CHECK, "stock_item", enum_check_condition("tyres", _TYRES))
    op.add_column("stock_item", sa.Column("take_over_condition", sa.Text(), nullable=True))
    op.add_column("stock_item", sa.Column("odometer_earlier_km", sa.Integer(), nullable=True))
    op.add_column("stock_item", sa.Column("odometer_earlier_source", sa.String(length=16), nullable=True))
    op.create_check_constraint(
        _SOURCE_CHECK, "stock_item", enum_check_condition("odometer_earlier_source", _SOURCES)
    )


def downgrade() -> None:
    op.drop_constraint(_SOURCE_CHECK, "stock_item", type_="check")
    op.drop_column("stock_item", "odometer_earlier_source")
    op.drop_column("stock_item", "odometer_earlier_km")
    op.drop_column("stock_item", "take_over_condition")
    op.drop_constraint(_TYRES_CHECK, "stock_item", type_="check")
    op.drop_column("stock_item", "tyres")
    op.drop_column("stock_item", "key_count")
