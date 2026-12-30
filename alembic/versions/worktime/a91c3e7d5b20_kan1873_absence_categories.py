"""kan1873 absence categories (KAN-1873; ADR-522)

The Betrieb's absence categories (`worktime_absence_category`) and the marker
of the starting set they begin with (`worktime_starting_set`). Seeds nothing:
the set is copied at a Betrieb's first use of the categories.

Revision ID: a91c3e7d5b20
Revises: a93c1f6e52d8
Create Date: 2026-12-29 15:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

import app.core.types

# revision identifiers, used by Alembic.
revision: str = 'a91c3e7d5b20'
down_revision: Union[str, Sequence[str], None] = 'a93c1f6e52d8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('worktime_absence_category',
    sa.Column('name', sa.String(length=80), nullable=False),
    sa.Column('name_key', sa.String(length=240), nullable=False),
    sa.Column('name_translations', sa.JSON(none_as_null=True), nullable=True),
    sa.Column('colour', sa.String(length=16), nullable=False),
    sa.Column('counts_as_working_time', sa.Boolean(), nullable=False),
    sa.Column('takes_holiday_days', sa.Boolean(), nullable=False),
    sa.Column('needs_approval', sa.Boolean(), nullable=False),
    sa.Column('visible_to_all', sa.Boolean(), nullable=False),
    sa.Column('is_active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.Column('is_sample', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('seed_code', sa.String(length=40), nullable=True),
    sa.Column('sort_order', sa.SmallInteger(), server_default=sa.text('0'), nullable=False),
    sa.Column('id', app.core.types.GUID(), nullable=False),
    sa.Column('tenant_id', app.core.types.GUID(), nullable=False, comment='Owned by the platform context (Dealership.id). No DB-level FK.'),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('created_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('updated_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('created_by', app.core.types.GUID(), nullable=True),
    sa.Column('updated_by', app.core.types.GUID(), nullable=True),
    sa.CheckConstraint("\"colour\" IN ('green', 'red', 'blue', 'cyan', 'grey', 'yellow', 'violet')", name='ck_worktime_absence_category_colour_enum'),
    sa.CheckConstraint('is_sample = false OR seed_code IS NOT NULL', name='ck_worktime_absence_category_sample_has_seed'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('id', 'tenant_id', name='uq_worktime_absence_category_id_tenant_id')
    )
    op.create_index(op.f('ix_worktime_absence_category_tenant_id'), 'worktime_absence_category', ['tenant_id'], unique=False)
    op.create_index('uq_worktime_absence_category_tenant_name', 'worktime_absence_category', ['tenant_id', 'name_key'], unique=True)
    op.create_index('uq_worktime_absence_category_tenant_seed_code', 'worktime_absence_category', ['tenant_id', 'seed_code'], unique=True, postgresql_where=sa.text('seed_code IS NOT NULL'), sqlite_where=sa.text('seed_code IS NOT NULL'))
    op.create_table('worktime_starting_set',
    sa.Column('tenant_id', app.core.types.GUID(), nullable=False, comment='Owned by the platform context (Dealership.id). No DB-level FK.'),
    sa.Column('edition', sa.String(length=16), nullable=False),
    sa.Column('copied_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('id', app.core.types.GUID(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('tenant_id', name='uq_worktime_starting_set_tenant_id')
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('worktime_starting_set')
    op.drop_index('uq_worktime_absence_category_tenant_seed_code', table_name='worktime_absence_category', postgresql_where=sa.text('seed_code IS NOT NULL'), sqlite_where=sa.text('seed_code IS NOT NULL'))
    op.drop_index('uq_worktime_absence_category_tenant_name', table_name='worktime_absence_category')
    op.drop_index(op.f('ix_worktime_absence_category_tenant_id'), table_name='worktime_absence_category')
    op.drop_table('worktime_absence_category')
