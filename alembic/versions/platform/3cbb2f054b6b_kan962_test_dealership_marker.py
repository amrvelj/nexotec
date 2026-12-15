"""KAN-962 PR-6: the marker of Nexotec's own test Betrieb (`dealership.is_test_dealership`)

ADR-310 as amended, D2 = A (Anto, 2026-12-05): the manager of a Betrieb marked as Nexotec's test
one may deliver events on demand outside production (`POST /v1/platform/outbox/drain`, ADR-263).
The marker is a column of its own, false for every Betrieb; `scripts/seed_test_betrieb.py` alone
sets it, on the Betrieb its own create audit row says it made, and does so on every run - so the
Betrieb staging already holds is marked by the first deploy after this one (`render.yaml` upgrades
before it seeds). No data step here.

Downgrade drops the column; the next seed run after an upgrade sets it again.

Revision ID: 3cbb2f054b6b
Revises: 7c2e5a9d4b18
Create Date: 2026-12-14 16:40:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "3cbb2f054b6b"
down_revision: str | Sequence[str] | None = "7c2e5a9d4b18"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "dealership",
        sa.Column(
            "is_test_dealership",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
            comment="Nexotec's own test Betrieb (KAN-962), set by its seed alone.",
        ),
    )


def downgrade() -> None:
    # The seed sets it again on its next run after an upgrade.
    op.drop_column("dealership", "is_test_dealership")
