"""KAN-1529: the due date and its kinds (build slice 11, AS11-01; ADR-516)

Two new tables of Aftersales: `service_due_kind`, the kinds a garage adds itself (switched off,
never deleted), and `service_due_date`, what is due on one car at one Betrieb (decision F-1). The
fixed kinds are no rows (`DueKind`). One open due date per car, Betrieb and kind is held by three
partial unique indexes over the open rows; declined work has one per declined job.

No backfill: nothing is due before a garage records it. The previous version of the application,
still running during a deploy, never reads these tables.

Downgrade: both tables go, and with them every due date and kind recorded.

Revision ID: bb059baef082
Revises: c4e8b1f7a362
Create Date: 2026-12-28 14:29:37.140402

"""
from collections.abc import Sequence

import sqlalchemy as sa

import app.core.types
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'bb059baef082'
down_revision: str | Sequence[str] | None = 'c4e8b1f7a362'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('service_due_kind',
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.Column('name_translations', sa.JSON(none_as_null=True), nullable=True),
    sa.Column('months', sa.Integer(), nullable=True),
    sa.Column('kilometres', sa.Integer(), nullable=True),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('id', app.core.types.GUID(), nullable=False),
    sa.Column('tenant_id', app.core.types.GUID(), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('created_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('updated_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('created_by', app.core.types.GUID(), nullable=True),
    sa.Column('updated_by', app.core.types.GUID(), nullable=True),
    sa.CheckConstraint('kilometres IS NULL OR (kilometres > 0 AND kilometres <= 2000000)', name='ck_service_due_kind_kilometres'),
    sa.CheckConstraint('months IS NULL OR (months > 0 AND months <= 600)', name='ck_service_due_kind_months'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_service_due_kind_tenant_id'), 'service_due_kind', ['tenant_id'], unique=False)
    op.create_table('service_due_date',
    sa.Column('vehicle_id', app.core.types.GUID(), nullable=False, comment='Owned by the vehicle context (VehicleMdm.id). No DB-level FK.'),
    sa.Column('vehicle_label', sa.String(length=200), nullable=False),
    sa.Column('vehicle_label_refreshed_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('kind', sa.String(length=16), nullable=False),
    sa.Column('own_kind_id', app.core.types.GUID(), nullable=True),
    sa.Column('declined_job_id', app.core.types.GUID(), nullable=True, comment="Aftersales' own ServiceOrderJob.id; no FK, the due date outlives the order."),
    sa.Column('due_on', sa.Date(), nullable=True),
    sa.Column('due_mileage', sa.Integer(), nullable=True),
    sa.Column('note', sa.String(length=200), nullable=True),
    sa.Column('state', sa.String(length=16), nullable=False),
    sa.Column('dismissal_reason', sa.String(length=32), nullable=True),
    sa.Column('closed_at', app.core.types.UTCDateTime(timezone=True), nullable=True),
    sa.Column('closed_by', app.core.types.GUID(), nullable=True),
    sa.Column('id', app.core.types.GUID(), nullable=False),
    sa.Column('tenant_id', app.core.types.GUID(), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('created_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('updated_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('created_by', app.core.types.GUID(), nullable=True),
    sa.Column('updated_by', app.core.types.GUID(), nullable=True),
    sa.CheckConstraint("(kind = 'declined_work') = (declined_job_id IS NOT NULL)", name='ck_service_due_date_declined_job'),
    sa.CheckConstraint("(kind = 'own') = (own_kind_id IS NOT NULL)", name='ck_service_due_date_own_kind'),
    sa.CheckConstraint("(state = 'dismissed') = (dismissal_reason IS NOT NULL)", name='ck_service_due_date_dismissal'),
    sa.CheckConstraint("(state IN ('done', 'dismissed')) = (closed_at IS NOT NULL)", name='ck_service_due_date_closed'),
    sa.CheckConstraint("dismissal_reason IN ('done_elsewhere', 'vehicle_gone', 'by_mistake', 'rested_out', 'keeper_changed', 'order_cancelled', 'record_merged')", name='ck_service_due_date_dismissal_reason_enum'),
    sa.CheckConstraint("kind IN ('service', 'mfk', 'declined_work', 'warranty_end', 'own')", name='ck_service_due_date_kind_enum'),
    sa.CheckConstraint("state IN ('proposed', 'open', 'done', 'dismissed')", name='ck_service_due_date_state_enum'),
    sa.CheckConstraint('due_mileage IS NULL OR due_mileage > 0', name='ck_service_due_date_mileage'),
    sa.CheckConstraint('due_on IS NOT NULL OR due_mileage IS NOT NULL', name='ck_service_due_date_when'),
    sa.ForeignKeyConstraint(['own_kind_id'], ['service_due_kind.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_service_due_date_own_kind_id'), 'service_due_date', ['own_kind_id'], unique=False)
    op.create_index(op.f('ix_service_due_date_tenant_id'), 'service_due_date', ['tenant_id'], unique=False)
    op.create_index(op.f('ix_service_due_date_vehicle_id'), 'service_due_date', ['vehicle_id'], unique=False)
    op.create_index('uq_service_due_date_open_declined_job', 'service_due_date', ['tenant_id', 'declined_job_id'], unique=True, postgresql_where=sa.text("state = 'open' AND kind = 'declined_work'"), sqlite_where=sa.text("state = 'open' AND kind = 'declined_work'"))
    op.create_index('uq_service_due_date_open_fixed_kind', 'service_due_date', ['tenant_id', 'vehicle_id', 'kind'], unique=True, postgresql_where=sa.text("state = 'open' AND kind IN ('service', 'mfk', 'warranty_end')"), sqlite_where=sa.text("state = 'open' AND kind IN ('service', 'mfk', 'warranty_end')"))
    op.create_index('uq_service_due_date_open_own_kind', 'service_due_date', ['tenant_id', 'vehicle_id', 'own_kind_id'], unique=True, postgresql_where=sa.text("state = 'open' AND kind = 'own'"), sqlite_where=sa.text("state = 'open' AND kind = 'own'"))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('uq_service_due_date_open_own_kind', table_name='service_due_date', postgresql_where=sa.text("state = 'open' AND kind = 'own'"), sqlite_where=sa.text("state = 'open' AND kind = 'own'"))
    op.drop_index('uq_service_due_date_open_fixed_kind', table_name='service_due_date', postgresql_where=sa.text("state = 'open' AND kind IN ('service', 'mfk', 'warranty_end')"), sqlite_where=sa.text("state = 'open' AND kind IN ('service', 'mfk', 'warranty_end')"))
    op.drop_index('uq_service_due_date_open_declined_job', table_name='service_due_date', postgresql_where=sa.text("state = 'open' AND kind = 'declined_work'"), sqlite_where=sa.text("state = 'open' AND kind = 'declined_work'"))
    op.drop_index(op.f('ix_service_due_date_vehicle_id'), table_name='service_due_date')
    op.drop_index(op.f('ix_service_due_date_tenant_id'), table_name='service_due_date')
    op.drop_index(op.f('ix_service_due_date_own_kind_id'), table_name='service_due_date')
    op.drop_table('service_due_date')
    op.drop_index(op.f('ix_service_due_kind_tenant_id'), table_name='service_due_kind')
    op.drop_table('service_due_kind')
