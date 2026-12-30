"""kan1874 planning's copies of the fixed breaks and the absences (KAN-1874; ADR-522 (4), (5))

Two tables, kept by consumers of worktime's facts: `planning_break` and
`planning_absence`. Both start empty; `scripts/restate_worktime_facts.py`, run
once after the deploy, has worktime state what it held before (no migration of
planning reads worktime's tables for it).

A booking may now be marked for an absence and a warning overruled about one:
`person_absent` joins the causes of «Neu einplanen», naming the person's
resource, and the warnings. The CHECKs are written by hand (autogenerate does
not compare them). No row changes.

Downgrade: both copies go (worktime has the originals), a mark with that cause
is cleared and the booking keeps its time, and an overruled warning of that kind
is deleted; the audit log still has it.

Revision ID: 91d4e6b2c7f0
Revises: 7e3d5f08a1b9
Create Date: 2026-12-30 09:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

import app.core.types
from app.core.enum_type import enum_check_condition, enum_check_name


# revision identifiers, used by Alembic.
revision: str = '91d4e6b2c7f0'
down_revision: Union[str, Sequence[str], None] = '7e3d5f08a1b9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_CAUSES_BEFORE = [
    'blocked', 'outside_drop_off_pick_up', 'resource_deactivated', 'resource_moved', 'workplace_taken',
    'car_at_another_workplace', 'person_twice_on_job',
]
_CAUSES = [*_CAUSES_BEFORE[:4], 'person_absent', *_CAUSES_BEFORE[4:]]
_CODES_BEFORE = ['outside_working_hours', 'before_drop_off', 'after_pick_up', 'resource_blocked']
_CAUSE_CHECK = enum_check_name('planning_booking', 'replan_cause')
_CODE_CHECK = enum_check_name('planning_overruled_warning', 'code')
_REPLAN_CHECK = 'ck_planning_booking_replan'
_REPLAN_BEFORE = "(replan_cause IS NULL AND replan_since IS NULL AND replan_caused_by_booking_id IS NULL AND replan_caused_by_resource_id IS NULL) OR (kind <> 'block' AND status = 'booked' AND replan_since IS NOT NULL AND ((replan_cause IN ('blocked', 'outside_drop_off_pick_up', 'workplace_taken', 'car_at_another_workplace', 'person_twice_on_job') AND replan_caused_by_booking_id IS NOT NULL AND replan_caused_by_resource_id IS NULL) OR (replan_cause IN ('resource_deactivated', 'resource_moved') AND replan_caused_by_resource_id IS NOT NULL AND replan_caused_by_booking_id IS NULL)))"
_REPLAN = "(replan_cause IS NULL AND replan_since IS NULL AND replan_caused_by_booking_id IS NULL AND replan_caused_by_resource_id IS NULL) OR (kind <> 'block' AND status = 'booked' AND replan_since IS NOT NULL AND ((replan_cause IN ('blocked', 'outside_drop_off_pick_up', 'workplace_taken', 'car_at_another_workplace', 'person_twice_on_job') AND replan_caused_by_booking_id IS NOT NULL AND replan_caused_by_resource_id IS NULL) OR (replan_cause IN ('resource_deactivated', 'resource_moved', 'person_absent') AND replan_caused_by_resource_id IS NOT NULL AND replan_caused_by_booking_id IS NULL)))"


def _replace_checks(replan: str, causes: list[str], codes: list[str]) -> None:
    op.drop_constraint(_REPLAN_CHECK, 'planning_booking', type_='check')
    op.create_check_constraint(_REPLAN_CHECK, 'planning_booking', replan)
    op.drop_constraint(_CAUSE_CHECK, 'planning_booking', type_='check')
    op.create_check_constraint(_CAUSE_CHECK, 'planning_booking', enum_check_condition('replan_cause', causes))
    op.drop_constraint(_CODE_CHECK, 'planning_overruled_warning', type_='check')
    op.create_check_constraint(_CODE_CHECK, 'planning_overruled_warning', enum_check_condition('code', codes))


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('planning_break',
    sa.Column('break_id', app.core.types.GUID(), nullable=False, comment='Owned by the worktime context (WorktimeBreak.id). No DB-level FK.'),
    sa.Column('source_version', sa.Integer(), nullable=False),
    sa.Column('removed', sa.Boolean(), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('starts_at', sa.Time(), nullable=False),
    sa.Column('ends_at', sa.Time(), nullable=False),
    sa.Column('weekdays', sa.SmallInteger(), nullable=False),
    sa.Column('location_id', app.core.types.GUID(), nullable=True, comment='Owned by the platform context (Location.id). No DB-level FK.'),
    sa.Column('counts_as_working_time', sa.Boolean(), nullable=False),
    sa.Column('applied_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('id', app.core.types.GUID(), nullable=False),
    sa.Column('tenant_id', app.core.types.GUID(), nullable=False, comment='Owned by the platform context (Dealership.id). No DB-level FK.'),
    sa.CheckConstraint('starts_at < ends_at', name='ck_planning_break_interval'),
    sa.CheckConstraint('weekdays BETWEEN 1 AND 127', name='ck_planning_break_weekdays'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('tenant_id', 'break_id', name='uq_planning_break_tenant_break')
    )
    op.create_index(op.f('ix_planning_break_tenant_id'), 'planning_break', ['tenant_id'], unique=False)
    op.create_table('planning_absence',
    sa.Column('absence_id', app.core.types.GUID(), nullable=False, comment='Owned by the worktime context (WorktimeAbsence.id). No DB-level FK.'),
    sa.Column('source_version', sa.Integer(), nullable=False),
    sa.Column('user_id', app.core.types.GUID(), nullable=False, comment='Owned by the platform context (User.id). No DB-level FK.'),
    sa.Column('state', sa.String(length=16), nullable=False),
    sa.Column('category_label', sa.JSON(), nullable=False),
    sa.Column('everyone_label', sa.JSON(none_as_null=True), nullable=True),
    sa.Column('first_day', sa.Date(), nullable=False),
    sa.Column('last_day', sa.Date(), nullable=False),
    sa.Column('weekdays', sa.SmallInteger(), nullable=True),
    sa.Column('excluded_days', sa.JSON(), nullable=False),
    sa.Column('part', sa.String(length=16), nullable=False),
    sa.Column('starts_at', sa.Time(), nullable=True),
    sa.Column('ends_at', sa.Time(), nullable=True),
    sa.Column('applied_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('id', app.core.types.GUID(), nullable=False),
    sa.Column('tenant_id', app.core.types.GUID(), nullable=False, comment='Owned by the platform context (Dealership.id). No DB-level FK.'),
    sa.CheckConstraint("\"part\" IN ('whole', 'morning', 'afternoon', 'hours')", name='ck_planning_absence_part_enum'),
    sa.CheckConstraint("\"state\" IN ('requested', 'approved', 'refused', 'withdrawn')", name='ck_planning_absence_state_enum'),
    sa.CheckConstraint("(part = 'hours' AND starts_at IS NOT NULL AND ends_at IS NOT NULL AND starts_at < ends_at) OR (part <> 'hours' AND starts_at IS NULL AND ends_at IS NULL)", name='ck_planning_absence_hours'),
    sa.CheckConstraint('first_day <= last_day', name='ck_planning_absence_days'),
    sa.CheckConstraint('weekdays BETWEEN 1 AND 127', name='ck_planning_absence_weekdays'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('tenant_id', 'absence_id', name='uq_planning_absence_tenant_absence')
    )
    op.create_index(op.f('ix_planning_absence_tenant_id'), 'planning_absence', ['tenant_id'], unique=False)
    op.create_index('ix_planning_absence_tenant_user_last_day', 'planning_absence', ['tenant_id', 'user_id', 'last_day'], unique=False)
    _replace_checks(_REPLAN, _CAUSES, [*_CODES_BEFORE, 'person_absent'])


def downgrade() -> None:
    """Downgrade schema."""
    op.execute(
        "UPDATE planning_booking SET replan_cause = NULL, replan_since = NULL, replan_caused_by_resource_id = NULL "
        "WHERE replan_cause = 'person_absent'"
    )
    op.execute("DELETE FROM planning_overruled_warning WHERE code = 'person_absent'")
    _replace_checks(_REPLAN_BEFORE, _CAUSES_BEFORE, _CODES_BEFORE)
    op.drop_index('ix_planning_absence_tenant_user_last_day', table_name='planning_absence')
    op.drop_index(op.f('ix_planning_absence_tenant_id'), table_name='planning_absence')
    op.drop_table('planning_absence')
    op.drop_index(op.f('ix_planning_break_tenant_id'), table_name='planning_break')
    op.drop_table('planning_break')
