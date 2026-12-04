"""KAN-936: a registered car's model year is cleared from the global variant

Until KAN-936 the Vehicle Build answer's `modelyear` — the model year of the
one registered car looked up — was parsed into the variant's master data and
stored by the fill-if-NULL sync on the shared `vehicle_model_variant` row
(ADR-075): the first car resolved to a variant gave every dealer's later car
its year, sometimes one outside the variant's own production window.

The parser still reads a variant's own top-level `modelyear` from a catalogue
row, but no catalogue row seen so far carries one (the identAPI fixtures and the
demo provider give a model year per catalogue price only), so every value this
column holds is taken to have come from a car's row. Not proven against a real
`VehicleCatalogData` answer; harmless either way, since a catalogue row that
does carry the variant's year fills it again. It is cleared; a catalogue visit that does carry a
variant's own year fills it again (fill-if-NULL, KAN-83). How many rows staging held
is on the ticket, not here.

Downgrade: nothing to restore — the values were never the variant's, and
which car's year each row held is not kept.

Revision ID: 9d3f6a2c8e41
Revises: e366d7069e30
Create Date: 2026-12-04 09:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

revision: str = "9d3f6a2c8e41"
down_revision: str | Sequence[str] | None = "e366d7069e30"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("UPDATE vehicle_model_variant SET model_year = NULL WHERE model_year IS NOT NULL")


def downgrade() -> None:
    pass
