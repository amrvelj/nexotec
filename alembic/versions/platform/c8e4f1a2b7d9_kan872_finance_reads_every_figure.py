"""KAN-872: Finanzen reads every figure — the cells stored for it are removed, each audited

Anto, 24.12.2026: «Vor allem Finanzen, die müssen Zugriff auf alle Zahlen haben.» The role
`finance` reads every module with prices, Werkstatt in full; its cell is fixed in code
(`app.core.permissions.FIXED_READ_ROLES`) and the API stores none (422
`finance_reads_every_figure`). A `role_read_access` row stored for it before would say otherwise
on the screen and in the copy from a sister Betrieb, so each is deleted, and first written to the
audit log on its Betrieb (`entity_type` `dealership`, action `role_read_access_reset`, no actor: a
system write; `before` the cell as it was stored, `after` the fixed state), as the service audits a
change of a cell.

Offline (`--sql`): the data step reads rows and needs a live database (`migrations.md`), so the
rendered SQL carries a comment in its place.

**Downgrade** does nothing: the deleted cells stay deleted; their audit rows hold what they were.

Revision ID: c8e4f1a2b7d9
Revises: a7d3c51e9f20
Create Date: 2026-12-25 15:00:00.000000

"""

import json
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op
from app.core.uuid7 import uuid7

# revision identifiers, used by Alembic.
revision: str = "c8e4f1a2b7d9"
down_revision: str | Sequence[str] | None = "a7d3c51e9f20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ROLE = "finance"
_ACTION = "role_read_access_reset"
_REASON = "KAN-872: Finanzen reads every figure"


def _value(module: str, may_read: bool, with_prices: bool, *, is_default: bool) -> dict:
    # The shape of the service's audit value (`role_read_access._audit_value`).
    return {
        "role_read_access": {
            "role": _ROLE,
            "module": module,
            "mayRead": may_read,
            "withPrices": with_prices,
            "isDefault": is_default,
            "isPartial": False,
        }
    }


def reset_finance_cells(conn: sa.engine.Connection) -> int:
    """Audits and deletes every cell stored for finance; returns how many went."""

    rows = (
        conn.execute(
            sa.text(
                "SELECT id, dealership_id, module, may_read, with_prices FROM role_read_access"
                " WHERE role = :role ORDER BY dealership_id, module"
            ),
            {"role": _ROLE},
        )
        .mappings()
        .all()
    )
    audit = sa.text(
        "INSERT INTO audit_event (id, entity_type, entity_id, tenant_id, action, actor_id,"
        " acting_dealership_id, before, after, reason, created_at)"
        " VALUES (:id, 'dealership', :dealership_id, :dealership_id, :action, NULL,"
        " :dealership_id, CAST(:before AS JSON), CAST(:after AS JSON), :reason, now())"
    )
    for row in rows:
        conn.execute(
            audit,
            {
                "id": uuid7(),
                "dealership_id": row["dealership_id"],
                "action": _ACTION,
                "before": json.dumps(
                    _value(row["module"], bool(row["may_read"]), bool(row["with_prices"]), is_default=False)
                ),
                "after": json.dumps(_value(row["module"], True, True, is_default=True)),
                "reason": _REASON,
            },
        )
    if rows:
        conn.execute(sa.text("DELETE FROM role_read_access WHERE role = :role"), {"role": _ROLE})
    return len(rows)


def upgrade() -> None:
    if op.get_context().as_sql:
        op.execute(
            "-- KAN-872 data step skipped: it reads rows and needs a live database "
            "(the cells stored for finance are audited, then deleted)"
        )
    else:
        removed = reset_finance_cells(op.get_bind())
        print(f"KAN-872: {removed} finance read cell(s) audited and deleted")


def downgrade() -> None:
    pass
