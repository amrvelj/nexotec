"""kan1874 the absences an overruled warning was about (KAN-1874; ADR-522 (5))

`planning_overruled_warning.absence_ids`: which approved absences a booking was
made against, so that an absence approved later is told from them and marks the
booking. Empty for every other warning. No row to fill: the first warning about
an absence is written by the release that brings this column.

Downgrade: the ids go; the warnings stay.

Revision ID: a6f0c39d7b14
Revises: 91d4e6b2c7f0
Create Date: 2026-12-30 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a6f0c39d7b14'
down_revision: Union[str, Sequence[str], None] = '91d4e6b2c7f0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('planning_overruled_warning', sa.Column('absence_ids', sa.JSON(none_as_null=True), nullable=True, comment='Owned by the worktime context (WorktimeAbsence.id). No DB-level FK.'))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('planning_overruled_warning', 'absence_ids')
