"""kan1882 the closure an absence was entered from (KAN-1882)

`worktime_absence.source_closure_id`, empty on every absence there is, and at most
one approved absence per person and closure.

Revision ID: 3c85f1a9d6e4
Revises: e27b60c48d1f
Create Date: 2026-12-30 09:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

import app.core.types

# revision identifiers, used by Alembic.
revision: str = '3c85f1a9d6e4'
down_revision: Union[str, Sequence[str], None] = 'e27b60c48d1f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_WHERE = "source_closure_id IS NOT NULL AND state = 'approved'"


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('worktime_absence', sa.Column('source_closure_id', app.core.types.GUID(), nullable=True, comment='Owned by the platform context (LocationClosure.id). No DB-level FK.'))
    op.create_index('uq_worktime_absence_closure_user', 'worktime_absence', ['tenant_id', 'source_closure_id', 'user_id'], unique=True, postgresql_where=sa.text(_WHERE), sqlite_where=sa.text(_WHERE))


def downgrade() -> None:
    """Downgrade schema: the absences stay, from which closure they came is lost."""
    op.drop_index('uq_worktime_absence_closure_user', table_name='worktime_absence', postgresql_where=sa.text(_WHERE), sqlite_where=sa.text(_WHERE))
    op.drop_column('worktime_absence', 'source_closure_id')
