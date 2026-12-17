"""KAN-933: the probed «not granted» rows of pneu, energielabel and ident_basis reset, once

Anto (2026-12-15, Q1 A): the `granted = false` rows the old probes wrote for
`pneu`, `energielabel` and `ident_basis` on auto-i-dat connections are deleted
once, as KAN-918's migration `7b2e4d9a1c35` did for `ausstattung` and
`bewertung`. They rest on the same evidence: a probe's 403, which auto-i's
public OpenAPI document does not describe as «not licensed» (ADR-251), and
which a probe no longer writes as `granted = false` since KAN-918. While they
stood, `catalogue_details._load_one` sent nothing for that detail and stored
`not_in_contract` / `entitlement_absent`; once they are gone, the next open asks
the provider with the detail's own request (`_wanted`).

Kept: `vin` (ADR-113 reads it strictly; the test licence has VIN queries off),
`ausstattung`/`bewertung` (already reset), a granted row, another provider's row,
and a declared row — a person's statement.

Data only. The downgrade restores nothing: the next probe or open decides the
rows again either way.

Revision ID: 31449b2feb14
Revises: cadf5edfcc3f
Create Date: 2026-12-17 04:10:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "31449b2feb14"
down_revision: str | Sequence[str] | None = "cadf5edfcc3f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Written out rather than imported: a migration keeps the statements it ran.
_RESET_PROBED_REFUSALS = (
    "DELETE FROM integration_entitlement e "
    "USING integration_connection c, integration_provider p "
    "WHERE e.connection_id = c.id AND c.provider_id = p.id AND p.provider_code = 'auto_i_dat' "
    "AND e.source = 'probed' AND e.granted = false AND e.capability_code IN ('pneu', 'energielabel', 'ident_basis')"
)


def upgrade() -> None:
    reset_probed_refusals()


def reset_probed_refusals() -> None:
    """The whole upgrade, on its own so a test runs it against seeded rows
    (the tests build the schema without Alembic)."""

    op.execute(_RESET_PROBED_REFUSALS)


def downgrade() -> None:
    # Nothing to undo: the deleted rows were the probe's, and the next probe
    # or open decides them again.
    pass
