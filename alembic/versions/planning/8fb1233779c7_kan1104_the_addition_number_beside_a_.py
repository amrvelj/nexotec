"""KAN-1104: the addition number beside a booking's job label

A work booking for an addition job «Ergänzung n» (KAN-1005 PR-6, ADR-332)
keeps n beside the plain job label, so the planner can compose
«Ergänzung n: <label>» in the viewer's language (ADR-345). Nullable, no
backfill: a migration of planning's chain cannot read Aftersales' jobs, and
additions exist only since 2026-12-09, so a booking written before keeps the
plain label until it is booked again (a restamp through planning.public would
be Aftersales' call, not built); every booking written from now on carries the
number. The composed text is never stored.

Revision ID: 8fb1233779c7
Revises: c67a9b5d1f52
Create Date: 2026-12-10 10:47:03.017549

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '8fb1233779c7'
down_revision: Union[str, Sequence[str], None] = 'c67a9b5d1f52'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('planning_booking', sa.Column('job_addition_number', sa.Integer(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('planning_booking', 'job_addition_number')
