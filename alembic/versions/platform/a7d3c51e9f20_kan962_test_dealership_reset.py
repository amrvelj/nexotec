"""KAN-962 PR-7: a reset of Nexotec's own test Betrieb, asked for by its Geschäftsführer (`test_dealership_reset`)

ADR-310 as amended, D1 = A (Anto, 2026-12-05): a reset archives the test Betrieb - its users
deactivated, renamed «(archiviert, Datum)», nothing deleted - and the seed makes a new one with the
same three sign-ins. The Geschäftsführer asks for it (`POST /v1/platform/test-dealership/reset`); the
seed carries it out at its next run. One row per request; a partial unique index keeps one open
request per Betrieb. No data step.

Downgrade drops the table: open requests are forgotten, archived Betriebe stay archived.

Revision ID: a7d3c51e9f20
Revises: 3cbb2f054b6b
Create Date: 2026-12-15 09:40:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

import app.core.types
from alembic import op

revision: str = "a7d3c51e9f20"
down_revision: str | Sequence[str] | None = "3cbb2f054b6b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "test_dealership_reset",
        sa.Column("dealership_id", app.core.types.GUID(), nullable=False, comment="The test Betrieb to reset."),
        sa.Column("requested_at", app.core.types.UTCDateTime(timezone=True), nullable=False),
        sa.Column(
            "requested_by",
            app.core.types.GUID(),
            nullable=False,
            comment="Its Geschäftsführer, who asked for the reset.",
        ),
        sa.Column(
            "archived_at",
            app.core.types.UTCDateTime(timezone=True),
            nullable=True,
            comment="When the seed archived the Betrieb; NULL while the request is open.",
        ),
        sa.Column("id", app.core.types.GUID(), nullable=False),
        sa.ForeignKeyConstraint(["dealership_id"], ["dealership.id"]),
        sa.ForeignKeyConstraint(["requested_by"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_test_dealership_reset_open",
        "test_dealership_reset",
        ["dealership_id"],
        unique=True,
        postgresql_where=sa.text("archived_at IS NULL"),
        sqlite_where=sa.text("archived_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_test_dealership_reset_open",
        table_name="test_dealership_reset",
        postgresql_where=sa.text("archived_at IS NULL"),
        sqlite_where=sa.text("archived_at IS NULL"),
    )
    op.drop_table("test_dealership_reset")
