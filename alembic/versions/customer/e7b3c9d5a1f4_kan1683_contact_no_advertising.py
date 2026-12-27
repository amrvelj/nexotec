"""KAN-1683: «Keine Werbung» on the contact — when it was set and by whom

The mark is its time: a contact with `no_advertising_at` objected to
advertising, one without did not. No contact carries it today, so there is
nothing to fill in; both columns are nullable and without a default, a
catalogue-only change in Postgres. The downgrade drops them, and with them
every mark set since: the audit log keeps those, the contact does not.

Revision ID: e7b3c9d5a1f4
Revises: c4e8a2f6d1b7
Create Date: 2026-12-26 22:40:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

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
    op.drop_column("contact", "no_advertising_by_id")
    op.drop_column("contact", "no_advertising_at")
