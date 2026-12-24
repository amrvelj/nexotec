"""KAN-1321 (UIR-02 follow-up; Anto, 22.12.2026, KAN-1205): the three technical facts the Stock
list shows for each car — «Treibstoff», «Getriebe» and «PS» — as Vehicle holds them, handed out as
plain values (rule 3: `vehicle.public` is the one door; rule 2: Stock never queries these tables).

Where a fact comes from:

- **The configuration** the stock item names, when it has one: the car's specification as it was
  configured (every car a user adds enters through the configurator, FR-C-13; a pipeline car has
  no vehicle record at all, ADR-116).
- **Else the vehicle record's catalogue variant**: an older item without a configuration that
  was bought (and so has a record), read from the variant the record is matched to. An
  unmatched record has none of the three.

«PS» is the power of the whole car — the system power where the car has one, else the engine's
(Anto, 24.12.2026, KAN-1321 option 1): a plug-in hybrid with a 150 PS engine and a 204 PS system
shows 204, so it is never advertised below its power. One number, so the list sorts and filters
by it.

The fuel and the gearbox are the canonical reference codes (`reference_value.value_code` of the
lists `fuel_type` and `transmission`, ADR-044), never a provider's raw code; the screen labels
them in the user's language."""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.vehicle.models.catalogue import ModelVariant
from app.vehicle.models.configuration import VehicleConfiguration
from app.vehicle.models.vehicle_mdm import VehicleMdm

_BATCH = 1000


@dataclass(frozen=True)
class CarListFacts:
    """A car's «Treibstoff» and «Getriebe» (canonical codes) and its «PS» (system, else engine)."""

    fuel_type: str | None
    transmission: str | None
    power_ps: int | None


@dataclass(frozen=True)
class StockListFacts:
    """The facts of the configurations and of the vehicle records asked, each by its id; an id
    naming nothing (another Betrieb's configuration, a missing record) is absent."""

    by_configuration: dict[uuid.UUID, CarListFacts]
    by_vehicle: dict[uuid.UUID, CarListFacts]


def _batches(ids: Iterable[uuid.UUID]) -> Iterable[list[uuid.UUID]]:
    unique = list(dict.fromkeys(ids))
    for start in range(0, len(unique), _BATCH):
        yield unique[start : start + _BATCH]


def stock_list_facts(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    configuration_ids: Iterable[uuid.UUID],
    vehicle_ids: Iterable[uuid.UUID],
) -> StockListFacts:
    """One query per thousand configurations (only the caller's Betrieb's, rule 7) and one per
    thousand vehicle records (the variant they are matched to; master data is global, ADR-013)."""

    power = func.coalesce(VehicleConfiguration.total_ps, VehicleConfiguration.ps)
    by_configuration: dict[uuid.UUID, CarListFacts] = {}
    for batch in _batches(configuration_ids):
        rows = db.execute(
            select(
                VehicleConfiguration.id,
                VehicleConfiguration.fuel_type,
                VehicleConfiguration.transmission,
                power,
            ).where(VehicleConfiguration.tenant_id == tenant_id, VehicleConfiguration.id.in_(batch))
        ).all()
        by_configuration.update({row[0]: CarListFacts(row[1], row[2], row[3]) for row in rows})

    variant_power = func.coalesce(ModelVariant.total_ps, ModelVariant.ps)
    by_vehicle: dict[uuid.UUID, CarListFacts] = {}
    for batch in _batches(vehicle_ids):
        rows = db.execute(
            select(VehicleMdm.id, ModelVariant.fuel_type, ModelVariant.transmission, variant_power)
            .join(ModelVariant, ModelVariant.id == VehicleMdm.catalogue_variant_id)
            .where(VehicleMdm.id.in_(batch))
        ).all()
        by_vehicle.update({row[0]: CarListFacts(row[1], row[2], row[3]) for row in rows})
    return StockListFacts(by_configuration=by_configuration, by_vehicle=by_vehicle)
