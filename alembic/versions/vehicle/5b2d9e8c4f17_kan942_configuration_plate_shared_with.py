"""KAN-942: «Wechselschild», answered for a car before its VIN

`vehicle_configuration.plate_shared_with_id`: the other car's assignment in the group's register that
the configuration's plate is to be shared with (Anto, 2026-12-24). The desk answers it in «Neuer
Auftrag»; the car has no record yet, so the pair is formed when its VIN gives it one. Nullable, no
backfill: nobody was asked before.

Revision ID: 5b2d9e8c4f17
Revises: 3f8c1d5b7a26
Create Date: 2026-12-25 21:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op
from app.core.types import GUID

# revision identifiers, used by Alembic.
revision: str = "5b2d9e8c4f17"
down_revision: str | Sequence[str] | None = "3f8c1d5b7a26"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_FK = "vehicle_configuration_plate_shared_with_id_fkey"


def upgrade() -> None:
    op.add_column("vehicle_configuration", sa.Column("plate_shared_with_id", GUID(), nullable=True))
    op.create_foreign_key(_FK, "vehicle_configuration", "vehicle_plate", ["plate_shared_with_id"], ["id"])


def downgrade() -> None:
    op.drop_constraint(_FK, "vehicle_configuration", type_="foreignkey")
    op.drop_column("vehicle_configuration", "plate_shared_with_id")
