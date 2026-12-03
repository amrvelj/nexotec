"""KAN-918: tyre and energy-label states stored for a car without a Typenschein

Both details are asked by Typenschein. For a variant with none, the load sent
no request yet stored a finished state (`present`, no note) — and wrote a
call-log row for a request never sent. The state kept the detail from ever
being asked, even once a later visit linked a Typenschein. The load now asks
nothing and stores nothing without one; this deletes every `tyre_specs` and
`energy_label` state stored as `present` with no note on a variant that has
no Typenschein link today, in every Betrieb. Nothing could have been sent for
those, so no answer is lost; the next open asks once a Typenschein is linked.

The downgrade restores nothing (the next open decides the states again).

Revision ID: 4c8f1e6b2d70
Revises: d0850ecf1dd5
Create Date: 2026-12-03 09:10:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "4c8f1e6b2d70"
down_revision: str | Sequence[str] | None = "d0850ecf1dd5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    delete_states_without_a_typenschein()


# Written out rather than imported: a migration keeps the statements it ran.
_DELETE_STATES_WITHOUT_A_TYPENSCHEIN = (
    "DELETE FROM vehicle_variant_detail_state s "
    "WHERE s.detail IN ('tyre_specs', 'energy_label') AND s.state = 'present' AND s.error IS NULL "
    "AND NOT EXISTS (SELECT 1 FROM vehicle_model_variant_type_approval l "
    "WHERE l.model_variant_id = s.model_variant_id)"
)


def delete_states_without_a_typenschein() -> None:
    """The data step, on its own so a test runs it against seeded rows (the
    tests build the schema without Alembic)."""

    op.execute(_DELETE_STATES_WITHOUT_A_TYPENSCHEIN)


def downgrade() -> None:
    pass
