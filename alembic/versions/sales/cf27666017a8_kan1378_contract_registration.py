"""KAN-1378 (HO-04): the registration («Einlösung») of a sold car

Two tables beside the signed contract, each row with its own version (ADR-408 (1)).
`sales_contract_registration`: who registers the car, «Halter, falls abweichend» (a contact, with
its label) and the remark, at most one row per contract.
`sales_contract_registration_point`: one row per point of the fixed list and contract. Neither has a
row until something is saved, so nothing is backfilled.

`sales_deal` gains «Papiere offen» (`papers_open`). A contract signed before this migration has every
point open, so its row is set to true; every other row stays false. The column is a NOT NULL with a
constant default, a metadata-only change on Postgres 11+.

Downgrade drops the column and the two tables with their rows.

Revision ID: cf27666017a8
Revises: 551b85fedc98
Create Date: 2026-12-25 20:45:38.243712

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

import app.core.types


# revision identifiers, used by Alembic.
revision: str = 'cf27666017a8'
down_revision: Union[str, Sequence[str], None] = '551b85fedc98'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('sales_contract_registration',
    sa.Column('contract_id', app.core.types.GUID(), nullable=False),
    sa.Column('mode', sa.String(length=16), nullable=False),
    sa.Column('keeper_contact_id', app.core.types.GUID(), nullable=True, comment='Owned by the contact context. No DB-level FK.'),
    sa.Column('keeper_label', sa.String(length=200), nullable=True),
    sa.Column('keeper_label_refreshed_at', app.core.types.UTCDateTime(timezone=True), nullable=True),
    sa.Column('remark', sa.String(length=500), nullable=True),
    sa.Column('id', app.core.types.GUID(), nullable=False),
    sa.Column('tenant_id', app.core.types.GUID(), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('created_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('updated_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('created_by', app.core.types.GUID(), nullable=True),
    sa.Column('updated_by', app.core.types.GUID(), nullable=True),
    sa.CheckConstraint("\"mode\" IN ('garage', 'buyer', 'none')", name='ck_sales_contract_registration_mode_enum'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('contract_id', name='uq_sales_contract_registration_contract')
    )
    op.create_index(op.f('ix_sales_contract_registration_keeper_contact_id'), 'sales_contract_registration', ['keeper_contact_id'], unique=False)
    op.create_index(op.f('ix_sales_contract_registration_tenant_id'), 'sales_contract_registration', ['tenant_id'], unique=False)
    op.create_table('sales_contract_registration_point',
    sa.Column('contract_id', app.core.types.GUID(), nullable=False),
    sa.Column('code', sa.String(length=32), nullable=False),
    sa.Column('state', sa.String(length=16), nullable=False),
    sa.Column('point_date', sa.Date(), nullable=True),
    sa.Column('insurer', sa.String(length=120), nullable=True),
    sa.Column('plate_kind', sa.String(length=8), nullable=True),
    sa.Column('previous_document_received', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('closed_at', app.core.types.UTCDateTime(timezone=True), nullable=True),
    sa.Column('closed_by', app.core.types.GUID(), nullable=True, comment='Owned by the platform context (User). No DB-level FK.'),
    sa.Column('closed_by_label', sa.String(length=200), nullable=True),
    sa.Column('id', app.core.types.GUID(), nullable=False),
    sa.Column('tenant_id', app.core.types.GUID(), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('created_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('updated_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('created_by', app.core.types.GUID(), nullable=True),
    sa.Column('updated_by', app.core.types.GUID(), nullable=True),
    sa.CheckConstraint("\"code\" IN ('insurance', 'papers_in', 'plates', 'mfk', 'code_178', 'new_registration_doc', 'buyer_papers_given')", name='ck_sales_contract_registration_point_code_enum'),
    sa.CheckConstraint("\"plate_kind\" IN ('own', 'new', 'none')", name='ck_sales_contract_registration_point_plate_kind_enum'),
    sa.CheckConstraint("\"state\" IN ('open', 'done', 'not_applicable')", name='ck_sales_contract_registration_point_state_enum'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('contract_id', 'code', name='uq_sales_contract_registration_point_code')
    )
    op.create_index(op.f('ix_sales_contract_registration_point_tenant_id'), 'sales_contract_registration_point', ['tenant_id'], unique=False)
    op.add_column('sales_deal', sa.Column('papers_open', sa.Boolean(), server_default='false', nullable=False))
    op.execute("UPDATE sales_deal SET papers_open = true WHERE entity_type = 'contract' AND status IN ('confirmed', 'invoiced')")


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('sales_deal', 'papers_open')
    op.drop_index(op.f('ix_sales_contract_registration_point_tenant_id'), table_name='sales_contract_registration_point')
    op.drop_table('sales_contract_registration_point')
    op.drop_index(op.f('ix_sales_contract_registration_tenant_id'), table_name='sales_contract_registration')
    op.drop_index(op.f('ix_sales_contract_registration_keeper_contact_id'), table_name='sales_contract_registration')
    op.drop_table('sales_contract_registration')
