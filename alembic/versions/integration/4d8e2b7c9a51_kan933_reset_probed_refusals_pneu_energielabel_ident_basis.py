"""KAN-933: the probed «not granted» rows of pneu, energielabel and ident_basis reset once

KAN-918 stopped a probe's 403 from writing `granted = false`: auto-i's public
OpenAPI document describes no 403 as «not licensed». Its migration
`7b2e4d9a1c35` deleted the rows the old probes had written for `ausstattung`
and `bewertung`. The rows they wrote for `pneu`, `energielabel` and
`ident_basis` rest on the same evidence; Anto (2026-12-15, Q1 A) rules the
same one-time reset for them. While they stood, `catalogue_details._load_one`
sent nothing for that detail and stored `not_in_contract`.

Only auto-i-dat connections, only `source = 'probed'`, only `granted = false`:
a declared row is a person's statement and stays (ADR-251); `vin` and
`bewertung` are read strictly (ADR-113) and are not touched here.

The downgrade restores nothing (the next probe or open decides the rows again).

Revision ID: 4d8e2b7c9a51
Revises: cadf5edfcc3f
Create Date: 2026-12-19 05:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "4d8e2b7c9a51"
down_revision: str | Sequence[str] | None = "cadf5edfcc3f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Written out rather than imported: a migration keeps the statements it ran.
_RESET_PROBED_REFUSALS = (
    "DELETE FROM integration_entitlement e "
    "USING integration_connection c, integration_provider p "
    "WHERE e.connection_id = c.id AND c.provider_id = p.id AND p.provider_code = 'auto_i_dat' "
    "AND e.source = 'probed' AND e.granted = false "
    "AND e.capability_code IN ('pneu', 'energielabel', 'ident_basis')"
)


def upgrade() -> None:
    reset_probed_refusals()


def reset_probed_refusals() -> None:
    """The whole upgrade, on its own so a test runs it against seeded rows (the tests build the
    schema without Alembic)."""

    op.execute(_RESET_PROBED_REFUSALS)


def downgrade() -> None:
    pass
