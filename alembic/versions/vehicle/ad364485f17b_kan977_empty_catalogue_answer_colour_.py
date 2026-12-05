"""KAN-977: colour states an empty catalogue answer left as «variant unknown»

Until KAN-977 the colour load read a catalogue answer of 200 with no row as
"the key is gone at the provider" and stored that as a finished state
(`present`, `variant_unknown_at_provider`). On staging the same keys' options
and images loaded in the same open, so the screen's «auto-i-dat führt diese
Variante nicht mehr» was false, and the master data riding on that request
never filled. Such an answer is now `ProviderAnswerEmptyError`; only a 404
still stores `variant_unknown_at_provider`.

A stored state cannot say which of the two answers wrote it, so **every**
colour state stored as `present` + `variant_unknown_at_provider` is deleted,
in every Betrieb, and the next open asks once more (a state row's absence
means "never asked"). A genuine 404 goes too: it costs one more metered
request on its car's next open, once. That one-time re-ask is this
migration's, not a refresh («Neu laden» stays the one refresh, ADR-123) — the
precedent is KAN-917's `e366d7069e30`, the same statement for the same
reason. Only colours: no other detail ever stored that note. No colour rows
were stored with it, so nothing else goes.

The downgrade restores nothing: the next open decides each state again.

Revision ID: ad364485f17b
Revises: fe2995ff3d36
Create Date: 2026-12-05 11:10:46.034928

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "ad364485f17b"
down_revision: str | Sequence[str] | None = "fe2995ff3d36"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Written out rather than imported: a migration keeps the statements it ran.
_DELETE_VARIANT_UNKNOWN_COLOUR_STATES = (
    "DELETE FROM vehicle_variant_detail_state "
    "WHERE detail = 'colours' AND state = 'present' AND error = 'variant_unknown_at_provider'"
)


def upgrade() -> None:
    delete_variant_unknown_colour_states()


def delete_variant_unknown_colour_states() -> None:
    """The module docstring's step, on its own so a test runs it against
    seeded rows (the tests build the schema without Alembic)."""

    op.execute(_DELETE_VARIANT_UNKNOWN_COLOUR_STATES)


def downgrade() -> None:
    """Nothing to restore: the deleted states are decided again on the next open."""
