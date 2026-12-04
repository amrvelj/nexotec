"""KAN-919: the plate-lookup cache keeps the registered car's VIN

Anto, 2026-12-03 («Yes, cache the VIN»): a repeat plate lookup within the
30-day window carries the VIN the live answer delivered, so a configuration
started from the cache is the same as one started from the live answer.
Same sensitivity class as the plate and Stammnummer already held, same TTL
and daily purge (`vehicle.plate_lookup_cache.purge`), never enumerable.

**Schema.** `vehicle_plate_lookup_cache.vin` — nullable VARCHAR(17), as the
parser delivers it (upper-cased). No index: rows are read by exact plate or
Stammnummer only.

**Data.** None. Rows written before this hold no VIN and read as before until
they are refetched or expire; the provider is never asked again to fill one.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b7d41e9c2a58"
down_revision: str | Sequence[str] | None = "dc565887ae62"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("vehicle_plate_lookup_cache", sa.Column("vin", sa.String(17), nullable=True))


def downgrade() -> None:
    op.drop_column("vehicle_plate_lookup_cache", "vin")
