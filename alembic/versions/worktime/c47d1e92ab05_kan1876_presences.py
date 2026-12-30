"""kan1876 presences (KAN-1876; ADR-522)

When a person was at work (`worktime_presence`), of which the database lets nobody
change more than the times and lets nobody remove a row, and every change of the
times (`worktime_presence_correction`), which it lets nobody change (ADR-276).
`worktime_person.stamp_notice_seen_at`: when the person closed the notice on what a
stamp records; empty for everybody.

Revision ID: c47d1e92ab05
Revises: 3c85f1a9d6e4
Create Date: 2026-12-30 14:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

import app.core.types
from app.core.append_only import allow_changes, refuse_changes

# revision identifiers, used by Alembic.
revision: str = 'c47d1e92ab05'
down_revision: Union[str, Sequence[str], None] = '3c85f1a9d6e4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_OPEN = 'ended_at IS NULL'
_UPDATABLE = ('started_at', 'ended_at', 'end_source', 'end_recorded_at', 'version', 'updated_at', 'updated_by')


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('worktime_person', sa.Column('stamp_notice_seen_at', app.core.types.UTCDateTime(timezone=True), nullable=True))
    op.create_table('worktime_presence',
    sa.Column('person_id', app.core.types.GUID(), nullable=False),
    sa.Column('day', sa.Date(), nullable=False),
    sa.Column('started_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('ended_at', app.core.types.UTCDateTime(timezone=True), nullable=True),
    sa.Column('start_source', sa.String(length=16), nullable=False),
    sa.Column('end_source', sa.String(length=16), nullable=True),
    sa.Column('start_recorded_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('end_recorded_at', app.core.types.UTCDateTime(timezone=True), nullable=True),
    sa.Column('id', app.core.types.GUID(), nullable=False),
    sa.Column('tenant_id', app.core.types.GUID(), nullable=False, comment='Owned by the platform context (Dealership.id). No DB-level FK.'),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('created_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('updated_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('created_by', app.core.types.GUID(), nullable=True),
    sa.Column('updated_by', app.core.types.GUID(), nullable=True),
    sa.CheckConstraint("\"start_source\" IN ('desktop', 'phone', 'entered')", name='ck_worktime_presence_start_source_enum'),
    sa.CheckConstraint("\"end_source\" IN ('desktop', 'phone', 'entered')", name='ck_worktime_presence_end_source_enum'),
    sa.CheckConstraint('ended_at >= started_at', name='ck_worktime_presence_interval'),
    sa.CheckConstraint('(ended_at IS NULL AND end_source IS NULL AND end_recorded_at IS NULL) OR (ended_at IS NOT NULL AND end_source IS NOT NULL AND end_recorded_at IS NOT NULL)', name='ck_worktime_presence_end'),
    sa.ForeignKeyConstraint(['person_id', 'tenant_id'], ['worktime_person.id', 'worktime_person.tenant_id'], name='fk_worktime_presence_person_tenant'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('id', 'tenant_id', name='uq_worktime_presence_id_tenant_id')
    )
    op.create_index('ix_worktime_presence_person_day', 'worktime_presence', ['person_id', 'day'], unique=False)
    op.create_index(op.f('ix_worktime_presence_tenant_id'), 'worktime_presence', ['tenant_id'], unique=False)
    op.create_index('uq_worktime_presence_open', 'worktime_presence', ['person_id', 'day'], unique=True, postgresql_where=sa.text(_OPEN), sqlite_where=sa.text(_OPEN))
    op.create_table('worktime_presence_correction',
    sa.Column('presence_id', app.core.types.GUID(), nullable=False),
    sa.Column('old_started_at', app.core.types.UTCDateTime(timezone=True), nullable=True),
    sa.Column('old_ended_at', app.core.types.UTCDateTime(timezone=True), nullable=True),
    sa.Column('new_started_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('new_ended_at', app.core.types.UTCDateTime(timezone=True), nullable=True),
    sa.Column('reason', sa.String(length=500), nullable=True),
    sa.Column('by_the_person', sa.Boolean(), nullable=False),
    sa.Column('corrected_by', app.core.types.GUID(), nullable=False, comment='Owned by the platform context (User.id). No DB-level FK.'),
    sa.Column('corrected_by_name', sa.String(length=200), nullable=False),
    sa.Column('corrected_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('id', app.core.types.GUID(), nullable=False),
    sa.Column('tenant_id', app.core.types.GUID(), nullable=False, comment='Owned by the platform context (Dealership.id). No DB-level FK.'),
    sa.CheckConstraint('old_started_at IS NOT NULL OR old_ended_at IS NULL', name='ck_worktime_presence_correction_old'),
    sa.CheckConstraint('new_ended_at >= new_started_at', name='ck_worktime_presence_correction_new'),
    sa.CheckConstraint('by_the_person = true OR reason IS NOT NULL', name='ck_worktime_presence_correction_reason'),
    sa.ForeignKeyConstraint(['presence_id', 'tenant_id'], ['worktime_presence.id', 'worktime_presence.tenant_id'], name='fk_worktime_presence_correction_presence_tenant'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_worktime_presence_correction_presence_id', 'worktime_presence_correction', ['presence_id'], unique=False)
    op.create_index(op.f('ix_worktime_presence_correction_tenant_id'), 'worktime_presence_correction', ['tenant_id'], unique=False)
    refuse_changes(op.get_bind(), 'worktime_presence', updatable_columns=_UPDATABLE)
    refuse_changes(op.get_bind(), 'worktime_presence_correction')


def downgrade() -> None:
    """Downgrade schema: every presence stamped is lost."""
    allow_changes(op.get_bind(), 'worktime_presence_correction')
    allow_changes(op.get_bind(), 'worktime_presence')
    op.drop_index(op.f('ix_worktime_presence_correction_tenant_id'), table_name='worktime_presence_correction')
    op.drop_index('ix_worktime_presence_correction_presence_id', table_name='worktime_presence_correction')
    op.drop_table('worktime_presence_correction')
    op.drop_index('uq_worktime_presence_open', table_name='worktime_presence', postgresql_where=sa.text(_OPEN), sqlite_where=sa.text(_OPEN))
    op.drop_index(op.f('ix_worktime_presence_tenant_id'), table_name='worktime_presence')
    op.drop_index('ix_worktime_presence_person_day', table_name='worktime_presence')
    op.drop_table('worktime_presence')
    op.drop_column('worktime_person', 'stamp_notice_seen_at')
