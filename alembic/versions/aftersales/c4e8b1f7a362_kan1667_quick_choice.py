"""KAN-1667: the «Schnellwahl» of the service catalogue

An aggregate of its own beside `service_package`: one row per Betrieb with the list's version, and
its entries (package, place). Ordering the list moves no package's version.

No backfill: nothing is marked, and the row of a Betrieb comes with its first write (ruling 174). A
new pair of tables; the previous version of the application, still running during a deploy, never
reads them — a package it set inactive in that moment would stay on a list nobody can have written
yet.

Downgrade: both tables go, and with them the Betriebe's lists.

Revision ID: c4e8b1f7a362
Revises: a6d2f9c4b815
Create Date: 2026-12-27 09:30:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

import app.core.types
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c4e8b1f7a362'
down_revision: str | Sequence[str] | None = 'a6d2f9c4b815'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'service_quick_choice',
        sa.Column('id', app.core.types.GUID(), nullable=False),
        sa.Column('tenant_id', app.core.types.GUID(), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('created_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
        sa.Column('updated_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
        sa.Column('created_by', app.core.types.GUID(), nullable=True),
        sa.Column('updated_by', app.core.types.GUID(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('tenant_id', name='uq_service_quick_choice_tenant'),
    )
    op.create_index(op.f('ix_service_quick_choice_tenant_id'), 'service_quick_choice', ['tenant_id'], unique=False)
    op.create_table(
        'service_quick_choice_entry',
        sa.Column('quick_choice_id', app.core.types.GUID(), nullable=False),
        sa.Column('package_id', app.core.types.GUID(), nullable=False),
        sa.Column('place', sa.Integer(), nullable=False),
        sa.Column('id', app.core.types.GUID(), nullable=False),
        sa.Column('tenant_id', app.core.types.GUID(), nullable=False),
        sa.Column('created_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
        sa.Column('updated_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
        sa.Column('created_by', app.core.types.GUID(), nullable=True),
        sa.Column('updated_by', app.core.types.GUID(), nullable=True),
        sa.CheckConstraint('place >= 1', name='ck_service_quick_choice_entry_place'),
        sa.ForeignKeyConstraint(['package_id'], ['service_package.id']),
        sa.ForeignKeyConstraint(['quick_choice_id'], ['service_quick_choice.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('quick_choice_id', 'package_id', name='uq_service_quick_choice_entry_package'),
        sa.UniqueConstraint('quick_choice_id', 'place', name='uq_service_quick_choice_entry_place'),
    )
    op.create_index(
        op.f('ix_service_quick_choice_entry_package_id'), 'service_quick_choice_entry', ['package_id'], unique=False
    )
    op.create_index(
        op.f('ix_service_quick_choice_entry_tenant_id'), 'service_quick_choice_entry', ['tenant_id'], unique=False
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_service_quick_choice_entry_tenant_id'), table_name='service_quick_choice_entry')
    op.drop_index(op.f('ix_service_quick_choice_entry_package_id'), table_name='service_quick_choice_entry')
    op.drop_table('service_quick_choice_entry')
    op.drop_index(op.f('ix_service_quick_choice_tenant_id'), table_name='service_quick_choice')
    op.drop_table('service_quick_choice')
