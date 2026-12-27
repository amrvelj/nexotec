"""KAN-1112: the row of a car a dealer group knows carries what the list «Fahrzeuge» sorts and filters by

The list worked make, model, variant, mileage, plate and equipment out for every
car of the group on every request; at 200'000 cars that is seconds. The values
are now kept on `vehicle_group_vehicle`, one row per dealer group and car, where
an index on (group, value, car) can serve a sort (ADR-NEW-1112). What each one
is: `app/vehicle/services/list_values.py`.

Additive: every column is nullable, none is required of a writer that does not
know it. `refresh_due_on` starts at 1900-01-01, «nobody has worked this row out
yet»: the list works such a row out live, so rows the release before this one
inserts while a deploy runs both are right too. The next revision fills the
rows, the one after it builds the indexes.

**Downgrade** drops the columns. Nothing is lost: each value is a copy.

Revision ID: 4f8a2c6d1e97
Revises: 7d3f1b9a4c62
Create Date: 2026-12-26 23:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

import app.core.types
from alembic import op
from app.core.enum_type import enum_check_condition, enum_check_name

revision: str = "4f8a2c6d1e97"
down_revision: str | Sequence[str] | None = "7d3f1b9a4c62"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "vehicle_group_vehicle"
_ENUMS = {
    "identifier_kind": ["vin", "chassis_number"],
    "catalogue_match_status": ["matched", "unverified"],
    "vehicle_status": ["active", "exported", "scrapped", "stolen"],
}
_COPY = "Copy of vehicle_mdm.{} (KAN-1112, services/list_values.py)."


def _columns() -> list[sa.Column]:
    copied: list[tuple[str, sa.types.TypeEngine]] = [
        ("vin", sa.String(length=17)),
        ("vehicle_number", sa.String(length=16)),
        ("stammnummer", sa.String(length=9)),
        ("type_approval_number", sa.String(length=6)),
        ("identifier_kind", sa.String(length=16)),
        ("catalogue_match_status", sa.String(length=16)),
        ("vehicle_status", sa.String(length=16)),
        ("first_registration_date", sa.Date()),
        ("catalogue_variant_id", app.core.types.GUID()),
        ("created_at", app.core.types.UTCDateTime()),
        ("updated_at", app.core.types.UTCDateTime()),
    ]
    worked_out: list[tuple[str, sa.types.TypeEngine]] = [
        ("grid_make", sa.String(length=120)),
        ("grid_model", sa.String(length=120)),
        ("grid_variant", sa.String(length=160)),
        ("grid_mileage", sa.Integer()),
        ("grid_plate", sa.String(length=16)),
        *((f"grid_{name}_sort", sa.String(length=200)) for name in _EQUIPMENT),
        *((f"{name}_search", sa.Text()) for name in _EQUIPMENT),
    ]
    return [
        *(sa.Column(name, type_, nullable=True, comment=_COPY.format(name)) for name, type_ in copied),
        *(sa.Column(name, type_, nullable=True) for name, type_ in worked_out),
        sa.Column(
            "refresh_due_on",
            sa.Date(),
            nullable=True,
            server_default=sa.text("'1900-01-01'"),
            comment="The Swiss day from which the row's values may no longer be the car's; "
            "1900-01-01: never worked out. Null: they hold until somebody writes.",
        ),
    ]


_EQUIPMENT = ("ausstattung_codes", "extras", "eigenschaften", "provider_ausstattung")


def upgrade() -> None:
    for column in _columns():
        op.add_column(_TABLE, column)
    for column_name, values in _ENUMS.items():
        op.create_check_constraint(
            enum_check_name(_TABLE, column_name), _TABLE, enum_check_condition(column_name, values)
        )


def downgrade() -> None:
    for column_name in _ENUMS:
        op.drop_constraint(enum_check_name(_TABLE, column_name), _TABLE, type_="check")
    for column in reversed(_columns()):
        op.drop_column(_TABLE, column.name)
