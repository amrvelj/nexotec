"""KAN-1006 PR-2: pieces leave the list «Teile ohne Auftrag» — written off, or taken for an order

Slice 2, sections 3.6 and 3.19; checks 130, 131, 206, 223; ruling 193; ADR-276.

The journal `parts_purchase_movement` gains two kinds, `written_off` and `taken_from_list`, and
the columns they need: the list's row the pieces left, a write-off's number and its reason (one
of the Betrieb's write-off reasons, or typed; the label kept as it stood). The table stays
append-only (its trigger is untouched: DDL is not an UPDATE). No data step: nothing has left the
list before this revision. Downgrade fails while such a movement exists (the kind CHECK narrows
again), which is right: a downgrade cannot keep a write-off.

Revision ID: 9d4f1b7e2c63
Revises: 6f14c6c111ef
Create Date: 2026-12-12 23:40:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.core.types
from app.core.enum_type import enum_check_condition, enum_check_name

revision: str = "9d4f1b7e2c63"
down_revision: str | Sequence[str] | None = "6f14c6c111ef"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "parts_purchase_movement"
# MovementKind's values on the day of this revision (ADR-133: literals, never the enum).
_BEFORE = ["ordered", "arrived", "arrival_taken_back", "expected_date_changed"]
_AFTER = [*_BEFORE, "written_off", "taken_from_list"]
_KIND_CHECK = enum_check_name(_TABLE, "kind")
_CHECKS = {
    "ck_parts_purchase_movement_from_list": (
        "(kind IN ('written_off', 'taken_from_list')) = (part_without_order_id IS NOT NULL)"
    ),
    "ck_parts_purchase_movement_document_number": "(kind = 'written_off') = (document_number IS NOT NULL)",
    "ck_parts_purchase_movement_reason_label": "(kind = 'written_off') = (reason_label IS NOT NULL)",
    "ck_parts_purchase_movement_reason": "reason_id IS NULL OR kind = 'written_off'",
    "ck_parts_purchase_movement_taken_share": "kind <> 'taken_from_list' OR share_id IS NOT NULL",
}


def upgrade() -> None:
    op.add_column(_TABLE, sa.Column("part_without_order_id", app.core.types.GUID(), nullable=True))
    op.add_column(_TABLE, sa.Column("document_number", sa.String(length=16), nullable=True))
    op.add_column(_TABLE, sa.Column("reason_id", app.core.types.GUID(), nullable=True))
    op.add_column(_TABLE, sa.Column("reason_label", sa.String(length=200), nullable=True))
    op.create_index(op.f("ix_parts_purchase_movement_part_without_order_id"), _TABLE, ["part_without_order_id"])
    op.create_index(op.f("ix_parts_purchase_movement_reason_id"), _TABLE, ["reason_id"])
    op.create_index(
        "uq_parts_purchase_movement_document_number",
        _TABLE,
        ["tenant_id", "document_number"],
        unique=True,
        postgresql_where=sa.text("document_number IS NOT NULL"),
        sqlite_where=sa.text("document_number IS NOT NULL"),
    )
    op.create_foreign_key(
        "fk_parts_purchase_movement_part_without_order",
        _TABLE,
        "parts_part_without_order",
        ["part_without_order_id", "tenant_id"],
        ["id", "tenant_id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_parts_purchase_movement_reason",
        _TABLE,
        "parts_reason",
        ["reason_id", "tenant_id"],
        ["id", "tenant_id"],
        ondelete="RESTRICT",
    )
    op.drop_constraint(_KIND_CHECK, _TABLE, type_="check")
    op.create_check_constraint(_KIND_CHECK, _TABLE, enum_check_condition("kind", _AFTER))
    for name, condition in _CHECKS.items():
        op.create_check_constraint(name, _TABLE, condition)


def downgrade() -> None:
    for name in _CHECKS:
        op.drop_constraint(name, _TABLE, type_="check")
    op.drop_constraint(_KIND_CHECK, _TABLE, type_="check")
    op.create_check_constraint(_KIND_CHECK, _TABLE, enum_check_condition("kind", _BEFORE))
    op.drop_constraint("fk_parts_purchase_movement_reason", _TABLE, type_="foreignkey")
    op.drop_constraint("fk_parts_purchase_movement_part_without_order", _TABLE, type_="foreignkey")
    op.drop_index("uq_parts_purchase_movement_document_number", table_name=_TABLE)
    op.drop_index(op.f("ix_parts_purchase_movement_reason_id"), table_name=_TABLE)
    op.drop_index(op.f("ix_parts_purchase_movement_part_without_order_id"), table_name=_TABLE)
    op.drop_column(_TABLE, "reason_label")
    op.drop_column(_TABLE, "reason_id")
    op.drop_column(_TABLE, "document_number")
    op.drop_column(_TABLE, "part_without_order_id")
