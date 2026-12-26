"""KAN-942: where a Kontrollschild of the register comes from

`vehicle_plate.source`: `register` (recorded on purpose — every row that exists) or
`workshop_before_vin` («Werkstatt, vor der VIN»; Anto, 2026-12-15: the plate the workshop typed for a
car before its VIN, recorded unverified when the VIN gave the car its record).

The constant default fills the existing rows without rewriting the table, and stays, so an instance
of the release before this one, still serving during the deploy, writes `register`.

Revision ID: 3f8c1d5b7a26
Revises: 20e812c01588
Create Date: 2026-12-25 18:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op
from app.core.enum_type import enum_check_condition, enum_check_name

# revision identifiers, used by Alembic.
revision: str = "3f8c1d5b7a26"
down_revision: str | Sequence[str] | None = "20e812c01588"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CHECK = enum_check_name("vehicle_plate", "source")


def upgrade() -> None:
    op.add_column(
        "vehicle_plate", sa.Column("source", sa.String(length=32), server_default="register", nullable=False)
    )
    op.create_check_constraint(
        _CHECK, "vehicle_plate", enum_check_condition("source", ["register", "workshop_before_vin"])
    )


def downgrade() -> None:
    op.drop_constraint(_CHECK, "vehicle_plate", type_="check")
    op.drop_column("vehicle_plate", "source")
