"""KAN-814: the technician's clock — service_order_clock; «done» on a
position

Build slice 1, sections 3.3 and 3.5. One running clock per person and
Betrieb is a partial unique index (check 27). The person is the
three-column pattern (rule 2). A labour position gains «done» with who and
when: the state's enum CHECK is rewritten by hand (autogenerate does not
compare CHECKs) and a CHECK keeps «done» to labour, with its time and who
marked it.
No row changes: every existing position is open, and no clock has run.

Revision ID: 1e429d7e5796
Revises: 923feca0c9c7
Create Date: 2026-11-29 07:30:47.469626

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

import app.core.types
from app.core.enum_type import enum_check_condition, enum_check_name

# revision identifiers, used by Alembic.
revision: str = '1e429d7e5796'
down_revision: Union[str, Sequence[str], None] = '923feca0c9c7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_STATE_CHECK = enum_check_name('service_order_position', 'state')


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('service_order_clock',
    sa.Column('service_order_id', app.core.types.GUID(), nullable=False),
    sa.Column('job_id', app.core.types.GUID(), nullable=False),
    sa.Column('position_id', app.core.types.GUID(), nullable=False),
    sa.Column('user_id', app.core.types.GUID(), nullable=False, comment='Owned by the platform context (User.id). No DB-level FK.'),
    sa.Column('user_label', sa.String(length=200), nullable=False),
    sa.Column('user_label_refreshed_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('started_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('stopped_at', app.core.types.UTCDateTime(timezone=True), nullable=True),
    sa.Column('stopped_by', app.core.types.GUID(), nullable=True, comment='Owned by the platform context (User.id). No DB-level FK.'),
    sa.Column('stop_cause', sa.String(length=16), nullable=True),
    sa.Column('counted_time_factor', sa.Numeric(precision=4, scale=2), nullable=True),
    sa.Column('id', app.core.types.GUID(), nullable=False),
    sa.Column('tenant_id', app.core.types.GUID(), nullable=False),
    sa.Column('created_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('updated_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('created_by', app.core.types.GUID(), nullable=True),
    sa.Column('updated_by', app.core.types.GUID(), nullable=True),
    sa.CheckConstraint("stop_cause IN ('by_person', 'next_start', 'position_done', 'job_stopped')", name='ck_service_order_clock_stop_cause_enum'),
    sa.CheckConstraint('(stopped_at IS NULL AND stop_cause IS NULL) OR (stopped_at IS NOT NULL AND stop_cause IS NOT NULL)', name='ck_service_order_clock_stop'),
    sa.CheckConstraint('counted_time_factor IS NULL OR (counted_time_factor > 0 AND counted_time_factor <= 9.99)', name='ck_service_order_clock_counted_time_factor'),
    sa.CheckConstraint('stopped_at IS NULL OR stopped_at >= started_at', name='ck_service_order_clock_interval'),
    sa.ForeignKeyConstraint(['job_id'], ['service_order_job.id'], ),
    sa.ForeignKeyConstraint(['position_id'], ['service_order_position.id'], ),
    sa.ForeignKeyConstraint(['service_order_id'], ['service_order.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_service_order_clock_job_id'), 'service_order_clock', ['job_id'], unique=False)
    op.create_index(op.f('ix_service_order_clock_position_id'), 'service_order_clock', ['position_id'], unique=False)
    op.create_index(op.f('ix_service_order_clock_service_order_id'), 'service_order_clock', ['service_order_id'], unique=False)
    op.create_index(op.f('ix_service_order_clock_tenant_id'), 'service_order_clock', ['tenant_id'], unique=False)
    op.create_index('ix_service_order_clock_tenant_id_user_id_started_at', 'service_order_clock', ['tenant_id', 'user_id', 'started_at'], unique=False)
    op.create_index('uq_service_order_clock_running_person', 'service_order_clock', ['tenant_id', 'user_id'], unique=True, postgresql_where=sa.text('stopped_at IS NULL'), sqlite_where=sa.text('stopped_at IS NULL'))
    op.add_column('service_order_position', sa.Column('done_at', app.core.types.UTCDateTime(timezone=True), nullable=True))
    op.add_column('service_order_position', sa.Column('done_by', app.core.types.GUID(), nullable=True, comment='Owned by the platform context (User.id). No DB-level FK.'))
    op.drop_constraint(_STATE_CHECK, 'service_order_position', type_='check')
    op.create_check_constraint(_STATE_CHECK, 'service_order_position', enum_check_condition('state', ['open', 'done']))
    op.create_check_constraint(
        'ck_service_order_position_done', 'service_order_position',
        "(state = 'open' AND done_at IS NULL AND done_by IS NULL) "
        "OR (state = 'done' AND done_at IS NOT NULL AND done_by IS NOT NULL "
        "AND kind IN ('labour_fixed', 'labour_time'))",
    )


def downgrade() -> None:
    """Downgrade schema."""
    # A position done since the upgrade is open again before «done» goes (its history keeps it).
    op.drop_constraint('ck_service_order_position_done', 'service_order_position', type_='check')
    op.execute("UPDATE service_order_position SET state = 'open' WHERE state = 'done'")
    op.drop_constraint(_STATE_CHECK, 'service_order_position', type_='check')
    op.create_check_constraint(_STATE_CHECK, 'service_order_position', enum_check_condition('state', ['open']))
    op.drop_column('service_order_position', 'done_by')
    op.drop_column('service_order_position', 'done_at')
    op.drop_index('uq_service_order_clock_running_person', table_name='service_order_clock', postgresql_where=sa.text('stopped_at IS NULL'), sqlite_where=sa.text('stopped_at IS NULL'))
    op.drop_index('ix_service_order_clock_tenant_id_user_id_started_at', table_name='service_order_clock')
    op.drop_index(op.f('ix_service_order_clock_tenant_id'), table_name='service_order_clock')
    op.drop_index(op.f('ix_service_order_clock_service_order_id'), table_name='service_order_clock')
    op.drop_index(op.f('ix_service_order_clock_position_id'), table_name='service_order_clock')
    op.drop_index(op.f('ix_service_order_clock_job_id'), table_name='service_order_clock')
    op.drop_table('service_order_clock')
