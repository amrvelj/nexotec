"""KAN-461 PR-3, exit criterion 4 for Vehicles: `GET /v1/vehicle-mdm/search`
timed as the Stock grid is (`list_query_measure.py` says how), on `--items`
vehicle records (default 200'000 — ten times a large group's 20'000 cars)
with the catalogue they match (brands, model groups, variants), their
odometer readings and equipment lists. The list shows the cars the caller's
dealer group knows (KAN-1339, `vehicle_group_vehicle`): `--items` is that
group's cars, and `--other-tenants` (default 1) as many again of a group the
list must not read; that one sells a single brand. ~60% of the cars carry a
current plate in the group's register (~10% an ended one before it, KAN-1168),
and as many another group's, which the list must not read either.

KAN-1112 (ADR-NEW-1112): the list reads the values on the group's own row,
which the seed works out as every writer does (`refresh_list_rows`). Beside
the registry's cases it times the search text, filters few cars match and page
two; then every case again for the one-brand group, and with five facts
pending, whose cars are worked out live (the normal state of staging, which
runs no worker). It ends with the size of the row's indexes and the time one
mileage takes to write. `--fields plate` times one column's cases alone.

    python scripts/measure_vehicle_list_query_performance.py \\
        --database-url postgresql+psycopg://dms:dms@localhost:5432/postgres
"""

import contextlib
import datetime as dt
import random
import statistics
import sys
import time
import uuid
from collections.abc import Iterator, Sequence

from list_query_measure import NEXT_PAGE, Grid, Situation, main

_BRANDS = ["Audi", "BMW", "Citroën", "Dacia", "Fiat", "Ford", "Honda", "Hyundai", "Jeep", "Kia", "Mazda",
           "Mercedes-Benz", "Mini", "Mitsubishi", "Nissan", "Opel", "Peugeot", "Porsche", "Renault", "Seat",
           "Škoda", "Subaru", "Suzuki", "Tesla", "Toyota", "Volvo", "VW", "Alfa Romeo", "Cupra", "Lexus"]
_CODES = ["A01", "B12", "C3X", "D44", "E50", "F6", "G7Z", "H80", "J9", "K10"]
_EXTRAS = ["Sitzheizung", "Navigationssystem", "Anhängerkupplung", "Panoramadach", "Rückfahrkamera", "Tempomat"]
_TRAITS = ["Unfallfrei", "Nichtraucher", "Garagenfahrzeug", "Unfallwagen", "Erstbesitz"]
_SEEDED = 0  # how many groups the run has seeded


def _catalogue(db, rng: random.Random, brand_names: list[str]) -> list[uuid.UUID]:
    """Each brand × 12 model groups × 10 variants."""

    from sqlalchemy import insert

    from app.core.base import utcnow
    from app.core.uuid7 import uuid7
    from app.vehicle.models.catalogue import Brand, ModelGroup, ModelVariant

    now = utcnow()
    brands: list[dict] = []
    groups: list[dict] = []
    variants: list[dict] = []
    for name in brand_names:
        brand_id = uuid7()
        brands.append({"id": brand_id, "code": f"{name.lower()}-{uuid.uuid4().hex[:4]}", "display_name": name,
                       "version": 1, "created_at": now, "updated_at": now})
        for g in range(12):
            group_id = uuid7()
            groups.append({"id": group_id, "brand_id": brand_id, "name": f"{name[:3]} Modell {g}",
                           "created_at": now, "updated_at": now})
            for v in range(10):
                variants.append({"id": uuid7(), "model_group_id": group_id, "name": f"{1.0 + v / 5:.1f} Variante {v}",
                                 "model_year_from": 2010 + v, "version": 1, "created_at": now, "updated_at": now})
    db.execute(insert(Brand), brands)
    db.execute(insert(ModelGroup), groups)
    db.execute(insert(ModelVariant), variants)
    db.commit()
    return [uuid.UUID(str(row["id"])) for row in variants]


_CANTONS = ["ZH", "BE", "LU", "AG", "SG", "TI", "VD", "GE", "BS", "FR"]


