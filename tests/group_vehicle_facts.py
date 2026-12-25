"""Every fact that brings a car into a dealer group's list «Fahrzeuge» (KAN-1339), from its real
producer: for the consumers' tests, the redelivery test and the fill's."""

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy.orm import Session

from app.platform.organisation.models.dealership import Dealership
from app.vehicle.services.vehicle_mdm import create_vehicle_mdm
from tests.vin_support import unique_vin


@dataclass(frozen=True)
class Fact:
    event_type: str
    aggregate_id: uuid.UUID
    vehicle_id: uuid.UUID


def _record(db: Session):
    return create_vehicle_mdm(db, vin=unique_vin(), catalogue_variant_id=None)


def _bought_into_stock(db: Session, garage: Dealership) -> Fact:
    from tests.vehicle.test_vehicle_stock_holding import _bought

    item = _bought(db, garage.id, vin=unique_vin())
    return Fact("inventory.pipeline_vehicle.vin_assigned", item.id, item.vehicle_id)


def _workshop_order(db: Session, garage: Dealership) -> Fact:
    from app.aftersales.services.service_order import create_order
    from app.platform.organisation.models.dealership import Location
    from tests.sales.test_sales_lifecycle_reservation import _contact

    car = _record(db)
    location = Location(tenant_id=garage.id, name="Werkstatt")
    db.add(location)
    db.commit()
    order = create_order(
        db, tenant_id=garage.id, group_id=garage.dealer_group_id, actor_id=uuid.uuid4(), location_id=location.id,
        contact_id=_contact(db, garage.dealer_group_id).id, invoice_recipient_contact_id=None,
        driver_contact_id=None, vehicle_id=car.id, vehicle_configuration_id=None,
    )
    return Fact("aftersales.service_order.created", order.id, car.id)


def _workshop_order_given_its_vin(db: Session, garage: Dealership) -> Fact:
    from app.aftersales.models.service_order import ServiceOrder
    from app.aftersales.services import vin_arrival
    from tests.cross_context.test_consumer_redelivery_idempotency import _service_order_takes

    _configuration_id, order_id = _service_order_takes(db, garage)
    order = db.get(ServiceOrder, order_id)
    order = vin_arrival.enter_vin(
        db, tenant_id=garage.id, group_id=garage.dealer_group_id, order_id=order.id,
        expected_version=order.version, vin=unique_vin(), actor_id=uuid.uuid4(),
    )
    return Fact("aftersales.service_order.vehicle_identified", order.id, order.vehicle_id)


def _valuation(db: Session, garage: Dealership) -> Fact:
    from app.valuation.models.valuation import ValuationSource
    from app.valuation.schemas.valuation import ValuationCreate
    from app.valuation.services.valuation import create_valuation

    car = _record(db)
    valuation = create_valuation(
        db, tenant_id=garage.id, group_id=garage.dealer_group_id, actor_id=uuid.uuid4(),
        data=ValuationCreate(
            vehicle_make="VW", vehicle_model="Golf", vin=car.vin, source=ValuationSource.MANUAL,
            final_offer=Decimal(9000),
        ),
    )
    return Fact("valuation.created", valuation.id, car.id)


def _trade_in(event_type: str) -> Callable[[Session, Dealership], Fact]:
    def produce(db: Session, garage: Dealership) -> Fact:
        from app.sales.services.contract import create_contract
        from app.sales.services.offer import create_offer
        from app.sales.services.trade_in import set_trade_in

        car = _record(db)
        create = create_offer if event_type.startswith("sales.offer.") else create_contract
        extra = {} if create is create_offer else {"offer": None}
        deal = create(db, tenant_id=garage.id, actor_id=uuid.uuid4(), **extra)
        set_trade_in(
            db, deal=deal, group_id=garage.dealer_group_id, vin=car.vin, plate=None, canton=None,
            vehicle_label="VW Golf", contact_id=None, actor_id=uuid.uuid4(),
        )
        return Fact(event_type, deal.id, car.id)

    return produce


def _linked_to_a_contact(db: Session, garage: Dealership) -> Fact:
    from app.contact.models.vehicle_party import VehiclePartyRole
    from app.contact.services.vehicle_party import allocate_vehicle_party
    from tests.sales.test_sales_lifecycle_reservation import _contact

    car = _record(db)
    contact = _contact(db, garage.dealer_group_id)
    allocate_vehicle_party(
        db, vehicle_id=car.id, contact_id=contact.id, role=VehiclePartyRole.OWNER,
        group_id=garage.dealer_group_id, actor_id=uuid.uuid4(), acting_dealership_id=garage.id,
    )
    db.commit()
    return Fact("contact.vehicle_party.linked", contact.id, car.id)


PRODUCERS: dict[str, Callable[[Session, Dealership], Fact]] = {
    "inventory.pipeline_vehicle.vin_assigned": _bought_into_stock,
    "aftersales.service_order.created": _workshop_order,
    "aftersales.service_order.vehicle_identified": _workshop_order_given_its_vin,
    "valuation.created": _valuation,
    "sales.offer.trade_in_vehicle_linked": _trade_in("sales.offer.trade_in_vehicle_linked"),
    "sales.contract.trade_in_vehicle_linked": _trade_in("sales.contract.trade_in_vehicle_linked"),
    "contact.vehicle_party.linked": _linked_to_a_contact,
}
