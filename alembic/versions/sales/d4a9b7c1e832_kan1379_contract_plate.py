"""The plate a sold car leaves with, on the registration's «Kontrollschilder» (KAN-1379, HO-05)

Six columns on `sales_contract_registration_point`, used by the point `plates` alone: the plate as typed,
the other cars' assignments the user agreed to move it from while the car's day is open, and what the
contract last stated (`sales.contract.plate_recorded`): the plate, its first day, the statement's number and time.

Backfill: until now the plate was typed in «Rechnung anfordern» and went out in
`sales.contract.invoice_requested`; Sales kept none of it. The outbox keeps every event, so each contract
that sent one gets its plate here, stated from the day that event said (the delivery date, else the day of
the request), as statement 0. Without it a correction could not name the plate it replaces and the car
would keep two. A contract whose list says otherwise by now («ohne Einlösung», «entfällt», «kein Schild»)
is left as it is: filling it would take the plate off the car at the next save, which nobody asked for.
Re-runnable: it fills only a point without a plate. Guarded for offline mode (KAN-174): it reads rows.

Downgrade drops the columns; the plates stay in the vehicles' register and in the outbox.

Revision ID: d4a9b7c1e832
Revises: c8f1e6a3b742
Create Date: 2026-12-29 00:30:00.000000

"""

import datetime as dt
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import context, op
from app.core.uuid7 import uuid7

# revision identifiers, used by Alembic.
revision: str = "d4a9b7c1e832"
down_revision: str | Sequence[str] | None = "c8f1e6a3b742"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "sales_contract_registration_point"

_SENT = sa.text(
    "SELECT DISTINCT ON (m.aggregate_id) c.id, c.tenant_id, m.payload->>'plate' AS plate, "
    "COALESCE(m.payload->>'deliveryDate', m.payload->>'requestedOn') AS valid_from "
    "FROM outbox_message m JOIN sales_contract c ON c.id = m.aggregate_id AND c.tenant_id = m.tenant_id "
    "WHERE m.event_type = 'sales.contract.invoice_requested' AND m.aggregate_type = 'sales_contract' "
    "AND m.payload->>'plate' IS NOT NULL "
    "AND COALESCE(m.payload->>'deliveryDate', m.payload->>'requestedOn') IS NOT NULL "
    "AND NOT EXISTS (SELECT 1 FROM sales_contract_registration r "
    "WHERE r.contract_id = c.id AND r.tenant_id = c.tenant_id AND r.mode = 'none') "
    "AND NOT EXISTS (SELECT 1 FROM sales_contract_registration_point p "
    "WHERE p.contract_id = c.id AND p.tenant_id = c.tenant_id AND p.code = 'plates' "
    "AND (p.plate IS NOT NULL OR p.state = 'not_applicable' OR p.plate_kind = 'none')) "
    "ORDER BY m.aggregate_id, m.occurred_at DESC, m.id DESC"
)
_FILL = sa.text(
    "INSERT INTO sales_contract_registration_point "
    "(id, tenant_id, contract_id, code, state, previous_document_received, plate, sent_plate, sent_plate_from, "
    "plate_revision, version, created_at, updated_at) "
    "VALUES (:id, :tenant_id, :contract_id, 'plates', 'open', false, :plate, :plate, :valid_from, 0, 1, :now, :now) "
    "ON CONFLICT ON CONSTRAINT uq_sales_contract_registration_point_code DO UPDATE "
    "SET plate = excluded.plate, sent_plate = excluded.sent_plate, sent_plate_from = excluded.sent_plate_from"
)


def backfill(conn: sa.engine.Connection) -> int:
    """Gives every contract that handed its plate over with the invoice request that plate; returns how many."""

    sent = conn.execute(_SENT).all()
    now = dt.datetime.now(dt.UTC)
    for contract_id, tenant_id, plate, valid_from in sent:
        conn.execute(
            _FILL,
            {
                "id": uuid7(), "tenant_id": tenant_id, "contract_id": contract_id, "plate": plate,
                "valid_from": dt.date.fromisoformat(valid_from), "now": now,
            },
        )
    return len(sent)


def upgrade() -> None:
    op.add_column(_TABLE, sa.Column("plate", sa.String(length=16), nullable=True))
    op.add_column(_TABLE, sa.Column("plate_move_from", sa.JSON(), nullable=True))
    op.add_column(_TABLE, sa.Column("sent_plate", sa.String(length=16), nullable=True))
    op.add_column(_TABLE, sa.Column("sent_plate_from", sa.Date(), nullable=True))
    op.add_column(_TABLE, sa.Column("plate_revision", sa.Integer(), nullable=False, server_default="0"))
    op.add_column(_TABLE, sa.Column("sent_plate_at", sa.DateTime(timezone=True), nullable=True))
    if context.is_offline_mode():
        op.execute(
            "-- KAN-1379 plate backfill skipped: it reads rows and needs a live database. A plate handed over with "
            "an invoice request before this migration is then not shown on its contract."
        )
        return
    print(f"KAN-1379 backfill: {backfill(op.get_bind())} contract(s) had handed a plate over with the invoice request")


def downgrade() -> None:
    for column in ("sent_plate_at", "plate_revision", "sent_plate_from", "sent_plate", "plate_move_from", "plate"):
        op.drop_column(_TABLE, column)