def _seed_vehicles(session_factory, scope: uuid.UUID, count: int, rng: random.Random) -> None:
    """`count` live records: ~70% matched to a variant, ~5% a merged-away
    duplicate beside them, 0–3 odometer readings each, ~50% equipment."""

    global _SEEDED
    from sqlalchemy import insert

    from app.core.base import utcnow
    from app.core.uuid7 import uuid7
    from app.vehicle.models.group_vehicle import GroupVehicle, GroupVehicleFill
    from app.vehicle.models.plate import VehiclePlate
    from app.vehicle.models.vehicle_history import OdometerSource, VehicleOdometerReading
    from app.vehicle.models.vehicle_mdm import CatalogueMatchStatus, VehicleIdentifierKind, VehicleMdm, VehicleStatus
    from app.vehicle.services.list_values import refresh_list_rows

    now = utcnow()
    offset = _SEEDED * 10_000_000
    _SEEDED += 1
    with session_factory() as db:
        # The migration records the fill on an empty register; the schema may also come without it.
        if db.query(GroupVehicleFill).first() is None:
            db.add(GroupVehicleFill(completed_at=now, rows_added=0))
        # The first group sells every brand; the next, a single one (KAN-1112).
        variants = _catalogue(db, rng, _BRANDS if _SEEDED == 1 else ["VW"])
        vehicles: list[dict] = []
        readings: list[dict] = []
        plates: list[dict] = []
        other_group = uuid.uuid4()

        def flush() -> None:
            seeded = [row["id"] for row in vehicles]
            if vehicles:
                db.execute(insert(VehicleMdm), vehicles)
                db.execute(insert(GroupVehicle), [
                    {"id": uuid7(), "group_id": scope, "vehicle_id": row["id"], "known_since": now} for row in vehicles
                ])
                vehicles.clear()
            if readings:
                db.execute(insert(VehicleOdometerReading), readings)
                readings.clear()
            if plates:
                db.execute(insert(VehiclePlate), plates)
                plates.clear()
            refresh_list_rows(db, seeded)
            db.commit()

        def plate(vehicle_id, group, number, *, start, end=None):
            canton = _CANTONS[number % len(_CANTONS)]
            plates.append({
                "id": uuid7(), "version": 1, "created_at": now, "updated_at": now, "group_id": group,
                "vehicle_id": vehicle_id, "plate": f"{canton} {number}", "canton": canton,
                "valid_from": start, "valid_to": end, "is_interchangeable": False,
                "plate_group_id": None, "recording_tenant_id": uuid.uuid4(),
            })

        def maybe(value, empty=0.5):
            return None if rng.random() < empty else value

        for i in range(count):
            vehicle_id = uuid7()
            matched = rng.random() < 0.7
            registered = now.date() - dt.timedelta(days=rng.randint(0, 9000))
            vehicles.append({
                "id": vehicle_id, "version": 1, "created_at": now - dt.timedelta(days=rng.randint(0, 2000)),
                "updated_at": now - dt.timedelta(minutes=rng.randint(0, 2_000_000)),
                "vin": f"WVWZZZ{offset + i:011d}", "identifier_kind": VehicleIdentifierKind.VIN,
                "vehicle_number": f"F-{offset + i:08d}",
                "stammnummer": maybe(f"{offset + i:09d}", 0.4), "type_approval_number": maybe(f"{rng.randint(0, 999999):06d}", 0.5),
                "first_registration_date": maybe(registered, 0.1),
                "catalogue_variant_id": rng.choice(variants) if matched else None,
                "catalogue_match_status": CatalogueMatchStatus.MATCHED if matched else CatalogueMatchStatus.UNVERIFIED,
                "vehicle_status": rng.choices(list(VehicleStatus), weights=[90, 4, 5, 1])[0],
                "ausstattung_codes": maybe(rng.sample(_CODES, rng.randint(1, 4))),
                "extras": maybe(rng.sample(_EXTRAS, rng.randint(1, 3))),
                "eigenschaften": maybe(rng.sample(_TRAITS, rng.randint(1, 2)), 0.6),
                "provider_ausstattung": maybe({"de": "Leder, Klimaautomatik", "fr": "Cuir, climatisation"}, 0.7),
            })
            today = now.date()
            if rng.random() < 0.6:
                number = rng.randint(1, 999_999)
                if rng.random() < 0.1:
                    plate(vehicle_id, scope, rng.randint(1, 999_999), start=today - dt.timedelta(days=900),
                          end=today - dt.timedelta(days=400))
                plate(vehicle_id, scope, number, start=today - dt.timedelta(days=rng.randint(0, 399)))
            if rng.random() < 0.6:
                plate(vehicle_id, other_group, rng.randint(1, 999_999), start=today - dt.timedelta(days=10))
            for r in range(rng.choice([0, 1, 1, 2, 3])):
                readings.append({
                    "id": uuid7(), "vehicle_id": vehicle_id, "value": rng.randint(0, 250_000),
                    "reading_date": now.date() - dt.timedelta(days=rng.randint(0, 3000)), "source": OdometerSource.MANUAL,
                    "implausible": False, "recording_tenant_id": uuid.uuid4(), "created_at": now, "updated_at": now,
                })
            if len(vehicles) >= 5000:
                flush()
        flush()


def _registry():
    # Imported here, after the harness has pointed `DMS_DATABASE_URL` at the seeded database.
    from app.vehicle.services.vehicle_grid import VEHICLE_COLUMNS

    return VEHICLE_COLUMNS


@contextlib.contextmanager
def _one_brand(_session_factory, _scope: uuid.UUID, others: Sequence[uuid.UUID]) -> Iterator[uuid.UUID]:
    yield others[0]


