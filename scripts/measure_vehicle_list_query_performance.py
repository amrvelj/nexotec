"""KAN-461 PR-3, exit criterion 4 for Vehicles: `GET /v1/vehicle-mdm/search`
timed as the Stock grid is (`list_query_measure.py` says how), on `--items`
vehicle records (default 200'000 — ten times a large group's 20'000 cars)
with the catalogue they match (brands, model groups, variants), their
odometer readings and equipment lists. The list shows the cars the caller's
dealer group knows (KAN-1339, `vehicle_group_vehicle`): `--items` is that
group's cars, and `--other-tenants` (default 1) as many again of a group the
list must not read. The worked-out columns (make, model,
variant, mileage, the equipment lists' first value) are subqueries.
KAN-1168: the Kontrollschild column reads the caller's group's register, so
the run is scoped by that group: ~60% of the cars carry a current plate in
it (a few a Wechselschild pair, ~10% an ended one before it), and as many
again in another group's register, which the list must not read.
`--fields plate` times one column's cases alone.

    python scripts/measure_vehicle_list_query_performance.py \\
        --database-url postgresql+psycopg://dms:dms@localhost:5432/postgres
"""

import datetime as dt
import random
import sys
import uuid

from list_query_measure import Grid, main

_BRANDS = ["Audi", "BMW", "Citroën", "Dacia", "Fiat", "Ford", "Honda", "Hyundai", "Jeep", "Kia", "Mazda",
           "Mercedes-Benz", "Mini", "Mitsubishi", "Nissan", "Opel", "Peugeot", "Porsche", "Renault", "Seat",
           "Škoda", "Subaru", "Suzuki", "Tesla", "Toyota", "Volvo", "VW", "Alfa Romeo", "Cupra", "Lexus"]
_CODES = ["A01", "B12", "C3X", "D44", "E50", "F6", "G7Z", "H80", "J9", "K10"]
_EXTRAS = ["Sitzheizung", "Navigationssystem", "Anhängerkupplung", "Panoramadach", "Rückfahrkamera", "Tempomat"]
_TRAITS = ["Unfallfrei", "Nichtraucher", "Garagenfahrzeug", "Unfallwagen", "Erstbesitz"]
_SEEDED = 0  # how many groups the run has seeded


def _catalogue(db, rng: random.Random) -> list[uuid.UUID]:
    """30 brands × 12 model groups × 10 variants, inserted once per run."""

    from sqlalchemy import insert

    from app.core.base import utcnow
    from app.core.uuid7 import uuid7
    from app.vehicle.models.catalogue import Brand, ModelGroup, ModelVariant

    now = utcnow()
    brands: list[dict] = []
    groups: list[dict] = []
    variants: list[dict] = []
    for name in _BRANDS:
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

    now = utcnow()
    offset = _SEEDED * 10_000_000
    _SEEDED += 1
    with session_factory() as db:
        # The migration records the fill on an empty register; the schema may also come without it.
        if db.query(GroupVehicleFill).first() is None:
            db.add(GroupVehicleFill(completed_at=now, rows_added=0))
        variants = _catalogue(db, rng)
        vehicles: list[dict] = []
        readings: list[dict] = []
        plates: list[dict] = []
        other_group = uuid.uuid4()

        def flush() -> None:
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


VEHICLE_GRID = Grid(
    path="/v1/vehicle-mdm/search", registry=_registry, seed=_seed_vehicles, items=200_000, other_tenants=1,
    tables=(
        "vehicle_mdm", "vehicle_group_vehicle", "vehicle_odometer_reading", "vehicle_plate", "vehicle_model_variant", "vehicle_model_group",
        "vehicle_brand",
    ),
    role="sales", items_path=("filtered", "items"), scoped_by_group=True,
)


if __name__ == "__main__":
    sys.exit(main(VEHICLE_GRID, __doc__ or ""))
