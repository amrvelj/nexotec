"""KAN-980: the option group «Pakete» — a canonical value for the provider's packs

Anto's ruling (2026-12-04): a new `option_group` value `packages` (DE Pakete ·
FR Packs · IT Pacchetti · EN Packages), **listed first**. auto-i-dat names an
option's group with a word; its `Pack` had no canonical value to map to (the
list held comfort, safety, infotainment, exterior, interior,
driver_assistance — `6ba0a99ed5c4`). The vehicle chain's `fe2995ff3d36` maps
the words onto these values; it reads no platform table, so the two chains
may run in either order.

Same shape as `b13e074523d7`: insert-if-absent, so a value an admin already
added by hand is left as it is. «First» is a `sort_order` below every value
the list holds — no other row is touched, so an admin's own ordering keeps
its relative order.

**Downgrade** removes the value only when this migration wrote it: a row with
no `created_by` (a write through the API records its user). A `packages` an
admin added by hand, before or after, stays.

Revision ID: 99538524fba1
Revises: b7d2e4f6a920
Create Date: 2026-12-04 13:10:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import Connection

from alembic import context, op
from app.core.uuid7 import uuid7

# revision identifiers, used by Alembic.
revision: str = "99538524fba1"
down_revision: str | Sequence[str] | None = "b7d2e4f6a920"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LIST_CODE = "option_group"
# (value_code, label_de, label_fr, label_it, label_en)
PACKAGES: tuple[str, str, str, str, str] = ("packages", "Pakete", "Packs", "Pacchetti", "Packages")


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
    """Inserts `packages` unless the list holds it. Returns whether it did.
    Takes a connection so the tests can run it against the create_all schema
    without Alembic."""

    reference_list, reference_value = _tables()
    now = sa.func.now()
    list_id = bind.execute(sa.select(reference_list.c.id).where(reference_list.c.list_code == LIST_CODE)).scalar_one_or_none()
    if list_id is None:
        list_id = uuid7()
        bind.execute(reference_list.insert().values(id=list_id, list_code=LIST_CODE, created_at=now, updated_at=now))
    value_code, label_de, label_fr, label_it, label_en = PACKAGES
    held = bind.execute(
        sa.select(reference_value.c.id).where(
            reference_value.c.list_id == list_id, reference_value.c.value_code == value_code
        )
    ).scalar_one_or_none()
    if held is not None:
        return False
    first = bind.execute(
        sa.select(sa.func.coalesce(sa.func.min(reference_value.c.sort_order) - 1, 0)).where(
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
            sort_order=first,
            active=True,
            version=1,
            created_at=now,
            updated_at=now,
        )
    )
    return True


def revert(bind: Connection) -> None:
    """Deletes `packages` if this migration wrote it (no `created_by`); an
    admin's own value stays."""

    bind.execute(
        sa.text(
            "DELETE FROM reference_value WHERE value_code = 'packages' AND created_by IS NULL AND list_id IN "
            "(SELECT id FROM reference_list WHERE list_code = 'option_group')"
        )
    )


def upgrade() -> None:
    if context.is_offline_mode():
        op.execute("-- KAN-980 reference value skipped: insert-if-absent reads rows and needs a live database")
        return
    if not apply(op.get_bind()):
        print(f"KAN-980: {LIST_CODE}/{PACKAGES[0]} already exists — left as it is.")


def downgrade() -> None:
    revert(op.get_bind())
