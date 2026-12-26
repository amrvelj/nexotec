"""KAN-942: the workshop order keeps its car's VIN beside the car's name

The workshop names a car «Kontrollschild · Marke Modell» (Anto, 2026-12-24), so the VIN leaves
`service_order.vehicle_label`. `vehicle_vin` keeps it for the order list's search and column: a copy
written and refreshed with the label (rule 2), null while the car has no VIN.

Existing orders: null here — a migration never reads another context's table. The nightly
`aftersales.order_labels` fills it the next night, in the same write that renames the car; until then
the old label still carries the VIN, so the search finds it.

Revision ID: 8a2e6f4c9d13
Revises: c5e1a7d3f902
Create Date: 2026-12-25 18:05:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "8a2e6f4c9d13"
down_revision: str | Sequence[str] | None = "c5e1a7d3f902"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("service_order", sa.Column("vehicle_vin", sa.String(length=17), nullable=True))


def downgrade() -> None:
    op.drop_column("service_order", "vehicle_vin")
