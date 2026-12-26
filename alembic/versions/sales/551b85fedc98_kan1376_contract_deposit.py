"""KAN-1376 (HO-02): the deposit agreed on a contract

`sales_contract` gains «Anzahlung» (`deposit_amount`) and «zahlbar bis» (`deposit_due_date`), and
`sales_deal` the same two for the view «Übergaben». Nullable, nothing backfilled: no contract
ever recorded a deposit.

`sales_contract_deposit_agreement` holds what is agreed after signing, one row per change, beside
the frozen contract (ADR-408 (1)); the database refuses UPDATE and DELETE on it (ADR-276).

Adding nullable columns is a metadata-only change on Postgres, so neither table is rewritten.

Downgrade drops the table with its rows and the four columns. A signed deposit is then left only
in the contract's version row and in `sales.contract.confirmed`.

Revision ID: 551b85fedc98
Revises: b5c2f8a6d419
Create Date: 2026-12-25 20:12:44.118302

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

import app.core.types
from app.core.append_only import allow_changes, refuse_changes


# revision identifiers, used by Alembic.
revision: str = '551b85fedc98'
down_revision: Union[str, Sequence[str], None] = 'b5c2f8a6d419'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('sales_contract_deposit_agreement',
    sa.Column('contract_id', app.core.types.GUID(), nullable=False),
    sa.Column('amount', sa.DECIMAL(precision=12, scale=2), nullable=False),
    sa.Column('due_date', sa.Date(), nullable=True),
    sa.Column('agreed_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('agreed_by', app.core.types.GUID(), nullable=True, comment='Owned by the platform context (User). No DB-level FK.'),
    sa.Column('agreed_by_label', sa.String(length=200), nullable=True),
    sa.Column('id', app.core.types.GUID(), nullable=False),
    sa.Column('tenant_id', app.core.types.GUID(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_sales_contract_deposit_agreement_contract', 'sales_contract_deposit_agreement', ['tenant_id', 'contract_id'], unique=False)
    op.create_index(op.f('ix_sales_contract_deposit_agreement_tenant_id'), 'sales_contract_deposit_agreement', ['tenant_id'], unique=False)
    refuse_changes(op.get_bind(), 'sales_contract_deposit_agreement')
    op.add_column('sales_contract', sa.Column('deposit_amount', sa.DECIMAL(precision=12, scale=2), nullable=True))
    op.add_column('sales_contract', sa.Column('deposit_due_date', sa.Date(), nullable=True))
    op.add_column('sales_deal', sa.Column('deposit_amount', sa.DECIMAL(precision=12, scale=2), nullable=True))
    op.add_column('sales_deal', sa.Column('deposit_due_date', sa.Date(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('sales_deal', 'deposit_due_date')
    op.drop_column('sales_deal', 'deposit_amount')
    op.drop_column('sales_contract', 'deposit_due_date')
    op.drop_column('sales_contract', 'deposit_amount')
    allow_changes(op.get_bind(), 'sales_contract_deposit_agreement')
    op.drop_index(op.f('ix_sales_contract_deposit_agreement_tenant_id'), table_name='sales_contract_deposit_agreement')
    op.drop_index('ix_sales_contract_deposit_agreement_contract', table_name='sales_contract_deposit_agreement')
    op.drop_table('sales_contract_deposit_agreement')
