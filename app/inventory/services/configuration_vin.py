"""KAN-1558 (Anto's ruling 5 on KAN-1263; ADR-NEW-1558) — a VIN typed on the configuration a stock car
holds is refused when another car the Betrieb holds is that one.

The configuration is Vehicle's and so is its PATCH; which cars are in stock is Stock's (ADR-131: Vehicle
sits below Stock and names it nowhere). The composition root (`app/configuration_host_registry.py`) hands
this judgement to Vehicle, whose PATCH asks it before it writes (`vehicle/services/record_writer_fence.py`,
the door KAN-916 and KAN-955 use). It writes nothing, so there is nothing to compensate (ADR-047)."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.inventory.models.stock_item import StockItem, not_deleted
from app.inventory.services.stock_holding import refuse_car_already_held
from app.inventory.services.stock_item import _lock_configuration


def refuse_configuration_vin_of_a_held_car(
    db: Session, *, tenant_id: uuid.UUID, configuration_id: uuid.UUID, vin: str
) -> None:
    """409 `vin_already_in_stock`, naming the holder, when `vin` is about to be written on a configuration
    a car in this Betrieb's stock (pipeline included) holds and another one there is already that car: by
    its item's VIN, its record or its configuration. Says nothing about a configuration no such car holds
    (an offer's, a valuation's, a sold or deleted car's) or a chassis number that is no ISO VIN (KAN-535).

    Both locks are the caller's transaction's, the configuration's first, as at the create and
    «Konfiguration zuordnen»: one of them taking this configuration meanwhile either is seen here or reads
    the VIN this caller commits."""

    _lock_configuration(db, tenant_id=tenant_id, configuration_id=configuration_id)
    holder_id = db.scalar(
        select(StockItem.id).where(
            StockItem.tenant_id == tenant_id,
            StockItem.configuration_id == configuration_id,
            StockItem.left_stock_at.is_(None),
            not_deleted(),
        )
    )
    if holder_id is None:
        return
    refuse_car_already_held(
        db, tenant_id=tenant_id, vin=None, configuration_vin=vin, configuration_id=configuration_id, item_id=holder_id
    )
