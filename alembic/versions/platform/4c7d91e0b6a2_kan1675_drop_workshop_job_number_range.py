"""KAN-1675: the number range «Gruppe im Werkstattauftrag» (`workshop_job`) is dropped

Nothing ever drew a number from it (Anto decided to drop it). Every row of the type is deleted and first written
to the audit log on its Betrieb (`entity_type` `number_range`, action `number_range_removed`, no
actor: a system write; `before` the row as it stood, so a pattern a Betrieb had changed is not lost).
A row that has handed out a number (`last_value` set) stops the migration, which names the count and
changes nothing. A frozen row alone does not: activation freezes every range at once.

The CHECK narrows with it. This runs while instances of the old code still serve: they show the range
from its seed until they end, and their attempt to store one (a new Betrieb, an edit) is refused
instead of leaving a row the new code cannot load. The CHECK is dropped first, whose table lock keeps
such a write out until the narrowed one stands.

Offline (`--sql`): the data step reads rows and needs a live database (`migrations.md`), so the
rendered SQL carries a comment in its place; the CHECK then refuses to be created over a row left.

**Downgrade** widens the CHECK and gives every dealer Betrieb the range back from its seed, frozen
since the activation where there was one. A pattern, start value or yearly reset a Betrieb had
changed does not come back; the audit row holds it. Roll the application back first: this
revision's code cannot load a `workshop_job` row.

Revision ID: 4c7d91e0b6a2
Revises: b83d5f0a6e17
Create Date: 2026-12-26 13:00:00.000000

"""

import json
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op
from app.core.enum_type import enum_check_condition, enum_check_name
from app.core.uuid7 import uuid7

# revision identifiers, used by Alembic.
revision: str = "4c7d91e0b6a2"
down_revision: str | Sequence[str] | None = "b83d5f0a6e17"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_REMOVED = "workshop_job"
# NumberRangeDocumentType's values before this revision (ADR-133: literals, never the enum).
_BEFORE = [
    "offer",
    "order_confirmation",
    "sales_contract",
    "purchase_contract",
    "invoice",
    "credit_note",
    "dunning",
    "service_order",
    "parts_order",
    "workshop_job",
    "stock_number",
    "parts_write_off",
]
_AFTER = [value for value in _BEFORE if value != _REMOVED]
_CHECK = enum_check_name("number_range", "document_type")


def _remove_rows(conn: sa.engine.Connection) -> int:
    rows = (
        conn.execute(
            sa.text(
                "SELECT id, tenant_id, pattern, start_value, yearly_reset, last_value, frozen_at"
                " FROM number_range WHERE document_type = :removed ORDER BY tenant_id"
            ),
            {"removed": _REMOVED},
        )
        .mappings()
        .all()
    )
    used = sum(row["last_value"] is not None for row in rows)
    if used:
        raise RuntimeError(
            f"KAN-1675: {used} number range(s) of the type {_REMOVED} have handed out a number. "
            "Deleting them would lose where the sequence stands. Nothing was changed."
        )
    audit = sa.text(
        "INSERT INTO audit_event (id, entity_type, entity_id, tenant_id, action, actor_id, before, reason, created_at)"
        " VALUES (:id, 'number_range', :range_id, :tenant_id, 'number_range_removed', NULL,"
        " CAST(:before AS JSON), 'KAN-1675: nothing draws a number from this range', now())"
    )
    for row in rows:
        before = {
            "documentType": _REMOVED,
            "pattern": row["pattern"],
            "startValue": row["start_value"],
            "yearlyReset": row["yearly_reset"],
            "lastValue": None,
            "frozenAt": row["frozen_at"].isoformat() if row["frozen_at"] else None,
        }
        conn.execute(
            audit,
            {"id": uuid7(), "range_id": row["id"], "tenant_id": row["tenant_id"], "before": json.dumps(before)},
        )
    conn.execute(sa.text("DELETE FROM number_range WHERE document_type = :removed"), {"removed": _REMOVED})
    return len(rows)


def upgrade() -> None:
    op.drop_constraint(_CHECK, "number_range", type_="check")
    if op.get_context().as_sql:
        op.execute(
            "-- KAN-1675 data step skipped: it reads rows and needs a live database "
            "(the workshop_job ranges are audited, then deleted)"
        )
    else:
        print(f"KAN-1675: {_remove_rows(op.get_bind())} number range(s) of the type {_REMOVED} audited and deleted")
    op.create_check_constraint(_CHECK, "number_range", enum_check_condition("document_type", _AFTER))


def downgrade() -> None:
    op.drop_constraint(_CHECK, "number_range", type_="check")
    op.create_check_constraint(_CHECK, "number_range", enum_check_condition("document_type", _BEFORE))
    op.execute(
        sa.text(
            "INSERT INTO number_range (id, tenant_id, document_type, pattern, start_value, yearly_reset, frozen_at,"
            " version, created_at, updated_at)"
            " SELECT gen_random_uuid(), d.id, :removed, :pattern, 1, true, d.activated_at, 1, now(), now()"
            " FROM dealership d WHERE d.kind <> 'platform'"
        ).bindparams(removed=_REMOVED, pattern="WA-{year}-{counter:5}")
    )
