"""drop standard_text_delegation (KAN-914, D-A-49)

The per-category delegation of the standard texts (FR-A-28, KAN-199) is gone:
a standard text is written by the Betriebs-Admin and platform staff alone, so
nothing reads or writes the table any more. Who was given what, when and by
whom stays in the append-only audit log (`text_delegation_set` on the user).

Downgrade recreates the table in its last shape — b7e4d2a9c153's, with the
six-member category CHECK ec4559d84ad3 gave it — empty: the grants are in the
audit log, not restored. It is for a failed deploy only.

Revision ID: e3a8c5d2f714
Revises: 4c7d91e0b6a2
Create Date: 2026-12-27 01:20:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e3a8c5d2f714"
down_revision: str | Sequence[str] | None = "4c7d91e0b6a2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "standard_text_delegation"
# Frozen: the CHECK's members and wording as ec4559d84ad3 left them (enum_check_condition's).
_CATEGORIES = ("document", "email", "sms", "whatsapp", "internal_note", "workshop")


def upgrade() -> None:
    op.drop_index("ix_standard_text_delegation_user_id", table_name=_TABLE)
    op.drop_index("ix_standard_text_delegation_dealership_id", table_name=_TABLE)
    op.drop_table(_TABLE)


def downgrade() -> None:
    op.create_table(
        _TABLE,
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("dealership_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("dealership.id"), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("user.id"), nullable=False),
        sa.Column("category", sa.String(length=16), nullable=False),
        sa.Column("granted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("granted_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("valid_to", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            '"category" IN (' + ", ".join(f"'{c}'" for c in _CATEGORIES) + ")",
            name="ck_standard_text_delegation_category_enum",
        ),
        sa.UniqueConstraint("user_id", "category", name="uq_standard_text_delegation_user_id_category"),
    )
    op.create_index("ix_standard_text_delegation_dealership_id", _TABLE, ["dealership_id"])
    op.create_index("ix_standard_text_delegation_user_id", _TABLE, ["user_id"])
