"""KAN-1683: «Keine Werbung» on the contact — when it was set and by whom

The mark is its time: a contact with `no_advertising_at` objected to
advertising, one without did not. No contact carries it today, so there is
nothing to fill in; both columns are nullable and without a default, a
catalogue-only change in Postgres. The downgrade refuses while a contact
carries the mark: without the column advertising would reach a person who
objected to it.

Revision ID: e7b3c9d5a1f4
Revises: c4e8a2f6d1b7
Create Date: 2026-12-26 22:40:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op

from app.core.types import GUID

# revision identifiers, used by Alembic.
revision: str = "e7b3c9d5a1f4"
down_revision: str | Sequence[str] | None = "c4e8a2f6d1b7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("contact", sa.Column("no_advertising_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "contact",
        sa.Column(
            "no_advertising_by_id",
            GUID(),
            nullable=True,
            comment="Owned by the platform context (User): who set «Keine Werbung». No DB-level FK (ADR-005); named on"
            " read (ADR-093).",
        ),
    )


def downgrade() -> None:
    if context.is_offline_mode():
        op.execute("-- check for contacts with «Keine Werbung» skipped: it reads rows and needs a live database")
    else:
        marked = op.get_bind().execute(
            sa.text("SELECT count(*) FROM contact WHERE no_advertising_at IS NOT NULL")
        ).scalar()
        if marked:
            raise RuntimeError(
                f"{marked} contact(s) objected to advertising and would be written to again without the mark: "
                "keep it elsewhere before downgrading (KAN-1683)."
            )
    op.drop_column("contact", "no_advertising_by_id")
    op.drop_column("contact", "no_advertising_at")
