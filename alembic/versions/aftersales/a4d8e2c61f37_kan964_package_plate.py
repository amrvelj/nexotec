"""KAN-964 PR-3: the package keeps the car's plate (Anto's D4 = A of 2026-12-09)

ADR-278 (4); slice 1 check 54; ADR-085 amended (the plate read at «Rechnungsbereit», logged, not
counted); ADR-327. `service_order_billing_package.vehicle_plate`, nullable: the car's current
plate when the version is made, null when it had none; and `vehicle_plate_recorded`, false on
every version made before this revision — so a version of PR-2 (21f9031) says «not recorded»,
never «no plate». No backfill: the table is append-only (ADR-276); adding a column fires no row
trigger.

Downgrade: the check and both columns go, and with them the plates the versions made since kept.

Revision ID: a4d8e2c61f37
Revises: b7e3c9a1d452
Create Date: 2026-12-09 07:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'a4d8e2c61f37'
down_revision: Union[str, Sequence[str], None] = 'b7e3c9a1d452'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('service_order_billing_package', sa.Column('vehicle_plate', sa.String(length=32), nullable=True))
    op.add_column('service_order_billing_package', sa.Column(
        'vehicle_plate_recorded', sa.Boolean(), server_default=sa.false(), nullable=False,
    ))
    op.create_check_constraint(
        'ck_service_order_billing_package_plate', 'service_order_billing_package',
        'vehicle_plate IS NULL OR vehicle_plate_recorded',
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('ck_service_order_billing_package_plate', 'service_order_billing_package', type_='check')
    op.drop_column('service_order_billing_package', 'vehicle_plate_recorded')
    op.drop_column('service_order_billing_package', 'vehicle_plate')
