"""kan1878 breaks that hold by date, and breaks not taken (KAN-1878; ADR-522)

Every change of a fixed break keeps the whole break and the day it holds from
(`worktime_break_state`), so a changed or removed break leaves past days as they
were. Breaks were undated until now: each holds since 1900, as it stands. A removed
break keeps its row (`worktime_break.removed_at`). «Pause nicht gemacht» and that
word taken back are `worktime_break_mark`. The database lets nobody change either
of the two tables (ADR-276).

Revision ID: 72e9c04fb1a6
Revises: 5e8b20d7c4f3
Create Date: 2027-01-02 13:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

import app.core.types
from app.core.append_only import allow_changes, refuse_changes

# revision identifiers, used by Alembic.
revision: str = '72e9c04fb1a6'
down_revision: Union[str, Sequence[str], None] = '5e8b20d7c4f3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_FIRST_STATES = (
    "INSERT INTO worktime_break_state (id, tenant_id, break_id, version, valid_from, removed, name, starts_at, "
    "ends_at, weekdays, location_id, counts_as_working_time) "
    "SELECT gen_random_uuid(), tenant_id, id, version, DATE '1900-01-01', false, name, starts_at, "
    "ends_at, weekdays, location_id, counts_as_working_time FROM worktime_break"
)


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('worktime_break', sa.Column('removed_at', app.core.types.UTCDateTime(timezone=True), nullable=True))
    op.create_unique_constraint('uq_worktime_break_id_tenant_id', 'worktime_break', ['id', 'tenant_id'])
    op.create_table('worktime_break_state',
    sa.Column('break_id', app.core.types.GUID(), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('valid_from', sa.Date(), nullable=False),
    sa.Column('removed', sa.Boolean(), nullable=False),
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.Column('starts_at', sa.Time(), nullable=False),
    sa.Column('ends_at', sa.Time(), nullable=False),
    sa.Column('weekdays', sa.SmallInteger(), nullable=False),
    sa.Column('location_id', app.core.types.GUID(), nullable=True, comment='Owned by the platform context (Location.id). No DB-level FK.'),
    sa.Column('counts_as_working_time', sa.Boolean(), nullable=False),
    sa.Column('id', app.core.types.GUID(), nullable=False),
    sa.Column('tenant_id', app.core.types.GUID(), nullable=False, comment='Owned by the platform context (Dealership.id). No DB-level FK.'),
    sa.CheckConstraint('starts_at < ends_at', name='ck_worktime_break_state_interval'),
    sa.CheckConstraint('weekdays BETWEEN 1 AND 127', name='ck_worktime_break_state_weekdays'),
    sa.ForeignKeyConstraint(['break_id', 'tenant_id'], ['worktime_break.id', 'worktime_break.tenant_id'], name='fk_worktime_break_state_break_tenant'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('break_id', 'version', name='uq_worktime_break_state_break_id_version')
    )
    op.create_index(op.f('ix_worktime_break_state_tenant_id'), 'worktime_break_state', ['tenant_id'], unique=False)
    op.create_table('worktime_break_mark',
    sa.Column('person_id', app.core.types.GUID(), nullable=False),
    sa.Column('day', sa.Date(), nullable=False),
    sa.Column('break_id', app.core.types.GUID(), nullable=False),
    sa.Column('break_name', sa.String(length=100), nullable=False),
    sa.Column('taken', sa.Boolean(), nullable=False),
    sa.Column('marked_by', app.core.types.GUID(), nullable=False, comment='Owned by the platform context (User.id). No DB-level FK.'),
    sa.Column('marked_by_name', sa.String(length=200), nullable=False),
    sa.Column('marked_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('id', app.core.types.GUID(), nullable=False),
    sa.Column('tenant_id', app.core.types.GUID(), nullable=False, comment='Owned by the platform context (Dealership.id). No DB-level FK.'),
    sa.ForeignKeyConstraint(['break_id', 'tenant_id'], ['worktime_break.id', 'worktime_break.tenant_id'], name='fk_worktime_break_mark_break_tenant'),
    sa.ForeignKeyConstraint(['person_id', 'tenant_id'], ['worktime_person.id', 'worktime_person.tenant_id'], name='fk_worktime_break_mark_person_tenant'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_worktime_break_mark_person_day', 'worktime_break_mark', ['person_id', 'day'], unique=False)
    op.create_index(op.f('ix_worktime_break_mark_tenant_id'), 'worktime_break_mark', ['tenant_id'], unique=False)
    op.execute(_FIRST_STATES)
    refuse_changes(op.get_bind(), 'worktime_break_state')
    refuse_changes(op.get_bind(), 'worktime_break_mark')


def downgrade() -> None:
    """Downgrade schema: what breaks were before and who did not take one is lost; a removed break goes, or it
    would hold again."""
    allow_changes(op.get_bind(), 'worktime_break_mark')
    allow_changes(op.get_bind(), 'worktime_break_state')
    op.drop_index(op.f('ix_worktime_break_mark_tenant_id'), table_name='worktime_break_mark')
    op.drop_index('ix_worktime_break_mark_person_day', table_name='worktime_break_mark')
    op.drop_table('worktime_break_mark')
    op.drop_index(op.f('ix_worktime_break_state_tenant_id'), table_name='worktime_break_state')
    op.drop_table('worktime_break_state')
    op.execute('DELETE FROM worktime_break WHERE removed_at IS NOT NULL')
    op.drop_constraint('uq_worktime_break_id_tenant_id', 'worktime_break', type_='unique')
    op.drop_column('worktime_break', 'removed_at')