@contextlib.contextmanager
def _five_facts_pending(session_factory, scope: uuid.UUID, others: Sequence[uuid.UUID]) -> Iterator[uuid.UUID]:
    """Five cars of the other group's are named by facts of the measured one's no consumer has seen;
    they count as delivered after."""

    from sqlalchemy import select, update

    from app.core.base import utcnow
    from app.core.outbox import OutboxEvent, publish
    from app.core.outbox_model import OutboxMessage, OutboxStatus
    from app.vehicle.models.group_vehicle import GroupVehicle
    from app.vehicle.services.group_vehicle import PARTY_LINKED

    with session_factory() as db:
        for vehicle_id in db.scalars(select(GroupVehicle.vehicle_id).where(GroupVehicle.group_id == others[0]).limit(5)):
            publish(db, OutboxEvent(
                event_type=PARTY_LINKED, tenant_id=scope, producer="contact", aggregate_type="vehicle_party",
                aggregate_id=uuid.uuid4(), payload={"vehicleId": str(vehicle_id)},
            ))
        db.commit()
    yield scope
    with session_factory() as db:
        db.execute(
            update(OutboxMessage)
            .where(OutboxMessage.event_type == PARTY_LINKED)
            .values(status=OutboxStatus.PUBLISHED, published_at=utcnow())
        )
        db.commit()


def _report(session_factory, scope: uuid.UUID) -> list[str]:
    """What the row and its indexes weigh, and what they cost a writer."""

    from sqlalchemy import select, text

    from app.core.base import utcnow
    from app.vehicle.models.group_vehicle import GroupVehicle
    from app.vehicle.models.vehicle_history import OdometerSource
    from app.vehicle.services.vehicle_history import record_odometer_reading

    with session_factory() as db:
        table = db.scalar(text("SELECT pg_table_size('vehicle_group_vehicle')")) / 1e6
        indexes = db.execute(text(
            "SELECT indexrelid::regclass::text, pg_relation_size(indexrelid) / 1e6 FROM pg_index "
            "WHERE indrelid = 'vehicle_group_vehicle'::regclass ORDER BY 1"
        )).all()
        cars = db.scalars(select(GroupVehicle.vehicle_id).where(GroupVehicle.group_id == scope).limit(100)).all()
        timings = []
        for vehicle_id in cars:
            t0 = time.perf_counter()
            record_odometer_reading(
                db, vehicle_id=vehicle_id, value=300_000, reading_date=utcnow().date(), source=OdometerSource.MANUAL,
                recording_tenant_id=uuid.uuid4(),
            )
            timings.append((time.perf_counter() - t0) * 1000)
    timings.sort()
    return [
        f"vehicle_group_vehicle: {table:.0f} MB, {len(indexes)} indexes {sum(size for _name, size in indexes):.0f} MB",
        *(f"  {name:58} {size:7.1f} MB" for name, size in indexes),
        (
            f"One mileage recorded, its list row included: p50 {statistics.median(timings):.1f} ms, "
            f"p95 {timings[round(0.95 * len(timings)) - 1]:.1f} ms ({len(timings)} writes)"
        ),
    ]


VEHICLE_GRID = Grid(
    path="/v1/vehicle-mdm/search", registry=_registry, seed=_seed_vehicles, items=200_000, other_tenants=1,
    tables=(
        "vehicle_mdm", "vehicle_group_vehicle", "vehicle_odometer_reading", "vehicle_plate", "vehicle_model_variant", "vehicle_model_group",
        "vehicle_brand",
    ),
    role="sales", items_path=("filtered", "items"), scoped_by_group=True,
    more_cases=(
        ("the list as it opens", {}),
        ("search «Modell 3» (a model)", {"q": "Modell 3"}),
        ("search «F-000001» (part of a number)", {"q": "F-000001"}),
        ("search «zzz» (nothing)", {"q": "zzz"}),
        ("few: plate:contains:12345", {"filter": "plate:contains:12345"}),
        ("few: vin:contains:0123456", {"filter": "vin:contains:0123456"}),
        ("few: extras:contains:zzz", {"filter": "extras:contains:zzz"}),
        ("few: make:equals:Lexus, by mileage", {"filter": "make:equals:Lexus", "sort": "mileage:desc"}),
        ("few: make:equals:zzz", {"filter": "make:equals:zzz"}),
        ("many: make:notEquals:zzz, by plate", {"filter": "make:notEquals:zzz", "sort": "plate:asc"}),
        ("page two, by make", {"sort": "make:asc", "cursor": NEXT_PAGE}),
        ("page two, by mileage", {"sort": "mileage:desc", "cursor": NEXT_PAGE}),
    ),
    situations=(Situation("one brand", _one_brand), Situation("five facts pending", _five_facts_pending)),
    report=_report,
)


if __name__ == "__main__":
    sys.exit(main(VEHICLE_GRID, __doc__ or ""))
