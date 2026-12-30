"""kan1873 absences (KAN-1873; ADR-522)

A person's absence (`worktime_absence`), the change of it that waits for a
decision (`worktime_absence_change`) and its history, which the database lets
nobody change (`worktime_absence_history`, ADR-276).

Revision ID: e27b60c48d1f
Revises: a91c3e7d5b20
Create Date: 2026-12-29 17:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

import app.core.types
from app.core.append_only import allow_changes, refuse_changes

# revision identifiers, used by Alembic.
revision: str = 'e27b60c48d1f'
down_revision: Union[str, Sequence[str], None] = 'a91c3e7d5b20'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('worktime_absence',
    sa.Column('user_id', app.core.types.GUID(), nullable=False, comment='Owned by the platform context (User.id). No DB-level FK.'),
    sa.Column('user_label', sa.String(length=200), nullable=False),
    sa.Column('user_label_refreshed_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('category_id', app.core.types.GUID(), nullable=False),
    sa.Column('first_day', sa.Date(), nullable=False),
    sa.Column('last_day', sa.Date(), nullable=False),
    sa.Column('weekdays', sa.SmallInteger(), nullable=True),
    sa.Column('excluded_days', sa.JSON(), nullable=False),
    sa.Column('part', sa.String(length=16), nullable=False),
    sa.Column('starts_at', sa.Time(), nullable=True),
    sa.Column('ends_at', sa.Time(), nullable=True),
    sa.Column('state', sa.String(length=16), nullable=False),
    sa.Column('note', sa.String(length=500), nullable=True),
    sa.Column('entered_by', app.core.types.GUID(), nullable=False, comment='Owned by the platform context (User.id). No DB-level FK.'),
    sa.Column('entered_by_name', sa.String(length=200), nullable=False),
    sa.Column('entered_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('decided_by', app.core.types.GUID(), nullable=True, comment='Owned by the platform context (User.id). No DB-level FK.'),
    sa.Column('decided_by_name', sa.String(length=200), nullable=True),
    sa.Column('decided_at', app.core.types.UTCDateTime(timezone=True), nullable=True),
    sa.Column('refusal_reason', sa.String(length=500), nullable=True),
    sa.Column('id', app.core.types.GUID(), nullable=False),
    sa.Column('tenant_id', app.core.types.GUID(), nullable=False, comment='Owned by the platform context (Dealership.id). No DB-level FK.'),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('created_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('updated_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('created_by', app.core.types.GUID(), nullable=True),
    sa.Column('updated_by', app.core.types.GUID(), nullable=True),
    sa.CheckConstraint("\"part\" IN ('whole', 'morning', 'afternoon', 'hours')", name='ck_worktime_absence_part_enum'),
    sa.CheckConstraint("\"state\" IN ('requested', 'approved', 'refused', 'withdrawn')", name='ck_worktime_absence_state_enum'),
    sa.CheckConstraint("(part = 'hours' AND starts_at IS NOT NULL AND ends_at IS NOT NULL AND starts_at < ends_at) OR (part <> 'hours' AND starts_at IS NULL AND ends_at IS NULL)", name='ck_worktime_absence_hours'),
    sa.CheckConstraint("(state = 'refused') = (refusal_reason IS NOT NULL)", name='ck_worktime_absence_refusal_reason'),
    sa.CheckConstraint("part = 'whole' OR weekdays IS NOT NULL OR first_day = last_day", name='ck_worktime_absence_part_of_one_day'),
    sa.CheckConstraint('(decided_by IS NULL AND decided_by_name IS NULL AND decided_at IS NULL) OR (decided_by IS NOT NULL AND decided_by_name IS NOT NULL AND decided_at IS NOT NULL)', name='ck_worktime_absence_decided'),
    sa.CheckConstraint('first_day <= last_day AND last_day - first_day <= 731', name='ck_worktime_absence_days'),
    sa.CheckConstraint('weekdays BETWEEN 1 AND 127', name='ck_worktime_absence_weekdays'),
    sa.ForeignKeyConstraint(['category_id', 'tenant_id'], ['worktime_absence_category.id', 'worktime_absence_category.tenant_id'], name='fk_worktime_absence_category_tenant'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('id', 'tenant_id', name='uq_worktime_absence_id_tenant_id')
    )
    op.create_index('ix_worktime_absence_category_id', 'worktime_absence', ['category_id'], unique=False)
    op.create_index(op.f('ix_worktime_absence_tenant_id'), 'worktime_absence', ['tenant_id'], unique=False)
    op.create_index('ix_worktime_absence_tenant_state', 'worktime_absence', ['tenant_id', 'state'], unique=False)
    op.create_index('ix_worktime_absence_tenant_user_last_day', 'worktime_absence', ['tenant_id', 'user_id', 'last_day'], unique=False)
    op.create_table('worktime_absence_change',
    sa.Column('absence_id', app.core.types.GUID(), nullable=False),
    sa.Column('cancels', sa.Boolean(), nullable=False),
    sa.Column('first_day', sa.Date(), nullable=True),
    sa.Column('last_day', sa.Date(), nullable=True),
    sa.Column('weekdays', sa.SmallInteger(), nullable=True),
    sa.Column('excluded_days', sa.JSON(none_as_null=True), nullable=True),
    sa.Column('part', sa.String(length=16), nullable=True),
    sa.Column('starts_at', sa.Time(), nullable=True),
    sa.Column('ends_at', sa.Time(), nullable=True),
    sa.Column('state', sa.String(length=16), nullable=False),
    sa.Column('asked_by', app.core.types.GUID(), nullable=False, comment='Owned by the platform context (User.id). No DB-level FK.'),
    sa.Column('asked_by_name', sa.String(length=200), nullable=False),
    sa.Column('asked_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('decided_by', app.core.types.GUID(), nullable=True, comment='Owned by the platform context (User.id). No DB-level FK.'),
    sa.Column('decided_by_name', sa.String(length=200), nullable=True),
    sa.Column('decided_at', app.core.types.UTCDateTime(timezone=True), nullable=True),
    sa.Column('refusal_reason', sa.String(length=500), nullable=True),
    sa.Column('id', app.core.types.GUID(), nullable=False),
    sa.Column('tenant_id', app.core.types.GUID(), nullable=False, comment='Owned by the platform context (Dealership.id). No DB-level FK.'),
    sa.Column('created_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('updated_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('created_by', app.core.types.GUID(), nullable=True),
    sa.Column('updated_by', app.core.types.GUID(), nullable=True),
    sa.CheckConstraint("\"part\" IN ('whole', 'morning', 'afternoon', 'hours')", name='ck_worktime_absence_change_part_enum'),
    sa.CheckConstraint("\"state\" IN ('requested', 'approved', 'refused', 'withdrawn')", name='ck_worktime_absence_change_state_enum'),
    sa.CheckConstraint("(part = 'hours' AND starts_at IS NOT NULL AND ends_at IS NOT NULL AND starts_at < ends_at) OR (part <> 'hours' AND starts_at IS NULL AND ends_at IS NULL)", name='ck_worktime_absence_change_hours'),
    sa.CheckConstraint("(state = 'refused') = (refusal_reason IS NOT NULL)", name='ck_worktime_absence_change_refusal_reason'),
    sa.CheckConstraint("part = 'whole' OR weekdays IS NOT NULL OR first_day = last_day", name='ck_worktime_absence_change_part_of_one_day'),
    sa.CheckConstraint('(cancels = true AND first_day IS NULL AND last_day IS NULL AND weekdays IS NULL AND excluded_days IS NULL AND part IS NULL AND starts_at IS NULL AND ends_at IS NULL) OR (cancels = false AND first_day IS NOT NULL AND last_day IS NOT NULL AND excluded_days IS NOT NULL AND part IS NOT NULL)', name='ck_worktime_absence_change_period'),
    sa.CheckConstraint('(decided_by IS NULL AND decided_by_name IS NULL AND decided_at IS NULL) OR (decided_by IS NOT NULL AND decided_by_name IS NOT NULL AND decided_at IS NOT NULL)', name='ck_worktime_absence_change_decided'),
    sa.CheckConstraint('first_day <= last_day AND last_day - first_day <= 731', name='ck_worktime_absence_change_days'),
    sa.CheckConstraint('weekdays BETWEEN 1 AND 127', name='ck_worktime_absence_change_weekdays'),
    sa.ForeignKeyConstraint(['absence_id', 'tenant_id'], ['worktime_absence.id', 'worktime_absence.tenant_id'], name='fk_worktime_absence_change_absence_tenant'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_worktime_absence_change_absence_id', 'worktime_absence_change', ['absence_id'], unique=False)
    op.create_index(op.f('ix_worktime_absence_change_tenant_id'), 'worktime_absence_change', ['tenant_id'], unique=False)
    op.create_index('uq_worktime_absence_change_open', 'worktime_absence_change', ['absence_id'], unique=True, postgresql_where=sa.text("state = 'requested'"), sqlite_where=sa.text("state = 'requested'"))
    op.create_table('worktime_absence_history',
    sa.Column('absence_id', app.core.types.GUID(), nullable=False),
    sa.Column('occasion', sa.String(length=32), nullable=False),
    sa.Column('happened_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('actor_id', app.core.types.GUID(), nullable=False, comment='Owned by the platform context (User.id). No DB-level FK.'),
    sa.Column('actor_name', sa.String(length=200), nullable=False),
    sa.Column('details', sa.JSON(), nullable=False),
    sa.Column('id', app.core.types.GUID(), nullable=False),
    sa.Column('tenant_id', app.core.types.GUID(), nullable=False, comment='Owned by the platform context (Dealership.id). No DB-level FK.'),
    sa.CheckConstraint("\"occasion\" IN ('requested', 'reported', 'entered', 'approved', 'refused', 'changed', 'withdrawn', 'cancelled', 'change_requested', 'change_approved', 'change_refused', 'change_withdrawn')", name='ck_worktime_absence_history_occasion_enum'),
    sa.ForeignKeyConstraint(['absence_id', 'tenant_id'], ['worktime_absence.id', 'worktime_absence.tenant_id'], name='fk_worktime_absence_history_absence_tenant'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_worktime_absence_history_absence_id', 'worktime_absence_history', ['absence_id'], unique=False)
    op.create_index(op.f('ix_worktime_absence_history_tenant_id'), 'worktime_absence_history', ['tenant_id'], unique=False)
    refuse_changes(op.get_bind(), 'worktime_absence_history')


def downgrade() -> None:
    """Downgrade schema."""
    allow_changes(op.get_bind(), 'worktime_absence_history')
    op.drop_index(op.f('ix_worktime_absence_history_tenant_id'), table_name='worktime_absence_history')
    op.drop_index('ix_worktime_absence_history_absence_id', table_name='worktime_absence_history')
    op.drop_table('worktime_absence_history')
    op.drop_index('uq_worktime_absence_change_open', table_name='worktime_absence_change', postgresql_where=sa.text("state = 'requested'"), sqlite_where=sa.text("state = 'requested'"))
    op.drop_index(op.f('ix_worktime_absence_change_tenant_id'), table_name='worktime_absence_change')
    op.drop_index('ix_worktime_absence_change_absence_id', table_name='worktime_absence_change')
    op.drop_table('worktime_absence_change')
    op.drop_index('ix_worktime_absence_tenant_user_last_day', table_name='worktime_absence')
    op.drop_index('ix_worktime_absence_tenant_state', table_name='worktime_absence')
    op.drop_index(op.f('ix_worktime_absence_tenant_id'), table_name='worktime_absence')
    op.drop_index('ix_worktime_absence_category_id', table_name='worktime_absence')
    op.drop_table('worktime_absence')
