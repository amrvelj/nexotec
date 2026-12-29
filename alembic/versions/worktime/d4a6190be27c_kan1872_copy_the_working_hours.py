"""kan1872 copy the working hours out of planning (KAN-1872; ADR-522 (3))

Each planner person with working hours becomes a `worktime_person` with one
pattern, valid from the day their planner resource was created (Europe/Zurich):
one week, the same days and times. A deactivated resource is copied too. A
person without hours gets nothing, so «not known» stays that.

It reads planning's tables, once: the move of a fact to its new owner, the one
exception `.claude/rules/migrations.md` names beside a label's backfill. It
writes only worktime's. `depends_on` holds planning at the revision that still
has the table; planning's 7e3d5f08a1b9 drops it after this copy.

Plain INSERT … SELECT, so an offline script (`--sql`) holds the copy too and
never only the drop. No fact is published: planning fills its own copy. No
audit row: nobody changed the hours.

Downgrade: empties the three tables, the patterns entered since included.
Alembic takes planning's 7e3d5f08a1b9 back first, which puts the hours in force
back where they were.

Revision ID: d4a6190be27c
Revises: 5b8e2c91d7f3
Create Date: 2026-12-28 23:10:00.000000

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'd4a6190be27c'
down_revision: Union[str, Sequence[str], None] = '5b8e2c91d7f3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = '8fb1233779c7'


def upgrade() -> None:
    """Upgrade schema."""
    op.execute(
        """
        INSERT INTO worktime_person
            (id, tenant_id, user_id, user_label, user_label_refreshed_at, version, created_at, updated_at)
        SELECT gen_random_uuid(), r.tenant_id, r.user_id, r.user_label, r.user_label_refreshed_at, 1, now(), now()
        FROM planning_resource r
        WHERE r.kind = 'person'
          AND EXISTS (SELECT 1 FROM planning_working_hours h WHERE h.resource_id = r.id)
        """
    )
    # One pattern each: a user is one resource per Betrieb (uq_planning_resource_tenant_user).
    op.execute(
        """
        INSERT INTO worktime_pattern
            (id, tenant_id, person_id, valid_from, stamps, two_weeks, template_adapted, created_at, updated_at)
        SELECT gen_random_uuid(), p.tenant_id, p.id, (r.created_at AT TIME ZONE 'Europe/Zurich')::date,
               true, false, false, now(), now()
        FROM worktime_person p
        JOIN planning_resource r ON r.tenant_id = p.tenant_id AND r.user_id = p.user_id
        """
    )
    op.execute(
        """
        INSERT INTO worktime_pattern_day
            (id, tenant_id, pattern_id, week, weekday, starts_at, ends_at, second_starts_at, second_ends_at)
        SELECT gen_random_uuid(), w.tenant_id, w.id, 1, h.weekday, h.starts_at, h.ends_at,
               h.second_starts_at, h.second_ends_at
        FROM worktime_pattern w
        JOIN worktime_person p ON p.id = w.person_id
        JOIN planning_resource r ON r.tenant_id = p.tenant_id AND r.user_id = p.user_id
        JOIN planning_working_hours h ON h.resource_id = r.id
        """
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DELETE FROM worktime_pattern_day")
    op.execute("DELETE FROM worktime_pattern")
    op.execute("DELETE FROM worktime_person")
