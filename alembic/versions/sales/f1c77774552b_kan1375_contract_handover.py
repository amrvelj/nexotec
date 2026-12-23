"""KAN-1375 (HO-01): the agreed handover of a signed contract

`sales_contract_handover`: one row per contract at most (`uq_sales_contract_handover_contract`),
beside the contract with its own version (ADR-408 (1)), holding «Übergabe am» (`delivery_date`),
the optional time (`delivery_time`) and «voraussichtlich» (`delivery_tentative`). No row exists
until a seller first sets the handover; nothing is backfilled (no screen ever filled the
contract's own `delivery_date`).

`sales_deal` gains the same three facts for the view «Übergaben» (null / false on every existing
row: no handover was ever agreed). Nullable columns and a NOT NULL with a constant default are
metadata-only changes on Postgres 11+, so the list table is not rewritten.

Downgrade drops the three deal columns and the table.

Revision ID: f1c77774552b
Revises: 64076c1e0416
Create Date: 2026-12-23 14:07:19.404415

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

import app.core.types


# revision identifiers, used by Alembic.
revision: str = 'f1c77774552b'
down_revision: Union[str, Sequence[str], None] = '64076c1e0416'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('sales_contract_handover',
    sa.Column('contract_id', app.core.types.GUID(), nullable=False),
    sa.Column('delivery_date', sa.Date(), nullable=True),
    sa.Column('delivery_time', sa.Time(), nullable=True),
    sa.Column('delivery_tentative', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('id', app.core.types.GUID(), nullable=False),
    sa.Column('tenant_id', app.core.types.GUID(), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('created_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('updated_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('created_by', app.core.types.GUID(), nullable=True),
    sa.Column('updated_by', app.core.types.GUID(), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('contract_id', name='uq_sales_contract_handover_contract')
    )
    op.create_index(op.f('ix_sales_contract_handover_tenant_id'), 'sales_contract_handover', ['tenant_id'], unique=False)
    op.add_column('sales_deal', sa.Column('delivery_date', sa.Date(), nullable=True))
    op.add_column('sales_deal', sa.Column('delivery_time', sa.String(length=5), nullable=True))
    op.add_column('sales_deal', sa.Column('delivery_tentative', sa.Boolean(), server_default='false', nullable=False))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('sales_deal', 'delivery_tentative')
    op.drop_column('sales_deal', 'delivery_time')
    op.drop_column('sales_deal', 'delivery_date')
    op.drop_index(op.f('ix_sales_contract_handover_tenant_id'), table_name='sales_contract_handover')
    op.drop_table('sales_contract_handover')
