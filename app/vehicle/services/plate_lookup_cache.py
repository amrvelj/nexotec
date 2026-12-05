"""Reads and writes of the plate-lookup cache (FR-C-02, C-D / KAN-42).

What a row is: one row of the identAPI's Vehicle Build answer to a plate
lookup (`GET /vehiclebuild/licenseplate/…`) — a registered car and the
catalogue variant it named, so one car answered with several candidate
variants is several rows (KAN-919) — reduced to plate → Typenschein +
Stammnummer + first registration (and the make, model and kind the picker
shows), the VIN when the answer carried one (KAN-919, Anto 2026-12-03), plus
the catalogue variant the answer named when it named one (KAN-592). Filled by a plate lookup only, and **whole or not
at all**: an answer with a record the account may not see whole is not
stored, since a part would later read as the whole truth about the plate
(`identification_registered._cache_plate_answer`). A Stammnummer (`vrn`) answer never
fills it.

**TTL: 30 days** (`PLATE_LOOKUP_CACHE_TTL`). A plate's answer changes only
when a plate is reassigned or a car is re-registered, both rare against a
30-day window, while advisors retype the same plate many times in one
negotiation and every provider request is counted (licence §6). A stale row
costs one wrong-looking picker the advisor can step past by typing the
Typenschein; a short TTL costs a request on every retype. Rows past the TTL are never read
and are deleted by the daily `vehicle.plate_lookup_cache.purge` job, so the
table never holds plate → Stammnummer pairs longer than it needs to
(revDSG data minimisation, PRD-Configurator §Data protection).

**Never enumerable.** Every public function here takes an exact `plate` or
an exact `stammnummer` plus the `tenant_id`; there is deliberately no
function that lists, pages or exports rows.
`tests/architecture/test_plate_lookup_is_not_enumerable.py` asserts it.
"""

import dataclasses
import datetime as dt
import uuid

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.integration.public import PlateInfoData
from app.vehicle.models.plate_lookup_cache import PlateLookupCacheEntry

PLATE_LOOKUP_CACHE_TTL = dt.timedelta(days=30)


@dataclasses.dataclass(frozen=True)
class CachedPlateRecord:
    """One cached Vehicle Build row: the provider's plate record, the id of
    the stored catalogue variant it named, if any (KAN-592), and the car's
    VIN when the answer carried one (KAN-919)."""

    info: PlateInfoData
    model_variant_id: uuid.UUID | None = None
    vin: str | None = None


def _fresh_after(now: dt.datetime) -> dt.datetime:
    return now - PLATE_LOOKUP_CACHE_TTL


def _distinct(rows) -> list[CachedPlateRecord]:
    """Two concurrent first lookups of one plate can both store the answer;
    the same record twice must never read as a Wechselschild."""

    return list(dict.fromkeys(_to_record(row) for row in rows))


def _to_record(row: PlateLookupCacheEntry) -> CachedPlateRecord:
    info = PlateInfoData(
        vehicle_kind_code=row.vehicle_kind_code,
        brand_name=row.brand_name,
        model_description=row.model_description,
        production_from=row.production_from,
        production_to=row.production_to,
        type_approval_number=row.type_approval_number,
        first_registration_date=row.first_registration_date,
        stammnummer=row.stammnummer,
    )
    return CachedPlateRecord(info=info, model_variant_id=row.model_variant_id, vin=row.vin)


def cached_records_for_plate(
    db: Session, *, tenant_id: uuid.UUID, plate: str, now: dt.datetime | None = None
) -> list[CachedPlateRecord] | None:
    """The fresh cached answer for exactly this plate, or `None` when there
    is none. An empty list is never returned: a provider miss is not cached,
    because the next lookup may well be the one that finds a newly
    registered car.
    """

    rows = db.scalars(
        select(PlateLookupCacheEntry)
        .where(
            PlateLookupCacheEntry.tenant_id == tenant_id,
            PlateLookupCacheEntry.plate == plate,
            PlateLookupCacheEntry.fetched_at > _fresh_after(now or utcnow()),
        )
        .order_by(PlateLookupCacheEntry.stammnummer, PlateLookupCacheEntry.id)
    ).all()
    if not rows:
        return None
    return _distinct(rows)


def cached_records_for_stammnummer(
    db: Session, *, tenant_id: uuid.UUID, stammnummer: str, now: dt.datetime | None = None
) -> list[CachedPlateRecord]:
    """FR-C-02 step 3's fallback (KAN-547): the live `vrn` lookup is asked
    first; a Stammnummer the provider does not answer for still resolves
    through an earlier plate lookup's cached answer."""

    rows = db.scalars(
        select(PlateLookupCacheEntry)
        .where(
            PlateLookupCacheEntry.tenant_id == tenant_id,
            PlateLookupCacheEntry.stammnummer == stammnummer,
            PlateLookupCacheEntry.fetched_at > _fresh_after(now or utcnow()),
        )
        .order_by(PlateLookupCacheEntry.fetched_at.desc(), PlateLookupCacheEntry.id)
    ).all()
    return _distinct(rows)


def store_records_for_plate(
    db: Session, *, tenant_id: uuid.UUID, plate: str, records: list[CachedPlateRecord], now: dt.datetime | None = None
) -> None:
    """Replaces every row held for this plate with the provider's latest
    answer. Flushes; the caller owns the transaction."""

    fetched_at = now or utcnow()
    db.execute(
        delete(PlateLookupCacheEntry).where(
            PlateLookupCacheEntry.tenant_id == tenant_id, PlateLookupCacheEntry.plate == plate
        )
    )
    for cached in records:
        record = cached.info
        db.add(
            PlateLookupCacheEntry(
                tenant_id=tenant_id,
                plate=plate,
                vehicle_kind_code=record.vehicle_kind_code,
                brand_name=record.brand_name,
                model_description=record.model_description,
                production_from=record.production_from,
                production_to=record.production_to,
                type_approval_number=record.type_approval_number,
                first_registration_date=record.first_registration_date,
                stammnummer=record.stammnummer,
                model_variant_id=cached.model_variant_id,
                vin=cached.vin,
                fetched_at=fetched_at,
            )
        )
    db.flush()


def purge_expired_plate_lookups(db: Session, *, now: dt.datetime | None = None) -> int:
    """Daily job: deletes every row past the TTL, across tenants. Returns
    the number of rows deleted. Deletes only — it reads nothing back."""

    result = db.execute(
        delete(PlateLookupCacheEntry).where(PlateLookupCacheEntry.fetched_at <= _fresh_after(now or utcnow()))
    )
    db.commit()
    return int(result.rowcount or 0)  # type: ignore[attr-defined]
