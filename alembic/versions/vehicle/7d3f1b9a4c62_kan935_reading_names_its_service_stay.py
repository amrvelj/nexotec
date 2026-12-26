"""KAN-935: a «service visit» odometer reading names the workshop stay it comes from

«VIN korrigieren» on a workshop order moves the mileages its car's stays
recorded to the corrected car. To find exactly those rows, a reading keeps the
stay's id, which of its two mileages it is (arrival or departure), and when the
fact that placed it occurred (facts are delivered at least once and in no fixed
order). One row per stay and moment is the partial unique index.

Additive: three nullable columns, no row is written. A reading recorded before
this keeps them null; the first correction of its stay finds it by the wrong
car, Betrieb, day and value, and names the stay then
(`app/vehicle/services/service_stay_readings.py`).

**Downgrade** drops the three columns. The readings stay where they are; which
stay they came from is lost.

Revision ID: 7d3f1b9a4c62
Revises: 7d1f4b9e2c36
Create Date: 2026-12-25 20:10:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

import app.core.types
from alembic import op
from app.core.enum_type import enum_check_condition, enum_check_name

revision: str = "7d3f1b9a4c62"
down_revision: str | Sequence[str] | None = "7d1f4b9e2c36"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "vehicle_odometer_reading"
_MOMENT_CHECK = enum_check_name(_TABLE, "service_stay_moment")
_STAY_CHECK = "ck_vehicle_odometer_reading_service_stay"
_STAY_INDEX = "uq_vehicle_odometer_reading_service_stay"


def upgrade() -> None:
    op.add_column(
        _TABLE,
        sa.Column(
            "service_stay_id",
            app.core.types.GUID(),
            nullable=True,
            comment="Owned by the aftersales context (ServiceStay.id). No DB-level FK; the stay may have ended in another.",
        ),
    )
    op.add_column(_TABLE, sa.Column("service_stay_moment", sa.String(length=16), nullable=True))
    op.add_column(_TABLE, sa.Column("service_stay_stated_at", app.core.types.UTCDateTime(), nullable=True))
    op.create_check_constraint(
        _MOMENT_CHECK, _TABLE, enum_check_condition("service_stay_moment", ["arrival", "departure"])
    )
    op.create_check_constraint(
        _STAY_CHECK,
        _TABLE,
        "(service_stay_id IS NULL) = (service_stay_moment IS NULL)"
        " AND (service_stay_id IS NULL) = (service_stay_stated_at IS NULL)",
    )
    op.create_index(
        _STAY_INDEX,
        _TABLE,
        ["service_stay_id", "service_stay_moment"],
        unique=True,
        postgresql_where=sa.text("service_stay_id IS NOT NULL"),
        sqlite_where=sa.text("service_stay_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index(_STAY_INDEX, table_name=_TABLE)
    op.drop_constraint(_STAY_CHECK, _TABLE, type_="check")
    op.drop_constraint(_MOMENT_CHECK, _TABLE, type_="check")
    op.drop_column(_TABLE, "service_stay_stated_at")
    op.drop_column(_TABLE, "service_stay_moment")
    op.drop_column(_TABLE, "service_stay_id")
