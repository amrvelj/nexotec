"""KAN-1329: what an offer or a Kaufvertrag says about a stock car (which car it is, its mileage,
colour and chosen options), for Sales to freeze with the deal (ADR-041).

Stock's own value first (what this Betrieb recorded about the car it holds), then what Vehicle holds
(`vehicle.public.document_car_facts`). A pipeline car taken in trade has no `vin` of its own yet;
the VIN its contract named (`trade_in_vin`, KAN-536) says which car it is until the purchase.

Plain values, a read; nothing private to the Betrieb (no price, no note) is among them."""

import dataclasses
import uuid

from sqlalchemy.orm import Session

from app.inventory.services.pricing import list_options
from app.inventory.services.stock_item import get_stock_item_or_404
from app.vehicle.public import CarEquipment, DocumentCarFacts, document_car_facts


def _named(equipment: CarEquipment) -> str:
    """What makes two entries the same option: the provider's code, else the text."""

    return equipment.code or equipment.label.casefold()


def get_stock_item_document_facts(
    db: Session, *, tenant_id: uuid.UUID, stock_item_id: uuid.UUID
) -> DocumentCarFacts:
    """404 for another Betrieb's stock item (rule 7)."""

    item = get_stock_item_or_404(db, tenant_id, stock_item_id)
    held = document_car_facts(
        db, tenant_id=tenant_id, configuration_id=item.configuration_id, vehicle_id=item.vehicle_id
    )
    # The options the car is priced with, then those only its configuration names. The
    # configuration's entry is taken where both do: it carries the four languages.
    configured = {_named(entry): entry for entry in held.equipment}
    # In the order they were entered: ids are time-ordered (UUIDv7).
    options = sorted(list_options(db, tenant_id=tenant_id, stock_item_id=item.id), key=lambda option: option.id)
    priced = [CarEquipment(code=option.code, label=option.label) for option in options]
    equipment = {_named(entry): configured.get(_named(entry), entry) for entry in priced} | configured
    return dataclasses.replace(
        held,
        vin=item.vin or held.vin or item.trade_in_vin,
        first_registration_date=item.first_registration_date or held.first_registration_date,
        odometer_km=item.odometer_km if item.odometer_km is not None else held.odometer_km,
        exterior_colour=item.exterior_colour or held.exterior_colour,
        equipment=tuple(equipment.values()),
    )
