"""KAN-930: the Treibstoff «Gas» — a canonical value for the provider's gas cars

Anto's ruling (2026-12-15, option A): one new `fuel_type` value `gas`
(DE Gas · FR Gaz · IT Gas · EN Gas). auto-i-dat's fuel code 5 of the
passenger-car and light-commercial groups (011, 021) is a gas car and had no
canonical value to map to (the list held petrol, diesel, electric, hybrid,
plugin_hybrid, hydrogen — trunk `c9654d846ac9`). The vehicle chain's
`20e812c01588` maps the code onto this value; it reads no platform table, so
the two chains may run in either order.

Same shape as `99538524fba1` (KAN-980): insert-if-absent, so a value an admin
already added by hand is left as it is. The value is listed **last**: a
`sort_order` above every value the list holds, no other row touched.

**Downgrade** removes the value only when this migration wrote it: a row with
no `created_by` (a write through the API records its user). A `gas` an admin
added by hand, before or after, stays.
It does not look at what carries the code: a variant or configuration whose
`fuel_type` is `gas` keeps it, a code the list no longer holds, until the
vehicle chain is downgraded too (`20e812c01588` removes the mapping, never a
value it gave).

Revision ID: 9fb623c63efd
Revises: a7d3c51e9f20
Create Date: 2026-12-25 04:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import Connection

from alembic import context, op
from app.core.uuid7 import uuid7

# revision identifiers, used by Alembic.
revision: str = "9fb623c63efd"
down_revision: str | Sequence[str] | None = "a7d3c51e9f20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LIST_CODE = "fuel_type"
# (value_code, label_de, label_fr, label_it, label_en) — Anto, 2026-12-15.
GAS: tuple[str, str, str, str, str] = ("gas", "Gas", "Gaz", "Gas", "Gas")


def _tables() -> tuple[sa.TableClause, sa.TableClause]:
    reference_list = sa.table(
        "reference_list",
        sa.column("id", postgresql.UUID(as_uuid=True)),
        sa.column("list_code", sa.String()),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    reference_value = sa.table(
        "reference_value",
        sa.column("id", postgresql.UUID(as_uuid=True)),
        sa.column("list_id", postgresql.UUID(as_uuid=True)),
        sa.column("value_code", sa.String()),
        sa.column("label_de", sa.String()),
        sa.column("label_fr", sa.String()),
        sa.column("label_it", sa.String()),
        sa.column("label_en", sa.String()),
        sa.column("sort_order", sa.Integer()),
        sa.column("active", sa.Boolean()),
        sa.column("version", sa.Integer()),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    return reference_list, reference_value


def apply(bind: Connection) -> bool:
    """Inserts `gas` unless the list holds it. Returns whether it did. Takes a
    connection so the tests can run it against the create_all schema without
    Alembic."""

    reference_list, reference_value = _tables()
    now = sa.func.now()
    list_id = bind.execute(sa.select(reference_list.c.id).where(reference_list.c.list_code == LIST_CODE)).scalar_one_or_none()
    if list_id is None:
        list_id = uuid7()
        bind.execute(reference_list.insert().values(id=list_id, list_code=LIST_CODE, created_at=now, updated_at=now))
    value_code, label_de, label_fr, label_it, label_en = GAS
    held = bind.execute(
        sa.select(reference_value.c.id).where(
            reference_value.c.list_id == list_id, reference_value.c.value_code == value_code
        )
    ).scalar_one_or_none()
    if held is not None:
        return False
    last = bind.execute(
        sa.select(sa.func.coalesce(sa.func.max(reference_value.c.sort_order) + 1, 0)).where(
            reference_value.c.list_id == list_id
        )
    ).scalar_one()
    bind.execute(
        reference_value.insert().values(
            id=uuid7(),
            list_id=list_id,
            value_code=value_code,
            label_de=label_de,
            label_fr=label_fr,
            label_it=label_it,
            label_en=label_en,
            sort_order=last,
            active=True,
            version=1,
            created_at=now,
            updated_at=now,
        )
    )
    return True


def revert(bind: Connection) -> None:
    """Deletes `gas` if this migration wrote it (no `created_by`); an admin's
    own value stays."""

    bind.execute(
        sa.text(
            "DELETE FROM reference_value WHERE value_code = 'gas' AND created_by IS NULL AND list_id IN "
            "(SELECT id FROM reference_list WHERE list_code = 'fuel_type')"
        )
    )


def upgrade() -> None:
    if context.is_offline_mode():
        op.execute("-- KAN-930 reference value skipped: insert-if-absent reads rows and needs a live database")
        return
    if not apply(op.get_bind()):
        print(f"KAN-930: {LIST_CODE}/{GAS[0]} already exists — left as it is.")


def downgrade() -> None:
    revert(op.get_bind())
