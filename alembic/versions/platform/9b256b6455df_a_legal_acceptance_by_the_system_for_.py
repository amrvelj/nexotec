"""a legal acceptance by the system, for the test Betrieb (KAN-962 D4)

Anto, 2026-12-10 (KAN-962 D4 = A): the seed of Nexotec's own test Betrieb on
staging records the acceptance of each current version of the legal texts as a
system entry, so no click is made in a person's name. A `legal_acceptance` row
now names either the accepting manager (`user_id`) or why the system accepted
(`system_reason`), exactly one of the two. Every existing row names a manager,
so the check holds for them as they are.

Revision ID: 9b256b6455df
Revises: 8b2f4d6a1c93
Create Date: 2026-12-10 08:40:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op
from app.core.types import GUID

# revision identifiers, used by Alembic.
revision: str = "9b256b6455df"
down_revision: str | Sequence[str] | None = "8b2f4d6a1c93"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "legal_acceptance",
        sa.Column(
            "system_reason",
            sa.String(length=64),
            nullable=True,
            comment="Why the system accepted instead of a person (KAN-962 D4); NULL when a manager accepted.",
        ),
    )
    op.alter_column(
        "legal_acceptance",
        "user_id",
        existing_type=GUID(),
        nullable=True,
        comment="The accepting manager (platform user); NULL for a system acceptance.",
        existing_comment="The accepting manager (platform user).",
    )
    op.create_check_constraint(
        "ck_legal_acceptance_person_or_system",
        "legal_acceptance",
        "(user_id IS NULL) <> (system_reason IS NULL)",
    )


def downgrade() -> None:
    # A system acceptance names no person: a downgrade cannot keep it under NOT NULL. It refuses
    # rather than delete evidence of an acceptance (the table is append-only).
    op.drop_constraint("ck_legal_acceptance_person_or_system", "legal_acceptance", type_="check")
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM legal_acceptance WHERE user_id IS NULL) THEN "
        "RAISE EXCEPTION 'legal_acceptance holds system acceptances (KAN-962 D4); they are evidence and are "
        "not deleted by a downgrade'; END IF; END $$"
    )
    op.alter_column(
        "legal_acceptance",
        "user_id",
        existing_type=GUID(),
        nullable=False,
        comment="The accepting manager (platform user).",
        existing_comment="The accepting manager (platform user); NULL for a system acceptance.",
    )
    op.drop_column("legal_acceptance", "system_reason")
