"""KAN-1329 (ADR-436): which car a deal is about, frozen in `vehicle_snapshot` beside its price.

An offer and a Kaufvertrag name the car by more than its model (PRD Sales FR-S-15, FR-S-06): VIN,
Stammnummer, first registration, mileage, colour, chosen options. The facts join the snapshot when
the car is frozen, as additive keys; a document prints from the snapshot, never from live data.

Until the deal is signed, `bring_car_facts_up_to_date` completes the snapshot when a document is
generated and at signing:

- **VIN, Stammnummer and first registration follow the car.** They say which car it is and are no
  commercial data: Stock states no change of them (ADR-115's fields do not include them), so without
  this a VIN that arrived after the freeze, or a corrected one, could never reach the paper. They
  follow while the configuration still names the deal's car: a contract can hold a configuration that
  became another car (it refused the change, or was reopened after its offer went on; KAN-955), and it
  never names one car with the VIN of another.
- **Mileage, colour and options stay as frozen.** A change of theirs is the seller's to take over
  with «Aktualisieren» (ADR-115). They are only added to a snapshot frozen before KAN-1329, which
  has no such key, and only while the car is unchanged since: no change flagged or ignored, the
  configuration at its frozen version. Otherwise the paper would show what the price does not cover.

A value once held is never emptied. No price is read or written here."""

from typing import Any

from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.inventory.public import get_stock_item_document_facts
from app.sales.services.priced_deal import PricedDeal
from app.vehicle.public import DocumentCarFacts, document_car_facts, get_configuration_for_host

# Followed until the deal is signed; every other key is frozen with the car.
IDENTITY_KEYS = ("vin", "stammnummer", "firstRegistrationDate")


def snapshot_car_facts(db: Session, *, deal: PricedDeal) -> dict[str, Any]:
    """The deal's car facts as the snapshot's JSON keys: a stock car's through Stock, a configured
    car's from its configuration. A car described by hand has none."""

    if deal.vehicle_source == "stock" and deal.stock_item_id is not None:
        return _as_keys(get_stock_item_document_facts(db, tenant_id=deal.tenant_id, stock_item_id=deal.stock_item_id))
    if deal.vehicle_source == "manual" and deal.configuration_id is not None:
        return _as_keys(
            document_car_facts(
                db, tenant_id=deal.tenant_id, configuration_id=deal.configuration_id, vehicle_id=None
            )
        )
    return {}


def _as_keys(facts: DocumentCarFacts) -> dict[str, Any]:
    registered = facts.first_registration_date
    return {
        "vin": facts.vin,
        "stammnummer": facts.stammnummer,
        "firstRegistrationDate": registered.isoformat() if registered is not None else None,
        "odometerKm": facts.odometer_km,
        "exteriorColour": facts.exterior_colour,
        "equipment": [
            {"code": entry.code, "label": entry.label, "labels": dict(entry.labels)} for entry in facts.equipment
        ],
    }


def bring_car_facts_up_to_date(db: Session, *, deal: PricedDeal) -> None:
    """Completes an unsigned deal's snapshot (see the module note); the caller holds the deal's row
    lock, decides that the deal is unsigned, and commits. A deal without a snapshot stays without
    one: that is how a contract priced without inputs is known (`contract_completeness`)."""

    snapshot = deal.vehicle_snapshot
    if snapshot is None:
        return
    completed = dict(snapshot)
    try:
        current = snapshot_car_facts(db, deal=deal)
        if _still_the_same_car(db, deal=deal, snapshot=snapshot):
            completed.update({key: current[key] for key in IDENTITY_KEYS if current.get(key) is not None})
        missing = {key: value for key, value in current.items() if key not in completed}
        if missing and _unchanged_since_freeze(db, deal=deal, snapshot=snapshot):
            completed.update(missing)
    except NotFoundError:
        # A dangling id is the nightly reference check's to report; the frozen car prints.
        return
    if completed != snapshot:
        deal.vehicle_snapshot = completed
        db.flush()


def _still_the_same_car(db: Session, *, deal: PricedDeal, snapshot: dict[str, Any]) -> bool:
    """A stock car is always itself. A configuration is while it bears the frozen name, or that name
    completed since («Audi», then «Audi A4»)."""

    if deal.vehicle_source == "stock" or deal.configuration_id is None:
        return True
    configuration = get_configuration_for_host(db, tenant_id=deal.tenant_id, configuration_id=deal.configuration_id)
    return f"{configuration.label} ".startswith(f"{snapshot.get('vehicleLabel')} ")


def _unchanged_since_freeze(db: Session, *, deal: PricedDeal, snapshot: dict[str, Any]) -> bool:
    if deal.vehicle_source == "stock":
        return deal.vehicle_changed_at is None and deal.vehicle_change_dismissed_at is None
    if deal.configuration_id is None:
        return False
    configuration = get_configuration_for_host(db, tenant_id=deal.tenant_id, configuration_id=deal.configuration_id)
    return configuration.version == snapshot.get("configurationVersion")
