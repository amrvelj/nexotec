"""The workshop's name for a car: its plate first (KAN-942, ADR-NEW-942).

Anto, 2026-12-02: Aftersales works with the plate; 2026-12-24: every car with a record is named
«Kontrollschild · Marke Modell», read from the register. One wording for the order, its stay and
their refreshes:

- a car with its record: the plate current on it in the register of the row's dealer group
  (`vehicle.public.current_plates`), then make and model. The VIN is no part of that name; the order
  keeps it beside the label (`service_order.vehicle_vin`). Without a plate the name is make, model and
  VIN; without make and model (a record not matched to the catalogue) the name the row's
  configuration gave the car before its VIN;
- a car before its VIN: the plate the desk typed on its configuration, then brand, model and type
  (`configuration_car_label`), never from the register.

A name is a stored copy (rule 2). It follows a plate recorded or ended by event
(`aftersales.car_names_on_plate_*`), and everything else, a plate that starts or ends by the calendar
included, by the nightly `aftersales.order_labels`.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.aftersales.models.service_order import ServiceOrder
from app.aftersales.models.service_stay import ServiceStay
from app.core.errors import NotFoundError
from app.platform.public import get_dealership_or_404
from app.vehicle.public import VehicleSummary, current_plates, get_configuration_labels, get_vehicle_summaries

LABEL_CHARS = 200


@dataclass(frozen=True)
class CarName:
    """The name a row shows, and the VIN the order keeps beside it (None before the VIN)."""

    label: str
    vin: str | None


@dataclass(frozen=True)
class RecordedCar:
    """A car with its record as one Betrieb's row names it; `configuration_id` is the configuration
    that identified it before its VIN, when the row has one."""

    tenant_id: uuid.UUID
    vehicle_id: uuid.UUID
    configuration_id: uuid.UUID | None = None


def configuration_car_label(*, plate: str | None, label: str) -> str:
    """A car before its VIN as the order names it: the plate first, then brand, model and type."""

    plate = (plate or "").strip()
    return (f"{plate} · {label}" if plate else label)[:LABEL_CHARS]


def _record_label(summary: VehicleSummary, *, plate: str | None, before_vin: str | None) -> str:
    name = " ".join(part for part in (summary.make, summary.model) if part) or before_vin
    parts = (plate, name or summary.vin) if plate else (name, summary.vin)
    return " · ".join(part for part in parts if part)[:LABEL_CHARS]


def _groups_of(db: Session, tenant_ids: set[uuid.UUID]) -> dict[uuid.UUID, uuid.UUID]:
    """Each Betrieb's dealer group, whose register names its cars. A row of a Betrieb that does not
    exist (reconciliation reports it) keeps a name without a plate."""

    groups: dict[uuid.UUID, uuid.UUID] = {}
    for tenant_id in tenant_ids:
        try:
            groups[tenant_id] = get_dealership_or_404(db, tenant_id).dealer_group_id
        except NotFoundError:
            continue
    return groups


def names_of_recorded_cars(
    db: Session, cars: Iterable[RecordedCar], *, coming_plate: str | None = None
) -> dict[RecordedCar, CarName]:
    """Each car's name in its own Betrieb's group. Batched: one read per fact, the group one
    per Betrieb, the plates one per group. A car whose record names nothing is absent.
    `coming_plate`: the plate the register takes for the car with this very write."""

    wanted = set(cars)
    if not wanted:
        return {}
    summaries = get_vehicle_summaries(db, {car.vehicle_id for car in wanted})
    groups = _groups_of(db, {car.tenant_id for car in wanted})
    vehicles_by_group: dict[uuid.UUID, set[uuid.UUID]] = {}
    for car in wanted:
        if car.tenant_id in groups:
            vehicles_by_group.setdefault(groups[car.tenant_id], set()).add(car.vehicle_id)
    plates = {
        group_id: current_plates(db, group_id=group_id, vehicle_ids=vehicle_ids)
        for group_id, vehicle_ids in vehicles_by_group.items()
    }
    nameless = {
        car.configuration_id: car.tenant_id
        for car in wanted
        if car.configuration_id is not None
        and (summary := summaries.get(car.vehicle_id)) is not None
        and not (summary.make or summary.model)
    }
    before_vin = get_configuration_labels(db, nameless) if nameless else {}
    names: dict[RecordedCar, CarName] = {}
    for car in wanted:
        summary = summaries.get(car.vehicle_id)
        if summary is None:
            continue
        known = before_vin.get(car.configuration_id) if car.configuration_id is not None else None
        registered = plates.get(groups[car.tenant_id], {}).get(car.vehicle_id) if car.tenant_id in groups else None
        plate = coming_plate or registered
        names[car] = CarName(
            label=_record_label(summary, plate=plate, before_vin=known.label if known else None), vin=summary.vin
        )
    return names


def name_of_recorded_car(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    vehicle_id: uuid.UUID,
    configuration_id: uuid.UUID | None = None,
    coming_plate: str | None = None,
) -> CarName | None:
    car = RecordedCar(tenant_id=tenant_id, vehicle_id=vehicle_id, configuration_id=configuration_id)
    return names_of_recorded_cars(db, [car], coming_plate=coming_plate).get(car)


def _recorded(row: ServiceOrder | ServiceStay) -> RecordedCar | None:
    if row.vehicle_id is None:
        return None
    return RecordedCar(
        tenant_id=row.tenant_id, vehicle_id=row.vehicle_id, configuration_id=row.vehicle_configuration_id
    )


def names_of_rows(
    db: Session, rows: Sequence[ServiceOrder | ServiceStay], *, merged_vehicle_ids: Iterable[uuid.UUID] = ()
) -> dict[uuid.UUID, CarName]:
    """The current name of the car each row names, keyed by the row's id; a row whose car names nothing
    (or a merged record: its orders follow the merge) is absent."""

    merged = set(merged_vehicle_ids)
    recorded = {row.id: car for row in rows if (car := _recorded(row)) is not None and car.vehicle_id not in merged}
    names: Mapping[RecordedCar, CarName] = names_of_recorded_cars(db, recorded.values())
    before_vin = get_configuration_labels(
        db,
        {
            row.vehicle_configuration_id: row.tenant_id
            for row in rows
            if row.vehicle_id is None and row.vehicle_configuration_id is not None
        },
    )
    found = {row_id: names[car] for row_id, car in recorded.items() if car in names}
    for row in rows:
        if row.vehicle_id is None and (known := before_vin.get(row.vehicle_configuration_id)) is not None:  # type: ignore[arg-type]
            found[row.id] = CarName(label=configuration_car_label(plate=known.licence_plate, label=known.label), vin=None)
    return found
