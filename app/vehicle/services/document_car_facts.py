"""KAN-1329: what a sales document says about which car it is, as Vehicle holds it, handed out as
plain values (rules 2 and 3: `vehicle.public` is the one door).

Where a fact comes from:

- **VIN, Stammnummer and first registration** from the vehicle record when the car has one (Vehicle
  owns the car's identity, and a correction is made there), else from the configuration.
- **Mileage, exterior colour and the chosen options** from the configuration only. The record's
  last reading may be another garage's and years old, so it is never printed as this car's mileage.
  Series equipment (`is_included`) is no chosen option and is left out (PRD Sales FR-S-06 names the
  options).

An option carries its four provider texts (ADR-044, KAN-595); the document picks its language."""

import dataclasses
import datetime as dt
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.vehicle.models.configuration import VehicleConfiguration
from app.vehicle.models.vehicle_mdm import VehicleMdm
from app.vehicle.services.configuration_host import _texts


@dataclasses.dataclass(frozen=True)
class CarEquipment:
    """One chosen option: its code, its delivered text, and that text per language where the
    provider sent it (empty for one typed by hand: `label` then serves every language)."""

    code: str | None
    label: str
    labels: dict[str, str] = dataclasses.field(default_factory=dict)


@dataclasses.dataclass(frozen=True)
class DocumentCarFacts:
    vin: str | None = None
    stammnummer: str | None = None
    first_registration_date: dt.date | None = None
    odometer_km: int | None = None
    exterior_colour: str | None = None
    equipment: tuple[CarEquipment, ...] = ()


def document_car_facts(
    db: Session, *, tenant_id: uuid.UUID, configuration_id: uuid.UUID | None, vehicle_id: uuid.UUID | None
) -> DocumentCarFacts:
    """The facts of one car by its configuration (the caller's Betrieb's only, rule 7) and its
    vehicle record (master data, global: ADR-013). An id naming nothing contributes nothing."""

    record = db.get(VehicleMdm, vehicle_id) if vehicle_id is not None else None
    configuration = (
        db.scalar(
            select(VehicleConfiguration)
            .options(selectinload(VehicleConfiguration.options))
            .where(VehicleConfiguration.id == configuration_id, VehicleConfiguration.tenant_id == tenant_id)
        )
        if configuration_id is not None
        else None
    )
    identity = [source for source in (record, configuration) if source is not None]
    return DocumentCarFacts(
        vin=next((source.vin for source in identity if source.vin), None),
        stammnummer=next((source.stammnummer for source in identity if source.stammnummer), None),
        first_registration_date=next(
            (source.first_registration_date for source in identity if source.first_registration_date), None
        ),
        odometer_km=configuration.mileage_km if configuration is not None else None,
        exterior_colour=(configuration.exterior_colour or None) if configuration is not None else None,
        equipment=tuple(
            CarEquipment(code=option.option_code, label=option.description, labels=_texts(option))
            for option in sorted(configuration.options, key=lambda o: (o.sequence, o.id))
            if option.selected and not option.is_included
        )
        if configuration is not None
        else (),
    )
