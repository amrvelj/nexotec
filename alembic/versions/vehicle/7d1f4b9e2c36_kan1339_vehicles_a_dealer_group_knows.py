"""KAN-1339: vehicle_group_vehicle, the vehicle records a dealer group knows

The list «Fahrzeuge» shows only the cars the caller's group has dealt with (Anto, 2026-12-15 and
2026-12-22; ADR-NEW-1339, amending ADR-043: looking a car up stays global, listing does not).
Vehicle sits below every context that knows why (ADR-131), so it keeps its own projection: one row
per dealer group and record, fed by their facts through the outbox, by Vehicle's own writes and by
the daily fill (`app/group_vehicle_fill.py`). `group_id` is platform's id, without a foreign key.

`vehicle_group_vehicle_fill` holds one row once the projection was filled for the first time. Until
then the list also reads Vehicle's own rows of the group. A database without any vehicle record has
nothing to fill, so its marker is written here (an offline `--sql` render writes the same
conditional INSERT).

No other context's table is read here: the fill does that through each `public` module after the
deploy (staging: `scripts/staging_start.py`; elsewhere the worker's daily job on its first poll).

Revision ID: 7d1f4b9e2c36
Revises: 20e812c01588
Create Date: 2026-12-25 20:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op
from app.core.uuid7 import uuid7

# revision identifiers, used by Alembic.
revision: str = "7d1f4b9e2c36"
down_revision: str | Sequence[str] | None = "20e812c01588"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "vehicle_group_vehicle",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "group_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
            comment="Owned by the platform context (DealerGroup.id). No DB-level FK.",
        ),
        sa.Column("vehicle_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("vehicle_mdm.id"), nullable=False),
        sa.Column("known_since", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("group_id", "vehicle_id", name="uq_vehicle_group_vehicle_group_id_vehicle_id"),
    )
    op.create_index("ix_vehicle_group_vehicle_vehicle_id", "vehicle_group_vehicle", ["vehicle_id"])
    op.create_table(
        "vehicle_group_vehicle_fill",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("rows_added", sa.Integer(), nullable=False),
    )
    op.execute(
        "INSERT INTO vehicle_group_vehicle_fill (id, completed_at, rows_added) "
        f"SELECT '{uuid7()}'::uuid, now(), 0 WHERE NOT EXISTS (SELECT 1 FROM vehicle_mdm)"
    )


def downgrade() -> None:
    op.drop_table("vehicle_group_vehicle_fill")
    op.drop_index("ix_vehicle_group_vehicle_vehicle_id", table_name="vehicle_group_vehicle")
    op.drop_table("vehicle_group_vehicle")
