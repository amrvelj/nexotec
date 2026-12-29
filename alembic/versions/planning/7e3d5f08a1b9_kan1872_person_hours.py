"""kan1872 planning's copy of the people's working hours (KAN-1872; ADR-522 (3), (4))

The working hours are worktime's now; planning keeps a copy per user and
Betrieb (`planning_person_hours`), the state the fact `worktime.pattern.changed`
states. This revision creates it, fills it from planning's own
`planning_working_hours` with exactly what worktime's d4a6190be27c copied
(version 1, one pattern from the day the resource was created), and drops the
old table. So the planner knows every person's hours the moment the deploy is
done, without a delivery of events.

Plain INSERT … SELECT, so an offline script (`--sql`) fills before it drops.

Downgrade: the old table comes back with the hours of the pattern in force
today, week 1. A pattern still to come, a second week and the hours of a user
who is no planner person have no place there and are lost to planning; worktime
still has them. Upgrading again fills the copy at version 1 from the old table;
the nightly reconciliation names a person whose pattern changed in between, and
the person's next fact puts the copy right.

Revision ID: 7e3d5f08a1b9
Revises: c866f6b2d508
Create Date: 2026-12-28 23:15:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

import app.core.types


# revision identifiers, used by Alembic.
revision: str = '7e3d5f08a1b9'
down_revision: Union[str, Sequence[str], None] = 'c866f6b2d508'
branch_labels: Union[str, Sequence[str], None] = None
# worktime's copy reads the table this revision drops.
depends_on: Union[str, Sequence[str], None] = 'd4a6190be27c'


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('planning_person_hours',
    sa.Column('user_id', app.core.types.GUID(), nullable=False, comment='Owned by the platform context (User.id). No DB-level FK.'),
    sa.Column('source_version', sa.Integer(), nullable=False),
    sa.Column('patterns', sa.JSON(), nullable=False),
    sa.Column('applied_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('id', app.core.types.GUID(), nullable=False),
    sa.Column('tenant_id', app.core.types.GUID(), nullable=False, comment='Owned by the platform context (Dealership.id). No DB-level FK.'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('tenant_id', 'user_id', name='uq_planning_person_hours_tenant_user')
    )
    op.create_index(op.f('ix_planning_person_hours_tenant_id'), 'planning_person_hours', ['tenant_id'], unique=False)
    op.execute(
        """
        INSERT INTO planning_person_hours (id, tenant_id, user_id, source_version, patterns, applied_at)
        SELECT gen_random_uuid(), r.tenant_id, r.user_id, 1,
               json_build_array(json_build_object(
                   'validFrom', to_char(r.valid_from, 'YYYY-MM-DD'),
                   'weekOneStartsOn', to_char(date_trunc('week', r.valid_from::timestamp), 'YYYY-MM-DD'),
                   'twoWeeks', false,
                   'days', h.days
               )),
               now()
        FROM (
            SELECT id, tenant_id, user_id, (created_at AT TIME ZONE 'Europe/Zurich')::date AS valid_from
            FROM planning_resource WHERE kind = 'person'
        ) r
        JOIN (
            SELECT resource_id,
                   json_agg(json_build_object(
                       'week', 1,
                       'weekday', weekday,
                       'startsAt', to_char(starts_at, 'HH24:MI:SS'),
                       'endsAt', to_char(ends_at, 'HH24:MI:SS'),
                       'secondStartsAt', to_char(second_starts_at, 'HH24:MI:SS'),
                       'secondEndsAt', to_char(second_ends_at, 'HH24:MI:SS')
                   ) ORDER BY weekday) AS days
            FROM planning_working_hours GROUP BY resource_id
        ) h ON h.resource_id = r.id
        """
    )
    op.drop_index(op.f('ix_planning_working_hours_tenant_id'), table_name='planning_working_hours')
    op.drop_table('planning_working_hours')


def downgrade() -> None:
    """Downgrade schema."""
    op.create_table('planning_working_hours',
    sa.Column('resource_id', app.core.types.GUID(), nullable=False),
    sa.Column('weekday', sa.SmallInteger(), nullable=False),
    sa.Column('starts_at', sa.Time(), nullable=False),
    sa.Column('ends_at', sa.Time(), nullable=False),
    sa.Column('second_starts_at', sa.Time(), nullable=True),
    sa.Column('second_ends_at', sa.Time(), nullable=True),
    sa.Column('id', app.core.types.GUID(), nullable=False),
    sa.Column('tenant_id', app.core.types.GUID(), nullable=False, comment='Owned by the platform context (Dealership.id). No DB-level FK.'),
    sa.CheckConstraint('(second_starts_at IS NULL AND second_ends_at IS NULL) OR (second_starts_at IS NOT NULL AND second_ends_at IS NOT NULL AND ends_at < second_starts_at AND second_starts_at < second_ends_at)', name='ck_planning_working_hours_second_interval'),
    sa.CheckConstraint('starts_at < ends_at', name='ck_planning_working_hours_interval'),
    sa.CheckConstraint('weekday BETWEEN 1 AND 7', name='ck_planning_working_hours_weekday'),
    sa.ForeignKeyConstraint(['resource_id', 'tenant_id'], ['planning_resource.id', 'planning_resource.tenant_id'], name='fk_planning_working_hours_resource_tenant'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('resource_id', 'weekday', name='uq_planning_working_hours_resource_weekday')
    )
    op.create_index(op.f('ix_planning_working_hours_tenant_id'), 'planning_working_hours', ['tenant_id'], unique=False)
    op.execute(
        """
        INSERT INTO planning_working_hours
            (id, tenant_id, resource_id, weekday, starts_at, ends_at, second_starts_at, second_ends_at)
        SELECT gen_random_uuid(), r.tenant_id, r.id, (d.day ->> 'weekday')::smallint,
               (d.day ->> 'startsAt')::time, (d.day ->> 'endsAt')::time,
               (d.day ->> 'secondStartsAt')::time, (d.day ->> 'secondEndsAt')::time
        FROM planning_person_hours h
        JOIN planning_resource r ON r.tenant_id = h.tenant_id AND r.user_id = h.user_id
        CROSS JOIN LATERAL (
            SELECT p.pattern FROM json_array_elements(h.patterns) AS p(pattern)
            WHERE (p.pattern ->> 'validFrom')::date <= (now() AT TIME ZONE 'Europe/Zurich')::date
            ORDER BY (p.pattern ->> 'validFrom')::date DESC LIMIT 1
        ) f
        CROSS JOIN LATERAL json_array_elements(f.pattern -> 'days') AS d(day)
        WHERE (d.day ->> 'week')::int = 1
        """
    )
    op.drop_index(op.f('ix_planning_person_hours_tenant_id'), table_name='planning_person_hours')
    op.drop_table('planning_person_hours')
