"""vehicle_sale_plate - which plate assignment a sales contract gave its car (KAN-1379)

Sales states a contract's plate again with every correction. Vehicle remembers per contract the last
statement it applied and the assignment that one recorded, so a correction takes back that assignment
and an older statement arriving late changes nothing. `contract_id` is Sales' id (three-column pattern:
the contract number is its label); `plate_id` names this context's own row.
Schema only: an empty table, no data moved and no other context's table read, so it renders under
`--sql` too. A contract invoiced before this has no row; its first correction finds the assignment by
car, plate and first day.

Revision ID: b7d3f0a95c21
Revises: e6c47f0b82a5
Create Date: 2026-12-28 23:30:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "b7d3f0a95c21"
down_revision: Union[str, Sequence[str], None] = "e6c47f0b82a5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "vehicle_sale_plate",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "contract_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
            comment="Owned by the sales context (SalesContract.id). No DB-level FK.",
        ),
        sa.Column("contract_number", sa.String(length=16), nullable=True),
        sa.Column("contract_number_refreshed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("plate_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("vehicle_plate.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "contract_id", name="uq_vehicle_sale_plate_tenant_id_contract_id"),
    )
    op.create_index("ix_vehicle_sale_plate_tenant_id", "vehicle_sale_plate", ["tenant_id"])


def downgrade() -> None:
    op.drop_index("ix_vehicle_sale_plate_tenant_id", table_name="vehicle_sale_plate")
    op.drop_table("vehicle_sale_plate")
