"""KAN-814 part 2b: the planner follows the workshop — three «neu einplanen»
causes and the basis of an overruled warning

Decision 43 (Anto's answer A of 2026-11-28; 2026-11-29: one warned entry past
working hours). A technician's start is never refused for planning reasons:
what `book`/`move` would refuse is written and marked with a cause naming the
booking in the way (`workplace_taken`, `car_at_another_workplace`,
`person_twice_on_job`), and a warning is kept as overruled by the clock start
(`planning_overruled_warning.basis`: `confirmed` | `clock_start`; every row
before this one was confirmed by a person). The enum CHECKs and the replan
CHECK are written by hand (autogenerate does not compare CHECKs). No row
changes.

Revision ID: c67a9b5d1f52
Revises: bfb2acffd59f
Create Date: 2026-11-29 16:07:54.628084

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

from app.core.enum_type import enum_check_condition, enum_check_name

# revision identifiers, used by Alembic.
revision: str = 'c67a9b5d1f52'
down_revision: Union[str, Sequence[str], None] = 'bfb2acffd59f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_CAUSES_BEFORE = ['blocked', 'outside_drop_off_pick_up', 'resource_deactivated', 'resource_moved']
_CAUSES = [*_CAUSES_BEFORE, 'workplace_taken', 'car_at_another_workplace', 'person_twice_on_job']
_CAUSE_CHECK = enum_check_name('planning_booking', 'replan_cause')
_BASIS_CHECK = enum_check_name('planning_overruled_warning', 'basis')
_REPLAN_CHECK = 'ck_planning_booking_replan'
_REPLAN_BEFORE = "(replan_cause IS NULL AND replan_since IS NULL AND replan_caused_by_booking_id IS NULL AND replan_caused_by_resource_id IS NULL) OR (kind <> 'block' AND status = 'booked' AND replan_since IS NOT NULL AND ((replan_cause IN ('blocked', 'outside_drop_off_pick_up') AND replan_caused_by_booking_id IS NOT NULL AND replan_caused_by_resource_id IS NULL) OR (replan_cause IN ('resource_deactivated', 'resource_moved') AND replan_caused_by_resource_id IS NOT NULL AND replan_caused_by_booking_id IS NULL)))"
_REPLAN = "(replan_cause IS NULL AND replan_since IS NULL AND replan_caused_by_booking_id IS NULL AND replan_caused_by_resource_id IS NULL) OR (kind <> 'block' AND status = 'booked' AND replan_since IS NOT NULL AND ((replan_cause IN ('blocked', 'outside_drop_off_pick_up', 'workplace_taken', 'car_at_another_workplace', 'person_twice_on_job') AND replan_caused_by_booking_id IS NOT NULL AND replan_caused_by_resource_id IS NULL) OR (replan_cause IN ('resource_deactivated', 'resource_moved') AND replan_caused_by_resource_id IS NOT NULL AND replan_caused_by_booking_id IS NULL)))"


def upgrade() -> None:
    """Upgrade schema."""
    op.drop_constraint(_CAUSE_CHECK, 'planning_booking', type_='check')
    op.create_check_constraint(_CAUSE_CHECK, 'planning_booking', enum_check_condition('replan_cause', _CAUSES))
    op.drop_constraint(_REPLAN_CHECK, 'planning_booking', type_='check')
    op.create_check_constraint(_REPLAN_CHECK, 'planning_booking', _REPLAN)
    op.add_column('planning_overruled_warning', sa.Column('basis', sa.String(length=16), server_default='confirmed', nullable=False))
    op.create_check_constraint(
        _BASIS_CHECK, 'planning_overruled_warning', enum_check_condition('basis', ['confirmed', 'clock_start'])
    )


def downgrade() -> None:
    """Downgrade schema."""
    # A mark with one of the new causes, or a clock-start overrule, has no place before this
    # revision: the marks are cleared (the booking keeps its time) and the rows keep their record
    # as confirmed.
    op.execute(
        "UPDATE planning_booking SET replan_cause = NULL, replan_since = NULL, replan_caused_by_booking_id = NULL "
        "WHERE replan_cause IN ('workplace_taken', 'car_at_another_workplace', 'person_twice_on_job')"
    )
    op.drop_constraint(_BASIS_CHECK, 'planning_overruled_warning', type_='check')
    op.drop_column('planning_overruled_warning', 'basis')
    op.drop_constraint(_REPLAN_CHECK, 'planning_booking', type_='check')
    op.create_check_constraint(_REPLAN_CHECK, 'planning_booking', _REPLAN_BEFORE)
    op.drop_constraint(_CAUSE_CHECK, 'planning_booking', type_='check')
    op.create_check_constraint(_CAUSE_CHECK, 'planning_booking', enum_check_condition('replan_cause', _CAUSES_BEFORE))
