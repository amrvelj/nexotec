"""kan963 parts supplier (KAN-963; Aftersales build slice 2, section 3.2; ADR-262 (2), ADR-267)

What Parts keeps about a supplier, per Betrieb: `parts_supplier` — the contact's
id with its label and stamp (rule 2's three-column pattern; Contact's id, no
foreign key), our account number with him, the shop's address, the e-mail for
orders, the usual delivery time, «order by», and the two return periods in
whole days. One row per Betrieb and contact; the `(id, tenant_id)` unique
constraint is the target of the composite foreign keys of the tables that will
name a supplier (the article's supplier number and preferred supplier).

Seeds nothing: a row comes into being the first time something is saved about
a supplier.

Revision ID: 1c791546828a
Revises: 945a50d99ab1
Create Date: 2026-12-05 10:58:29.993550

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

import app.core.types

# revision identifiers, used by Alembic.
revision: str = '1c791546828a'
down_revision: Union[str, Sequence[str], None] = '945a50d99ab1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('parts_supplier',
    sa.Column('contact_id', app.core.types.GUID(), nullable=False, comment='Owned by the contact context (Contact.id). No DB-level FK.'),
    sa.Column('contact_label', sa.String(length=200), nullable=False),
    sa.Column('contact_label_refreshed_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('account_number', sa.String(length=60), nullable=True),
    sa.Column('shop_url', sa.String(length=500), nullable=True),
    sa.Column('order_email', sa.String(length=254), nullable=True),
    sa.Column('delivery_times', sa.String(length=300), nullable=True),
    sa.Column('order_cutoff', sa.String(length=300), nullable=True),
    sa.Column('return_days', sa.Integer(), nullable=True),
    sa.Column('old_parts_return_days', sa.Integer(), nullable=True),
    sa.Column('id', app.core.types.GUID(), nullable=False),
    sa.Column('tenant_id', app.core.types.GUID(), nullable=False, comment='Owned by the platform context (Dealership.id). No DB-level FK.'),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('created_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('updated_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('created_by', app.core.types.GUID(), nullable=True),
    sa.Column('updated_by', app.core.types.GUID(), nullable=True),
    sa.CheckConstraint('old_parts_return_days IS NULL OR (old_parts_return_days >= 1 AND old_parts_return_days <= 3650)', name='ck_parts_supplier_old_parts_return_days'),
    sa.CheckConstraint('return_days IS NULL OR (return_days >= 1 AND return_days <= 3650)', name='ck_parts_supplier_return_days'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('id', 'tenant_id', name='uq_parts_supplier_id_tenant_id'),
    sa.UniqueConstraint('tenant_id', 'contact_id', name='uq_parts_supplier_tenant_contact')
    )
    op.create_index(op.f('ix_parts_supplier_contact_id'), 'parts_supplier', ['contact_id'], unique=False)
    op.create_index(op.f('ix_parts_supplier_tenant_id'), 'parts_supplier', ['tenant_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_parts_supplier_tenant_id'), table_name='parts_supplier')
    op.drop_index(op.f('ix_parts_supplier_contact_id'), table_name='parts_supplier')
    op.drop_table('parts_supplier')
