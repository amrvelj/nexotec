"""KAN-707: two partial expression indexes on outbox_message for the unpublished facts two reads look up

Vehicle 360's stock-holding read (`app/vehicle/services/stock_holding.py::held_stock_item`, KAN-667,
ADR-160) runs on every detail GET and VIN PATCH. It looks for an
`inventory.pipeline_vehicle.vin_assigned` fact not yet published whose payload names the record
(`payload ->> 'vehicleId'`). Stock's «Einkauf stornieren» check
(`app/inventory/services/sales_contract.py::contract_with_invoice_requested`, KAN-630) does the
same for a `sales.contract.invoice_requested` fact by `payload ->> 'stockItemId'`. Nothing purges
`outbox_message`, so without an index each read scans every row of its event type ever written,
across all tenants.

Each index holds only that event type's rows that are not published (pending or dead), keyed by
the payload's id. Both reads write the key, the event type and the status as literals, so the
planner can use the index from a prepared statement's generic plan too. The «Einkauf stornieren»
read filters on status only once Stock's contract backfill is recorded in an environment
(`scripts/backfill_inventory_sales_contract_projection.py`); until then the index cannot serve it.

`outbox_message` is hot and large: each index is built CONCURRENTLY in an autocommit block, after
a DROP INDEX CONCURRENTLY IF EXISTS so a rerun repairs an INVALID one (ADR-134; migrations.md).
`app/core/outbox_model.py` declares both, with the same names and shapes.

Revision ID: 7b3e91c4d2a6
Revises: cd405dfb4eef
Create Date: 2026-12-13 20:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7b3e91c4d2a6"
down_revision: str | Sequence[str] | None = "cd405dfb4eef"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Written out rather than imported: a migration keeps the statements it ran.
# name -> (the payload key, the event type)
_INDEXES = {
    "ix_outbox_message_unpublished_vin_assigned_vehicle_id": ("vehicleId", "inventory.pipeline_vehicle.vin_assigned"),
    "ix_outbox_message_unpublished_invoice_requested_stock_item_id": ("stockItemId", "sales.contract.invoice_requested"),
}


def upgrade() -> None:
    with op.get_context().autocommit_block():
        for name, (key, event_type) in _INDEXES.items():
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {name}")
            op.execute(
                f"CREATE INDEX CONCURRENTLY {name} ON outbox_message ((payload ->> '{key}')) "
                f"WHERE event_type = '{event_type}' AND status <> 'published'"
            )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        for name in _INDEXES:
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {name}")
