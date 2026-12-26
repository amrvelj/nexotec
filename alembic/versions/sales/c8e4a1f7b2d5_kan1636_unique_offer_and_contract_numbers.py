"""Unique offer and contract numbers per Betrieb (KAN-1636)

`sales_offer.offer_number` and `sales_contract.contract_number` had only an index: the number range's
row lock (`platform.public.allocate_number`) was the one thing that kept a number from being given
twice. Stock items, workshop orders and parts orders already carry a unique constraint per Betrieb;
these two now do as well, so a script or a later defect cannot write a duplicate unnoticed.

Before the constraints are added, the upgrade counts the numbers held twice in one Betrieb and stops
with that count if there is any: a duplicate is a defect to look at, never something a migration
renumbers. Offline (`--sql`) the count is skipped and only the DDL renders. The tables are a
Betrieb's own offers and contracts (small), so the constraint is built in the upgrade's transaction.
The existing indexes stay: they carry the number searches.

Downgrade drops the two constraints.

Revision ID: c8e4a1f7b2d5
Revises: b5c2f8a6d419
Create Date: 2026-12-26 11:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c8e4a1f7b2d5"
down_revision: str | Sequence[str] | None = "b5c2f8a6d419"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NUMBERS = (
    ("sales_offer", "offer_number", "uq_sales_offer_tenant_id_offer_number"),
    ("sales_contract", "contract_number", "uq_sales_contract_tenant_id_contract_number"),
)


def _duplicates(table: str, column: str) -> int:
    return int(
        op.get_bind().scalar(
            sa.text(
                f"SELECT count(*) FROM (SELECT 1 FROM {table} GROUP BY tenant_id, {column} "  # table and column are the literals above
                "HAVING count(*) > 1) AS twice"
            )
        )
        or 0
    )


def upgrade() -> None:
    if op.get_context().as_sql:  # offline (`--sql`): what context.is_offline_mode() reports
        op.execute("-- duplicate check skipped: it reads rows and needs a live database")
    else:
        found = {table: _duplicates(table, column) for table, column, _ in _NUMBERS}
        if any(found.values()):
            raise RuntimeError(
                "KAN-1636: numbers held twice in one Betrieb, nothing changed: "
                + ", ".join(f"{table} {count}" for table, count in found.items())
            )
    for table, column, name in _NUMBERS:
        op.create_unique_constraint(name, table, ["tenant_id", column])


def downgrade() -> None:
    for table, _, name in reversed(_NUMBERS):
        op.drop_constraint(name, table, type_="unique")
