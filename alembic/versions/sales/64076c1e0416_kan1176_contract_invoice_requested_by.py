"""KAN-1176: who requested a contract's invoice

`sales_contract.invoice_requested_by` (the user, platform's id, no FK) and
`invoice_requested_by_label` (the name as it stood at the request, never
refreshed), set by «Rechnung anfordern» beside `invoice_requested_at`.

No backfill: a contract requested before this revision keeps its day only;
the audit log names who asked there.

Downgrade drops both columns.

Revision ID: 64076c1e0416
Revises: bb179d5be587
Create Date: 2026-12-18 11:00:24.966770

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

import app.core.types

# revision identifiers, used by Alembic.
revision: str = '64076c1e0416'
down_revision: Union[str, Sequence[str], None] = 'bb179d5be587'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'sales_contract',
        sa.Column(
            'invoice_requested_by',
            app.core.types.GUID(),
            nullable=True,
            comment='Owned by the platform context (User). No DB-level FK.',
        ),
    )
    op.add_column('sales_contract', sa.Column('invoice_requested_by_label', sa.String(length=200), nullable=True))


def downgrade() -> None:
    op.drop_column('sales_contract', 'invoice_requested_by_label')
    op.drop_column('sales_contract', 'invoice_requested_by')
