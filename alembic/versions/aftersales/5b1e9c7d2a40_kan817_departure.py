"""KAN-817: the departure of a stay — handover and «Fahrzeug geht: festhalten»

Table 3.4, checks 38-41: on `service_stay` how the car left (`departure_kind`), who took it
(the kind, the contact, the name as shown), the key, the mileage with the car's last reading,
the payment tick and the record as the dialog showed it. Nullable columns on a table whose
`departed_at` no code wrote before this ticket, so a live database has nothing to backfill; a
stay that departed and lost its kind in this migration's own downgrade gets it back (a stay
whose orders are all cancelled left by «festhalten», any other by a handover) before the check that holds a departure and its kind together. The downgrade drops them.

Revision ID: 5b1e9c7d2a40
Revises: 126e0dd0693e
Create Date: 2026-12-02 10:00:00

"""
from collections.abc import Sequence

import sqlalchemy as sa

import app.core.types
from alembic import context, op

revision: str = '5b1e9c7d2a40'
down_revision: str | Sequence[str] | None = '126e0dd0693e'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('service_stay', sa.Column('departure_kind', sa.String(length=24), nullable=True))
    op.create_check_constraint(
        'ck_service_stay_departure_kind_enum', 'service_stay', "\"departure_kind\" IN ('handover', 'cancelled_order')"
    )
    op.add_column('service_stay', sa.Column('taken_by_kind', sa.String(length=16), nullable=True))
    op.create_check_constraint(
        'ck_service_stay_taken_by_kind_enum', 'service_stay', "\"taken_by_kind\" IN ('contact', 'driver', 'other')"
    )
    op.add_column('service_stay', sa.Column('taken_by_contact_id', app.core.types.GUID(), nullable=True,
                                            comment='Owned by the contact context (group-scoped). No DB-level FK.'))
    op.add_column('service_stay', sa.Column('taken_by_name', sa.String(length=200), nullable=True))
    op.add_column('service_stay', sa.Column('key_handed_over', sa.Boolean(), nullable=True))
    op.add_column('service_stay', sa.Column('departure_mileage', sa.Integer(), nullable=True))
    op.add_column('service_stay', sa.Column('departure_previous_mileage', sa.Integer(), nullable=True))
    op.add_column('service_stay', sa.Column('payment_received', sa.Boolean(), nullable=True))
    op.add_column('service_stay', sa.Column('departure_record', sa.JSON(), nullable=True))
    # No code wrote `departed_at` before KAN-817, so a live database holds no departed stay. One
    # can exist only after this migration's own downgrade (which keeps `departed_at` and drops the
    # kind): a stay all of whose orders are cancelled left by «Fahrzeug geht: festhalten», any
    # other by a handover — the gate allows nothing else.
    if context.is_offline_mode():
        op.execute("-- departure_kind backfill skipped: it reads rows and needs a live database")
    else:
        op.execute(
            "UPDATE service_stay SET departure_kind = CASE WHEN EXISTS ("
            " SELECT 1 FROM service_order_stay l JOIN service_order o ON o.id = l.service_order_id"
            " WHERE l.stay_id = service_stay.id) AND NOT EXISTS ("
            " SELECT 1 FROM service_order_stay l JOIN service_order o ON o.id = l.service_order_id"
            " WHERE l.stay_id = service_stay.id AND o.state <> 'cancelled')"
            " THEN 'cancelled_order' ELSE 'handover' END "
            "WHERE departed_at IS NOT NULL AND departure_kind IS NULL"
        )
    op.create_check_constraint(
        'ck_service_stay_departure_kind', 'service_stay', '(departed_at IS NULL) = (departure_kind IS NULL)'
    )


def downgrade() -> None:
    op.drop_constraint('ck_service_stay_departure_kind', 'service_stay', type_='check')
    op.drop_constraint('ck_service_stay_taken_by_kind_enum', 'service_stay', type_='check')
    op.drop_constraint('ck_service_stay_departure_kind_enum', 'service_stay', type_='check')
    for column in ('departure_record', 'payment_received', 'departure_previous_mileage', 'departure_mileage',
                   'key_handed_over', 'taken_by_name', 'taken_by_contact_id', 'taken_by_kind', 'departure_kind'):
        op.drop_column('service_stay', column)
