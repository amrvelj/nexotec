"""KAN-964: the package has versions, «Rechnungsbereit» can be taken back, Finance's word

Ruling 207 of 5.12.2026; ADR-278 (5), (6), (7); ADR-276; slice 1, checks 53 and 54.

- `service_order_billing_package`: `version_number` (1, 2, … per order). The unique
  `service_order_id` becomes unique (`service_order_id`, `version_number`). Every package made
  before is version 1 (a backfill of the one value it can have: an order had one package).
- `service_order_billing_withdrawal`: a version taken back — reason, who (the name as it stood),
  when. One per version.
- `service_order_billing_invoice`: Finance's word that it issued an invoice from a version.
- The database refuses UPDATE and DELETE on all three (`app.core.append_only`, Postgres only).

Downgrade: the refusals go; then the withdrawals and invoices with their tables; every version
above 1 is deleted (an order had one package before), and the unique `service_order_id` returns.
Said here, since a downgrade cannot keep what only the new tables and versions hold.

Revision ID: 5c8a1e3f7d20
Revises: 3e5d0b7c9a41
Create Date: 2026-12-08 14:10:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa

import app.core.types
from alembic import op
from app.core.append_only import allow_changes, refuse_changes

# revision identifiers, used by Alembic.
revision: str = '5c8a1e3f7d20'
down_revision: Union[str, Sequence[str], None] = '3e5d0b7c9a41'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_OWNER_USER = 'Owned by the platform context (User.id). No DB-level FK.'


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column('id', app.core.types.GUID(), nullable=False),
        sa.Column('tenant_id', app.core.types.GUID(), nullable=False),
        sa.Column('created_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
        sa.Column('updated_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
        sa.Column('created_by', app.core.types.GUID(), nullable=True),
        sa.Column('updated_by', app.core.types.GUID(), nullable=True),
    ]


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('service_order_billing_package', sa.Column('version_number', sa.Integer(), nullable=True))
    op.execute("UPDATE service_order_billing_package SET version_number = 1")
    op.alter_column('service_order_billing_package', 'version_number', nullable=False)
    op.drop_constraint('service_order_billing_package_service_order_id_key', 'service_order_billing_package',
                       type_='unique')
    op.create_unique_constraint('uq_service_order_billing_package_version', 'service_order_billing_package',
                                ['service_order_id', 'version_number'])
    op.create_check_constraint('ck_service_order_billing_package_version_number', 'service_order_billing_package',
                               'version_number >= 1')

    op.create_table('service_order_billing_withdrawal',
    sa.Column('package_id', app.core.types.GUID(), nullable=False),
    sa.Column('service_order_id', app.core.types.GUID(), nullable=False),
    sa.Column('reason', sa.String(length=500), nullable=False),
    sa.Column('withdrawn_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('withdrawn_by', app.core.types.GUID(), nullable=False, comment=_OWNER_USER),
    sa.Column('withdrawn_by_label', sa.String(length=200), nullable=False),
    *_timestamps(),
    sa.CheckConstraint('length(trim(reason)) > 0', name='ck_service_order_billing_withdrawal_reason'),
    sa.ForeignKeyConstraint(['package_id'], ['service_order_billing_package.id'], ),
    sa.ForeignKeyConstraint(['service_order_id'], ['service_order.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('package_id')
    )
    op.create_index('ix_service_order_billing_withdrawal_order', 'service_order_billing_withdrawal',
                    ['service_order_id'], unique=False)
    op.create_index(op.f('ix_service_order_billing_withdrawal_tenant_id'), 'service_order_billing_withdrawal',
                    ['tenant_id'], unique=False)

    op.create_table('service_order_billing_invoice',
    sa.Column('package_id', app.core.types.GUID(), nullable=False),
    sa.Column('service_order_id', app.core.types.GUID(), nullable=False),
    sa.Column('invoice_id', app.core.types.GUID(), nullable=False,
              comment='Owned by the finance context (the invoice). No DB-level FK.'),
    sa.Column('issued_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    *_timestamps(),
    sa.ForeignKeyConstraint(['package_id'], ['service_order_billing_package.id'], ),
    sa.ForeignKeyConstraint(['service_order_id'], ['service_order.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('package_id')
    )
    op.create_index('ix_service_order_billing_invoice_order', 'service_order_billing_invoice',
                    ['service_order_id'], unique=False)
    op.create_index(op.f('ix_service_order_billing_invoice_tenant_id'), 'service_order_billing_invoice',
                    ['tenant_id'], unique=False)

    for table in ('service_order_billing_package', 'service_order_billing_withdrawal', 'service_order_billing_invoice'):
        refuse_changes(op.get_bind(), table)


def downgrade() -> None:
    """Downgrade schema."""
    for table in ('service_order_billing_package', 'service_order_billing_withdrawal', 'service_order_billing_invoice'):
        allow_changes(op.get_bind(), table)
    op.drop_index(op.f('ix_service_order_billing_invoice_tenant_id'), table_name='service_order_billing_invoice')
    op.drop_index('ix_service_order_billing_invoice_order', table_name='service_order_billing_invoice')
    op.drop_table('service_order_billing_invoice')
    op.drop_index(op.f('ix_service_order_billing_withdrawal_tenant_id'), table_name='service_order_billing_withdrawal')
    op.drop_index('ix_service_order_billing_withdrawal_order', table_name='service_order_billing_withdrawal')
    op.drop_table('service_order_billing_withdrawal')
    op.execute("DELETE FROM service_order_billing_package WHERE version_number > 1")
    op.drop_constraint('ck_service_order_billing_package_version_number', 'service_order_billing_package',
                       type_='check')
    op.drop_constraint('uq_service_order_billing_package_version', 'service_order_billing_package', type_='unique')
    op.create_unique_constraint('service_order_billing_package_service_order_id_key', 'service_order_billing_package',
                                ['service_order_id'])
    op.drop_column('service_order_billing_package', 'version_number')
