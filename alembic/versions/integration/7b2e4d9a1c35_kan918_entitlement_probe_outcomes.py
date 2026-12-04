"""KAN-918: the last outcome of each licence-option probe, and the probed «not granted» rows reset

1. `integration_entitlement_probe` — per connection and licence option, what the
   last «Test connection» probe came to: `granted`, `declined` (the provider
   refused the request: 403, 400, 422 — «could not be checked») or `failed`,
   with the HTTP status and the provider's json:api `title` (an identifier,
   never its free text). Kept apart from `integration_entitlement`: a declined
   probe no longer writes `granted = false` (auto-i's public OpenAPI document
   describes no 403 as «not licensed»), so it has to be recorded somewhere else
   for the card to show it.
2. Anto (2026-12-02): the `granted = false` rows the old probes wrote for
   `ausstattung` and `bewertung` on auto-i-dat connections are deleted once, so
   the next open (options; no row reads as allowed) or «Test connection»
   (valuation; no row reads as not granted until a probe grants it) asks with
   the feature's own request. `vin` keeps its rows (the test licence has VIN
   queries off), and a declared row is a person's statement and stays.

The downgrade drops the table; the deleted rows are not restored (the next probe
decides them again either way).

Revision ID: 7b2e4d9a1c35
Revises: 28d7bcdebcf5
Create Date: 2026-12-03 09:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op
from app.core.types import GUID, UTCDateTime

# revision identifiers, used by Alembic.
revision: str = "7b2e4d9a1c35"
down_revision: str | Sequence[str] | None = "28d7bcdebcf5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "integration_entitlement_probe",
        sa.Column("connection_id", GUID(), nullable=False),
        sa.Column("capability_code", sa.String(length=64), nullable=False),
        sa.Column("outcome", sa.String(length=16), nullable=False),
        sa.Column("http_status", sa.SmallInteger(), nullable=True),
        sa.Column("provider_error", sa.String(length=120), nullable=True),
        sa.Column("probed_at", UTCDateTime(), nullable=False),
        sa.Column("id", GUID(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
        sa.Column("created_by", GUID(), nullable=True),
        sa.Column("updated_by", GUID(), nullable=True),
        sa.CheckConstraint(
            "\"outcome\" IN ('granted', 'declined', 'failed')", name="ck_integration_entitlement_probe_outcome_enum"
        ),
        sa.ForeignKeyConstraint(["connection_id"], ["integration_connection.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_integration_entitlement_probe_connection_capability",
        "integration_entitlement_probe",
        ["connection_id", "capability_code"],
        unique=True,
    )
    reset_probed_refusals()


# Written out rather than imported: a migration keeps the statements it ran.
_RESET_PROBED_REFUSALS = (
    "DELETE FROM integration_entitlement e "
    "USING integration_connection c, integration_provider p "
    "WHERE e.connection_id = c.id AND c.provider_id = p.id AND p.provider_code = 'auto_i_dat' "
    "AND e.source = 'probed' AND e.granted = false AND e.capability_code IN ('ausstattung', 'bewertung')"
)


def reset_probed_refusals() -> None:
    """Step 2 of the module docstring, on its own so a test runs it against
    seeded rows (the tests build the schema without Alembic)."""

    op.execute(_RESET_PROBED_REFUSALS)


def downgrade() -> None:
    op.drop_index("uq_integration_entitlement_probe_connection_capability", table_name="integration_entitlement_probe")
    op.drop_table("integration_entitlement_probe")
