"""stock_item: a deleted car frees its VIN and its configuration (KAN-926)

`uq_stock_item_tenant_id_iso_vin_in_stock` and `uq_stock_item_tenant_id_configuration_id` count a car
only while it is not deleted (ADR-NEW-926), so the same car can be taken in again. The stock number,
`pipeline_ref` and chassis-number indexes stay: a number is never given twice, a confirmation delivered
again must find the deleted row, and a deleted car holds no vehicle record.

stock_item is hot: each new index is built CONCURRENTLY under a temporary name in an autocommit block,
after a DROP INDEX CONCURRENTLY IF EXISTS so a rerun repairs an INVALID one (ADR-134;
migrations-models.md). Then one transaction, with this revision's stamp, drops the old index and gives
the new one its name: the rule is never without an index, and the names the services match a refused
write by (`CONFIGURATION_INDEX`) do not change under a running instance.

The downgrade does the same with the wider predicates. It fails once a deleted car's VIN or
configuration was taken in again: two rows then hold it.

Revision ID: d17a5e8c3f60
Revises: 6b2f0c9d41e7
Create Date: 2026-12-26 23:05:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d17a5e8c3f60"
down_revision: str | Sequence[str] | None = "6b2f0c9d41e7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "stock_item"
_VIN = "uq_stock_item_tenant_id_iso_vin_in_stock"
_CONFIGURATION = "uq_stock_item_tenant_id_configuration_id"
# app/inventory/models/stock_item.py::ISO_VIN_PATTERN, as a literal (ADR-133).
_VIN_IN_STOCK = "vin ~ '^[A-HJ-NPR-Z0-9]{17}$' AND left_stock_at IS NULL"
_CONFIGURED = "configuration_id IS NOT NULL"


def _rebuild(predicates: dict[str, tuple[str, str]]) -> None:
    with op.get_context().autocommit_block():
        for name, (columns, where) in predicates.items():
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {name}_new")
            op.execute(f"CREATE UNIQUE INDEX CONCURRENTLY {name}_new ON {_TABLE} ({columns}) WHERE {where}")
    for name in predicates:
        op.execute(f"DROP INDEX {name}")
        op.execute(f"ALTER INDEX {name}_new RENAME TO {name}")


def upgrade() -> None:
    _rebuild(
        {
            _VIN: ("tenant_id, vin", f"{_VIN_IN_STOCK} AND deleted_at IS NULL"),
            _CONFIGURATION: ("tenant_id, configuration_id", f"{_CONFIGURED} AND deleted_at IS NULL"),
        }
    )


def downgrade() -> None:
    _rebuild(
        {
            _VIN: ("tenant_id, vin", _VIN_IN_STOCK),
            _CONFIGURATION: ("tenant_id, configuration_id", _CONFIGURED),
        }
    )
