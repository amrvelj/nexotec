"""KAN-949: an odometer reading may come from Stock's purchase of the car

`vehicle_odometer_reading.source` gains `stock_purchase`: the mileage Stock held
when it bought the car, recorded on its vehicle-mdm record by Vehicle's consumer of
`inventory.pipeline_vehicle.vin_assigned` (`app/vehicle/services/stock_purchase_record.py`).
The column's CHECK (KAN-175, `ck_vehicle_odometer_reading_source_enum`) is replaced
by one that admits the new value; no row changes.

Downgrade: refused while a `stock_purchase` reading exists (the old CHECK could not
be created over it, and guessing another source for it would falsify the record);
otherwise the old CHECK comes back.

Revision ID: ac7b26e881bd
Revises: 3a9e5c1f7b24
Create Date: 2026-12-08 15:52:59.441373

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import context, op

revision: str = "ac7b26e881bd"
down_revision: str | Sequence[str] | None = "3a9e5c1f7b24"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "vehicle_odometer_reading"
# enum_check_name / enum_check_condition's exact wording (tests/test_migrated_enum_checks.py), frozen here.
_CHECK = "ck_vehicle_odometer_reading_source_enum"
_OLD_CONDITION = "\"source\" IN ('service_visit', 'sale', 'valuation', 'manual', 'import')"
_NEW_CONDITION = "\"source\" IN ('service_visit', 'sale', 'valuation', 'manual', 'import', 'stock_purchase')"


def upgrade() -> None:
    op.drop_constraint(_CHECK, _TABLE, type_="check")
    op.create_check_constraint(_CHECK, _TABLE, _NEW_CONDITION)


def downgrade() -> None:
    if context.is_offline_mode():
        op.execute(f"-- KAN-949: the check for '{_TABLE}' rows with source 'stock_purchase' needs a live database")
        held = 0
    else:
        held = op.get_bind().execute(sa.text(f"SELECT count(*) FROM {_TABLE} WHERE source = 'stock_purchase'")).scalar()
    if held:
        raise RuntimeError(
            f"{held} odometer reading(s) carry source 'stock_purchase'; the old CHECK cannot hold them. "
            "Downgrade refused rather than rewriting the readings' provenance."
        )
    op.drop_constraint(_CHECK, _TABLE, type_="check")
    op.create_check_constraint(_CHECK, _TABLE, _OLD_CONDITION)
