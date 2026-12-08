"""KAN-1005: «done for» a technician and worked time added at the desk

Ruling 211 of 5.12.2026; build slice 1, sections 3.3 and 3.5, checks 50 and 51.

- `service_order_position`: `done_recorded_by`, `done_recorded_by_label`, `done_reason` — a
  labour position marked done at the desk for a named technician says who recorded it (the
  name as it stood) and why; `done_by` is the technician. All three or none, only when done.
- `service_order_clock`: `recorded_by`, `recorded_by_label`, `recorded_at`, `recorded_reason`
  and the stop cause `added_at_desk` — worked time the desk added for a technician who did not
  clock, written as a stopped clock.

No backfill: every existing position and clock was done or clocked by the person himself.

Downgrade: the clocks the desk added are deleted with their corrections (they cannot be told
apart from the person's own once the columns go), then the columns and the stop cause go.

Revision ID: 3e5d0b7c9a41
Revises: a7c3e1f05b92
Create Date: 2026-12-08 13:20:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa

import app.core.types
from alembic import op
from app.core.enum_type import enum_check_condition, enum_check_name

# revision identifiers, used by Alembic.
revision: str = '3e5d0b7c9a41'
down_revision: Union[str, Sequence[str], None] = 'a7c3e1f05b92'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_OWNER = 'Owned by the platform context (User.id). No DB-level FK.'
_STOP_CAUSES = ['by_person', 'next_start', 'position_done', 'job_stopped']
_STOP_CAUSE_CHECK = enum_check_name('service_order_clock', 'stop_cause')

_DONE_FOR = (
    "(done_recorded_by IS NULL AND done_recorded_by_label IS NULL AND done_reason IS NULL) "
    "OR (state = 'done' AND done_recorded_by IS NOT NULL AND done_recorded_by_label IS NOT NULL "
    "AND done_reason IS NOT NULL AND length(trim(done_reason)) > 0)"
)
_RECORDED = (
    "(stop_cause = 'added_at_desk' AND recorded_by IS NOT NULL AND recorded_by_label IS NOT NULL "
    "AND recorded_at IS NOT NULL AND recorded_reason IS NOT NULL AND length(trim(recorded_reason)) > 0) "
    "OR ((stop_cause IS NULL OR stop_cause <> 'added_at_desk') AND recorded_by IS NULL "
    "AND recorded_by_label IS NULL AND recorded_at IS NULL AND recorded_reason IS NULL)"
)


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('service_order_position', sa.Column('done_recorded_by', app.core.types.GUID(), nullable=True, comment=_OWNER))
    op.add_column('service_order_position', sa.Column('done_recorded_by_label', sa.String(length=200), nullable=True))
    op.add_column('service_order_position', sa.Column('done_reason', sa.String(length=500), nullable=True))
    op.create_check_constraint('ck_service_order_position_done_for', 'service_order_position', _DONE_FOR)

    op.add_column('service_order_clock', sa.Column('recorded_by', app.core.types.GUID(), nullable=True, comment=_OWNER))
    op.add_column('service_order_clock', sa.Column('recorded_by_label', sa.String(length=200), nullable=True))
    op.add_column('service_order_clock', sa.Column('recorded_at', app.core.types.UTCDateTime(timezone=True), nullable=True))
    op.add_column('service_order_clock', sa.Column('recorded_reason', sa.String(length=500), nullable=True))
    op.drop_constraint(_STOP_CAUSE_CHECK, 'service_order_clock', type_='check')
    op.create_check_constraint(
        _STOP_CAUSE_CHECK, 'service_order_clock', enum_check_condition('stop_cause', [*_STOP_CAUSES, 'added_at_desk'])
    )
    op.create_check_constraint('ck_service_order_clock_recorded', 'service_order_clock', _RECORDED)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('ck_service_order_clock_recorded', 'service_order_clock', type_='check')
    added = "SELECT id FROM service_order_clock WHERE stop_cause = 'added_at_desk'"
    op.execute(f"DELETE FROM service_order_work_follow WHERE clock_id IN ({added})")
    op.execute(f"DELETE FROM service_order_clock_correction WHERE clock_id IN ({added})")
    op.execute("DELETE FROM service_order_clock WHERE stop_cause = 'added_at_desk'")
    op.drop_constraint(_STOP_CAUSE_CHECK, 'service_order_clock', type_='check')
    op.create_check_constraint(_STOP_CAUSE_CHECK, 'service_order_clock', enum_check_condition('stop_cause', _STOP_CAUSES))
    op.drop_column('service_order_clock', 'recorded_reason')
    op.drop_column('service_order_clock', 'recorded_at')
    op.drop_column('service_order_clock', 'recorded_by_label')
    op.drop_column('service_order_clock', 'recorded_by')

    op.drop_constraint('ck_service_order_position_done_for', 'service_order_position', type_='check')
    op.drop_column('service_order_position', 'done_reason')
    op.drop_column('service_order_position', 'done_recorded_by_label')
    op.drop_column('service_order_position', 'done_recorded_by')
