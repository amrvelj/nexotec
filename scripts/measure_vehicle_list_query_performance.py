"""KAN-461 PR-3, exit criterion 4 for Vehicles: `GET /v1/vehicle-mdm/search`
timed as the Stock grid is (`list_query_measure.py` says how), on `--items`
vehicle records (default 200'000 — ten times a large group's 20'000 cars)
with the catalogue they match (brands, model groups, variants), their
odometer readings and equipment lists. vehicle-mdm is global (ADR-043): the
list reads every live record, so the measured scope is the whole register
and `--other-tenants` defaults to 0. The worked-out columns (make, model,
variant, mileage, the equipment lists' first value) are subqueries.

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
_SEEDED = False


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


def _seed_vehicles(session_factory, _scope: uuid.UUID, count: int, rng: random.Random) -> None:
    """`count` live records: ~70% matched to a variant, ~5% a merged-away
    duplicate beside them, 0–3 odometer readings each, ~50% equipment."""

    global _SEEDED
    from sqlalchemy import insert

    from app.core.base import utcnow
    from app.core.uuid7 import uuid7
    from app.vehicle.models.vehicle_history import OdometerSource, VehicleOdometerReading
    from app.vehicle.models.vehicle_mdm import CatalogueMatchStatus, VehicleIdentifierKind, VehicleMdm, VehicleStatus

    now = utcnow()
    offset = 0 if not _SEEDED else 10_000_000
    _SEEDED = True
    with session_factory() as db:
        variants = _catalogue(db, rng)
        vehicles: list[dict] = []
        readings: list[dict] = []

        def flush() -> None:
            if vehicles:
                db.execute(insert(VehicleMdm), vehicles)
                vehicles.clear()
            if readings:
                db.execute(insert(VehicleOdometerReading), readings)
                readings.clear()
            db.commit()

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
    path="/v1/vehicle-mdm/search", registry=_registry, seed=_seed_vehicles, items=200_000, other_tenants=0,
    tables=("vehicle_mdm", "vehicle_odometer_reading", "vehicle_model_variant", "vehicle_model_group", "vehicle_brand"),
    role="sales", items_path=("filtered", "items"),
)


if __name__ == "__main__":
    sys.exit(main(VEHICLE_GRID, __doc__ or ""))
