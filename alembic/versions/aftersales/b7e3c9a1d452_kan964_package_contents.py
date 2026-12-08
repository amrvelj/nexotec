"""KAN-964 criterion 7: the package is complete — date of the work, address, car

ADR-278 (4); slice 1 check 54, slice 2 section 3.8; Anto's answers of 2026-12-08 (D1 = A: the day
the work was finished; D2 = A: the billing address if usable, else the domicile). ADR-327.

`service_order_billing_package` gains what Finance needs without reading today's data:
`contents_recorded`, `work_date`, `invoice_recipient_address_kind` / `_address`, `vehicle_id`,
`vehicle_vin`, `vehicle_plate`, `vehicle_mileage`. No backfill: a version made before this
revision did not keep them, and the table is append-only (ADR-276) — it reads
`contents_recorded = false` and its fields stay empty. Adding a column fires no row trigger, so
the refusal of UPDATE and DELETE stays in place throughout.

Downgrade: the columns and their checks go (and with them what the versions made since kept).

Revision ID: b7e3c9a1d452
Revises: 5c8a1e3f7d20
Create Date: 2026-12-08 22:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

import app.core.types
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'b7e3c9a1d452'
down_revision: str | Sequence[str] | None = '5c8a1e3f7d20'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = 'service_order_billing_package'


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(_TABLE, sa.Column('contents_recorded', sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column(_TABLE, sa.Column('work_date', sa.Date(), nullable=True))
    op.add_column(_TABLE, sa.Column('invoice_recipient_address_kind', sa.String(length=16), nullable=True))
    op.add_column(_TABLE, sa.Column('invoice_recipient_address', sa.JSON(), nullable=True))
    op.add_column(_TABLE, sa.Column(
        'vehicle_id', app.core.types.GUID(), nullable=True,
        comment='Owned by the vehicle context (VehicleMdm.id). No DB-level FK.',
    ))
    op.add_column(_TABLE, sa.Column('vehicle_vin', sa.String(length=32), nullable=True))
    op.add_column(_TABLE, sa.Column('vehicle_plate', sa.String(length=32), nullable=True))
    op.add_column(_TABLE, sa.Column('vehicle_mileage', sa.Integer(), nullable=True))
    op.create_check_constraint(
        'ck_service_order_billing_package_address_kind', _TABLE,
        "invoice_recipient_address_kind IS NULL OR invoice_recipient_address_kind IN ('billing', 'domicile', 'none')",
    )
    op.create_check_constraint(
        'ck_service_order_billing_package_address', _TABLE,
        "(invoice_recipient_address IS NULL)"
        " = (invoice_recipient_address_kind IS NULL OR invoice_recipient_address_kind = 'none')",
    )
    op.create_check_constraint(
        'ck_service_order_billing_package_contents', _TABLE,
        "NOT contents_recorded OR (work_date IS NOT NULL AND invoice_recipient_address_kind IS NOT NULL"
        " AND vehicle_id IS NOT NULL AND vehicle_vin IS NOT NULL)",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('ck_service_order_billing_package_contents', _TABLE, type_='check')
    op.drop_constraint('ck_service_order_billing_package_address', _TABLE, type_='check')
    op.drop_constraint('ck_service_order_billing_package_address_kind', _TABLE, type_='check')
    for column in (
        'vehicle_mileage', 'vehicle_plate', 'vehicle_vin', 'vehicle_id', 'invoice_recipient_address',
        'invoice_recipient_address_kind', 'work_date', 'contents_recorded',
    ):
        op.drop_column(_TABLE, column)
