"""KAN-1103: «Selbstkontrolle» — the person who worked on the order checks it, with a reason

Build slice 1, section 3.6, check 33; Anto's ruling 227 (9.12.2026) amends ruling 43.

- `service_order_quality_check.self_check` (bool, default false): every existing check was made by
  somebody who had not clocked on the order (ruling 43 refused anybody else), so every existing row
  is false — the server default fills them; no backfill.
- `service_order_quality_check.self_check_reason` (text, at most the note's length): why nobody
  else checks it. Null on every existing row.
- `ck_service_order_quality_check_self_check_reason`: a self-check has a reason that is not blank,
  any other check has none. The table stays append-only (nothing updates a check).

Downgrade: the constraint and both columns go; a self-check then reads as an ordinary check by
its checker.

Revision ID: e7a3c1d9b524
Revises: c4f8a2d6e913
Create Date: 2026-12-10 14:30:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'e7a3c1d9b524'
down_revision: str | Sequence[str] | None = 'c4f8a2d6e913'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table('service_order_quality_check') as batch:
        batch.add_column(sa.Column('self_check', sa.Boolean(), server_default=sa.text('false'), nullable=False))
        batch.add_column(sa.Column('self_check_reason', sa.String(length=1000), nullable=True))
        batch.create_check_constraint(
            'ck_service_order_quality_check_self_check_reason',
            '(self_check AND self_check_reason IS NOT NULL AND length(trim(self_check_reason)) > 0)'
            ' OR (NOT self_check AND self_check_reason IS NULL)',
        )


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('service_order_quality_check') as batch:
        batch.drop_constraint('ck_service_order_quality_check_self_check_reason', type_='check')
        batch.drop_column('self_check_reason')
        batch.drop_column('self_check')
