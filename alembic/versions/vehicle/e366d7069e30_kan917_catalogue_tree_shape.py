"""KAN-917: the catalogue tree's request shape, and colour states a mismatch left

1. `vehicle_catalogue_tree_snapshot.tree_shape` — the request shape a stored
   tree answers. The tree request now also asks for the provider's model
   generations (KAN-917; ADR-112 guard 5 amended), so every tree stored before
   is shape 1 and is fetched again on its brand's next open — still served
   while that fetch fails, as an old tree always is.
2. The colour load read an answer whose row carried the asked key in another
   spelling as "the key is gone at the provider" and stored that as a
   finished state (`present`, `variant_unknown_at_provider`): the Betrieb then
   never saw the car's colours, and the master data riding on the same
   request never filled. The matching is fixed; **every** colour state stored
   as `present` + `variant_unknown_at_provider` is deleted, in every Betrieb,
   so the next open asks once more — a state row's absence means "never
   asked". A genuine 404 or empty answer was stored with the same note and no
   query tells it apart, so those go too: each costs one more metered request
   on its car's next open, once. That one-time re-ask is this migration's,
   not a refresh («Neu laden» stays the one refresh). Only colours: the other
   details are their own requests and never stored that note. The colour rows
   themselves were never stored, so nothing else goes.

The downgrade drops the column; the deleted states are not restored (the next
open decides them again either way).

Revision ID: e366d7069e30
Revises: d0850ecf1dd5
Create Date: 2026-12-02 22:07:04.729002

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e366d7069e30"
down_revision: str | Sequence[str] | None = "d0850ecf1dd5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "vehicle_catalogue_tree_snapshot",
        sa.Column(
            "tree_shape",
            sa.SmallInteger(),
            server_default=sa.text("1"),
            nullable=False,
            comment="the request shape the stored tree answers (KAN-917); an older shape is stale",
        ),
    )
    delete_mismatched_colour_states()


# Written out rather than imported: a migration keeps the statements it ran.
_DELETE_MISMATCHED_COLOUR_STATES = (
    "DELETE FROM vehicle_variant_detail_state "
    "WHERE detail = 'colours' AND state = 'present' AND error = 'variant_unknown_at_provider'"
)


def delete_mismatched_colour_states() -> None:
    """Step 2 of the module docstring, on its own so a test runs it against
    seeded rows (the tests build the schema without Alembic)."""

    op.execute(_DELETE_MISMATCHED_COLOUR_STATES)


def downgrade() -> None:
    op.drop_column("vehicle_catalogue_tree_snapshot", "tree_shape")
