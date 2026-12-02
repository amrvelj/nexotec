"""A car before its VIN at the workshop (KAN-862; ADR-242, ruling 185).

Such a car has no vehicle-mdm record and no entry in the plate register: the order and its stay
name the configuration in mode `record` the configurator's «find the car» step made, and the
plate is the one that configuration holds — the workshop's own data as a host, read through
`vehicle.public.get_configuration_labels` in the row's own Betrieb, never through the plate
register (so without ADR-085's audited read). Aftersales works with the plate (Anto, 2026-12-02):
the car's name leads with it, the phone shows and finds it, and the desk finds the car already in
the house by it.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.aftersales.models.service_order import ServiceOrder, ServiceOrderState
from app.aftersales.models.service_stay import ServiceOrderStay, ServiceStay
from app.vehicle.public import get_configuration_labels


def normalised_plate(plate: str) -> str:
    """Spaces and case ignored: «zh 862 001» is «ZH862001»."""

    return "".join(plate.split()).upper()


def configuration_plates(
    db: Session, *, tenant_id: uuid.UUID, configuration_ids: Iterable[uuid.UUID | None]
) -> dict[uuid.UUID, str]:
    """The plate each car before its VIN is known by — its configuration's, in this Betrieb."""

    wanted = {configuration_id: tenant_id for configuration_id in configuration_ids if configuration_id is not None}
    return {
        configuration_id: label.licence_plate
        for configuration_id, label in get_configuration_labels(db, wanted).items()
        if label.licence_plate
    }


@dataclass(frozen=True)
class CarInHouse:
    configuration_id: uuid.UUID
    vehicle_label: str
    plate: str
    stay_id: uuid.UUID
    arrived_at: dt.datetime
    orders: list[tuple[uuid.UUID, str, ServiceOrderState]]


def cars_in_house_by_plate(db: Session, *, tenant_id: uuid.UUID, plate: str) -> list[CarInHouse]:
    """The cars without their VIN in the house at this Betrieb (a running stay) whose plate is
    exactly `plate`, spaces and case ignored: D2 offers such a car instead of identifying it again,
    so a second order joins its stay (one running stay per car and Betrieb). Exact only — a part
    of a plate finds nothing; an empty plate finds nothing."""

    wanted = normalised_plate(plate)
    if not wanted:
        return []
    stays = list(
        db.scalars(
            select(ServiceStay)
            .where(
                ServiceStay.tenant_id == tenant_id,
                ServiceStay.departed_at.is_(None),
                ServiceStay.vehicle_id.is_(None),
                ServiceStay.vehicle_configuration_id.is_not(None),
            )
            .order_by(ServiceStay.arrived_at)
        )
    )
    plates = configuration_plates(db, tenant_id=tenant_id, configuration_ids=[s.vehicle_configuration_id for s in stays])
    matching = [
        s for s in stays
        if s.vehicle_configuration_id in plates and normalised_plate(plates[s.vehicle_configuration_id]) == wanted
    ]
    if not matching:
        return []
    orders: dict[uuid.UUID, list[tuple[uuid.UUID, str, ServiceOrderState]]] = {}
    for stay_id, order_id, order_number, state in db.execute(
        select(ServiceOrderStay.stay_id, ServiceOrder.id, ServiceOrder.order_number, ServiceOrder.state)
        .join(ServiceOrder, ServiceOrder.id == ServiceOrderStay.service_order_id)
        .where(ServiceOrderStay.stay_id.in_([s.id for s in matching]))
        .order_by(ServiceOrder.order_number)
    ):
        orders.setdefault(stay_id, []).append((order_id, order_number, state))
    return [
        CarInHouse(
            configuration_id=s.vehicle_configuration_id,  # type: ignore[arg-type]
            vehicle_label=s.vehicle_label,
            plate=plates[s.vehicle_configuration_id],  # type: ignore[index]
            stay_id=s.id,
            arrived_at=s.arrived_at,
            orders=orders.get(s.id, []),
        )
        for s in matching
    ]
