"""The plate-lookup cache (FR-C-02, C-D / KAN-42).

The identAPI's Vehicle Build answer to a plate lookup, reduced to plate →
Typenschein + Stammnummer + first registration (plus the make, model and
kind the picker shows). Every provider request is counted (licence §6) and
advisors retype the same plate while they talk to a contact, so an answer
is kept for `PLATE_LOOKUP_CACHE_TTL` (`app.vehicle.services.plate_lookup_cache`)
and a repeat lookup inside that window makes no request. Filled by a plate
lookup only, whole or not at all.

**Tenant-partitioned** (ADR-013): the rows are licensed provider data,
fetched with this dealer's own credentials, so a sister tenant never reads
them. The PRD's "improves with every lookup any dealer performs" would make
this table global; ADR-013 wins and the cache stays per tenant.

**Listed to its own Betrieb only** (Anto, 2026-12-24, KAN-1169): the one read
that names no plate is the Betrieb's list of its own lookups — plate, car, day
— under the field where a plate is typed. The auto-i-dat agreement, as read
that day (Risk Register A-9 asks for it in writing), allows single lookups and
not retrieving, keeping and passing on the stock of cars: so the list never
leaves the Betrieb and has no export. Every other read takes an exact plate or
an exact Stammnummer, and
`tests/architecture/test_plate_lookup_is_not_enumerable.py` fails on a second
listing.

One row per Vehicle Build row of the answer — a registered car and the
variant it named: a Wechselschild is two cars under one plate, and one car
the provider answers with several candidate variants is one row per variant
(KAN-919; the identification groups them back into one car). A refetch
replaces every row for the plate.

**The VIN** (KAN-919, Anto 2026-12-03): kept when the answer carried one, so a
cache hit carries the same identity as the live answer; nullable — the
provider may withhold it, and rows written before KAN-919 hold none.

**The variant the provider named** (KAN-592, ADR-126 architect's call,
option A): the Vehicle Build answer names the registered car's catalogue
variant (its FzKey); the row keeps the stored `ModelVariant`'s id, so a
cache hit gives the same single answer the live lookup gave instead of a
picker over every variant sharing the Typenschein. Nullable: an answer
without a variant, and every row written before KAN-592, still continue
at the Typenschein. A plain GUID with no foreign key, like
`VehicleConfiguration.catalogue_variant_id`: a variant the catalogue no
longer holds is read as none, never a broken row.
"""

import datetime as dt
import uuid

from sqlalchemy import Date, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import PrimaryKeyMixin, TenantScopedMixin
from app.core.text_collation import IDENTIFIER_TEXT
from app.core.types import GUID, UTCDateTime
from app.db import Base


class PlateLookupCacheEntry(PrimaryKeyMixin, TenantScopedMixin, Base):
    __tablename__ = "vehicle_plate_lookup_cache"
    __table_args__ = (
        Index("ix_vehicle_plate_lookup_cache_tenant_plate", "tenant_id", "plate"),
        Index("ix_vehicle_plate_lookup_cache_tenant_stammnummer", "tenant_id", "stammnummer"),
    )

    # Normalised: canton letters + digits, no whitespace ("ZH123456").
    plate: Mapped[str] = mapped_column(String(16), nullable=False)
    vehicle_kind_code: Mapped[str] = mapped_column(String(8), nullable=False)
    brand_name: Mapped[str] = mapped_column(String(120), nullable=False)
    model_description: Mapped[str] = mapped_column(String(200), nullable=False)
    production_from: Mapped[int | None] = mapped_column(Integer, nullable=True)
    production_to: Mapped[int | None] = mapped_column(Integer, nullable=True)
    type_approval_number: Mapped[str] = mapped_column(String(16), nullable=False)
    first_registration_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    stammnummer: Mapped[str] = mapped_column(String(16), nullable=False, info=IDENTIFIER_TEXT)
    # vehicle_model_variant.id (same context) the provider named; see the docstring.
    model_variant_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
    # The registered car's VIN as the answer carried it (KAN-919); see the docstring.
    vin: Mapped[str | None] = mapped_column(String(17), nullable=True)
    fetched_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
