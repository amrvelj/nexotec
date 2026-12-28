"""KAN-569: a valuation made without a configuration, attached to a deal
that has no trade-in car yet («Offerte aus dieser Bewertung erstellen»),
brings its car with it.

Before, `_attach` copied a car only from the valuation's configuration: such
a valuation gave the offer its value (the payable dropped by it) but no VIN
and no label, so `priced_deal.has_trade_in` was false, the workspace's
trade-in container said nothing, and confirming the contract took no car
into the pipeline. Now the valuation's stored VIN, the record it linked
(KAN-189) and its «Make Model Trim» become the trade-in, as a VIN trade-in
(`set_trade_in`) makes them. On Postgres.
"""

import uuid
from decimal import Decimal

import pytest

from app.core.auth import AccessRole, create_access_token
from app.core.errors import ConflictError, UnprocessableEntityError
from app.core.outbox_model import OutboxMessage
from app.inventory.models.stock_item import StockItemCondition
from app.inventory.schemas.stock_item import StockItemCreate
from app.sales.models.contract import SalesContract
from app.sales.models.offer import SalesOffer
from app.sales.schemas.offer import OfferUpdate
from app.sales.services.contract import create_contract
from app.sales.services.offer import create_offer, update_offer
from app.sales.services.priced_deal import has_trade_in
from app.sales.services.trade_in import attach_trade_in_valuation, set_trade_in
from app.valuation.schemas.valuation import ValuationCreate
from app.valuation.services.valuation import create_valuation, list_valid_valuations_for_vin
from tests.sales.test_sales_lifecycle_reservation import _contact, _dealership
from tests.sales.test_sales_trade_in_valuation_use import _confirm
from tests.stock_support import create_in_stock_item

VIN = "WVWZZZ1KZAW569001"


def _valuation(db_session, tenant_id, group_id, *, vin: str | None = VIN, named: bool = True):
    """A valuation of the trade-in car. `vin=None` or `named=False` stand for
    a row written before KAN-574 (Anto, 2026-11-07) made VIN, make and model
    required: the valuation is created named, then the row is set as such an
    older row stands."""

    valuation = create_valuation(
        db_session, tenant_id=tenant_id, group_id=group_id,
        data=ValuationCreate(
            vin=VIN, vehicle_make="VW", vehicle_model="Golf", vehicle_trim="1.5 TSI Life", source="manual",
            final_offer=Decimal("12000.00"),
        ),
        actor_id=uuid.uuid4(),
    )
    if vin != VIN or not named:
        valuation.vehicle_vin = vin
        if vin is None:
            valuation.vehicle_id = None
        if not named:
            valuation.vehicle_make = valuation.vehicle_model = valuation.vehicle_trim = None
        db_session.commit()
    return valuation


def test_a_valuation_without_a_configuration_brings_its_car_to_a_deal_without_one(db_session):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    valuation = _valuation(db_session, dealership.id, group_id)
    assert valuation.configuration_id is None
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())

    offer = attach_trade_in_valuation(db_session, deal=offer, valuation_id=valuation.id, actor_id=uuid.uuid4())

    assert offer.trade_in_valuation_id == valuation.id
    assert offer.trade_in_vin == VIN
    assert offer.trade_in_vehicle_id is None  # no record in the register for this VIN
    assert offer.trade_in_label == "VW Golf 1.5 TSI Life"
    assert offer.trade_in_value == Decimal("12000.00")
    assert has_trade_in(offer)


def test_a_valuation_of_another_car_is_refused_on_a_deal_that_names_its_trade_in_car(db_session):
    """KAN-1786 (rewrites `test_a_deal_that_already_names_its_trade_in_car_keeps_it`): the deal keeps
    its car, so attaching a valuation of another car (another VIN, no common record) would have
    lowered the price by the value of a car nobody hands over. Refused with a reason of its own,
    nothing written."""

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())
    offer = set_trade_in(
        db_session, deal=offer, group_id=group_id, vin="TMBJJ7NE0L0569002", plate=None, canton=None,
        vehicle_label="Skoda Octavia Combi", contact_id=None, actor_id=uuid.uuid4(),
    )
    version = offer.version
    valuation = _valuation(db_session, dealership.id, group_id)

    with pytest.raises(ConflictError) as refused:
        attach_trade_in_valuation(db_session, deal=offer, valuation_id=valuation.id, actor_id=uuid.uuid4())

    assert refused.value.details == {"reason": "trade_in_valuation_other_car", "valuationId": str(valuation.id)}
    db_session.rollback()
    db_session.refresh(offer)
    assert offer.trade_in_vin == "TMBJJ7NE0L0569002"
    assert offer.trade_in_label == "Skoda Octavia Combi"
    assert offer.trade_in_valuation_id is None and offer.trade_in_value is None
    assert offer.version == version


def test_a_valuation_of_the_same_car_is_attached_to_a_deal_that_names_it(db_session):
    """KAN-1786: the same car — its VIN in another spelling — is attached as before: the deal keeps
    its own name for the car and takes the valuation's figure."""

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())
    offer = set_trade_in(
        db_session, deal=offer, group_id=group_id, vin=VIN, plate=None, canton=None,
        vehicle_label="Golf des Kunden", contact_id=None, actor_id=uuid.uuid4(),
    )
    valuation = _valuation(db_session, dealership.id, group_id)
    valuation.vehicle_vin = VIN.lower()  # a row written before KAN-331's one spelling
    db_session.commit()

    offer = attach_trade_in_valuation(db_session, deal=offer, valuation_id=valuation.id, actor_id=uuid.uuid4())

    assert offer.trade_in_valuation_id == valuation.id
    assert offer.trade_in_vin == VIN
    assert offer.trade_in_label == "Golf des Kunden"
    assert offer.trade_in_value == Decimal("12000.00")


def test_an_older_valuation_without_a_vin_is_refused_as_a_trade_in(db_session):
    """KAN-574 (Anto, 2026-11-07, option A): a trade-in is a car. A valuation
    written before VIN became required, attached to a deal naming no car,
    would lower the price with nothing to take in — refused, nothing written."""

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    valuation = _valuation(db_session, dealership.id, group_id, vin=None)
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())
    version = offer.version

    with pytest.raises(UnprocessableEntityError) as refused:
        attach_trade_in_valuation(db_session, deal=offer, valuation_id=valuation.id, actor_id=uuid.uuid4())

    assert refused.value.details == {"reason": "trade_in_valuation_names_no_car", "valuationId": str(valuation.id)}
    db_session.rollback()
    db_session.refresh(offer)
    assert offer.trade_in_valuation_id is None and offer.trade_in_value is None
    assert offer.version == version


def test_an_older_valuation_without_a_vin_is_refused_even_where_the_deal_names_its_car(db_session):
    """KAN-574 (Anto, 2026-11-07, option A): older valuations without a VIN
    are refused as trade-ins — also on a deal that already names its car (a
    VIN trade-in), which keeps its car and gets no value from it."""

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())
    offer = set_trade_in(
        db_session, deal=offer, group_id=group_id, vin="TMBJJ7NE0L0574001", plate=None, canton=None,
        vehicle_label="Skoda Octavia Combi", contact_id=None, actor_id=uuid.uuid4(),
    )
    valuation = _valuation(db_session, dealership.id, group_id, vin=None)

    with pytest.raises(UnprocessableEntityError) as refused:
        attach_trade_in_valuation(db_session, deal=offer, valuation_id=valuation.id, actor_id=uuid.uuid4())

    assert refused.value.details["reason"] == "trade_in_valuation_names_no_car"
    db_session.rollback()
    db_session.refresh(offer)
    assert offer.trade_in_vin == "TMBJJ7NE0L0574001"
    assert offer.trade_in_valuation_id is None and offer.trade_in_value is None


def test_an_older_valuation_with_a_configuration_but_no_vin_is_refused(db_session):
    """The configuration does not save it: the ruling refuses older
    valuations without a VIN as trade-ins, configured or not."""

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    valuation = _valuation(db_session, dealership.id, group_id, vin=None)
    valuation.configuration_id = uuid.uuid4()  # the row as an older configured one stands
    db_session.commit()
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())

    with pytest.raises(UnprocessableEntityError) as refused:
        attach_trade_in_valuation(db_session, deal=offer, valuation_id=valuation.id, actor_id=uuid.uuid4())

    assert refused.value.details["reason"] == "trade_in_valuation_names_no_car"
    db_session.rollback()
    db_session.refresh(offer)
    assert offer.trade_in_valuation_id is None and offer.trade_in_value is None


def test_its_contract_takes_the_car_into_the_pipeline_on_confirmation(db_session, engine):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    valuation = _valuation(db_session, dealership.id, group_id)
    item = create_in_stock_item(
        db_session, tenant_id=dealership.id,
        data=StockItemCreate(vehicle_label="Skoda Octavia 2.0 TDI", condition=StockItemCondition.USED, vin="TMBJJ7NE0L0569003"),
    )
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())
    offer = attach_trade_in_valuation(db_session, deal=offer, valuation_id=valuation.id, actor_id=uuid.uuid4())
    offer = update_offer(
        db_session, offer=offer, group_id=group_id,
        data=OfferUpdate(
            contact_id=_contact(db_session, group_id).id, vehicle_source="stock", stock_item_id=item.id,
            vehicle_label=item.vehicle_label,
        ),
        actor_id=uuid.uuid4(),
    )
    contract = create_contract(db_session, tenant_id=dealership.id, offer=offer, actor_id=uuid.uuid4())

    _confirm(db_session, engine, contract, group_id)

    message = db_session.query(OutboxMessage).filter_by(
        aggregate_id=contract.id, event_type="sales.contract.confirmed"
    ).one()
    assert message.payload["tradeIn"]["vehicleLabel"] == "VW Golf 1.5 TSI Life"
    assert message.payload["tradeIn"]["valuationId"] == str(valuation.id)


def test_a_valuation_with_a_vin_but_no_make_or_model_is_named_by_its_vin(db_session, engine):
    """The label is never empty: the confirmation publishes it and Stock's
    consumer names the pipeline item by it (`StockItemCreate.vehicle_label`
    is required) — an empty one would dead-letter the confirmation."""

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    valuation = _valuation(db_session, dealership.id, group_id, named=False)
    item = create_in_stock_item(
        db_session, tenant_id=dealership.id,
        data=StockItemCreate(vehicle_label="Skoda Octavia 2.0 TDI", condition=StockItemCondition.USED, vin="TMBJJ7NE0L0569004"),
    )
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())
    offer = attach_trade_in_valuation(db_session, deal=offer, valuation_id=valuation.id, actor_id=uuid.uuid4())
    assert offer.trade_in_label == VIN
    offer = update_offer(
        db_session, offer=offer, group_id=group_id,
        data=OfferUpdate(
            contact_id=_contact(db_session, group_id).id, vehicle_source="stock", stock_item_id=item.id,
            vehicle_label=item.vehicle_label,
        ),
        actor_id=uuid.uuid4(),
    )
    contract = create_contract(db_session, tenant_id=dealership.id, offer=offer, actor_id=uuid.uuid4())

    _confirm(db_session, engine, contract, group_id)

    message = db_session.query(OutboxMessage).filter_by(
        aggregate_id=contract.id, event_type="sales.contract.confirmed"
    ).one()
    assert message.payload["tradeIn"]["vehicleLabel"] == VIN


def test_a_chassis_number_stored_on_a_valuation_without_a_configuration_is_refused_as_a_trade_in(db_session):
    """KAN-746 (Anto, option A): a trade-in takes a pre-1981 chassis number
    only with the configuration that carries it — this valuation has none, so
    Stock could not buy the car; refused with its own reason. The configured
    case: `tests/cross_context/test_kan746_chassis_number_trade_in.py`."""

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    valuation = _valuation(db_session, dealership.id, group_id, vin="1302412345")
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())

    with pytest.raises(UnprocessableEntityError) as refused:
        attach_trade_in_valuation(db_session, deal=offer, valuation_id=valuation.id, actor_id=uuid.uuid4())

    assert refused.value.details["reason"] == "trade_in_chassis_number_requires_configuration"


# --- over HTTP: both attach routes answer the refusal (KAN-574) ---------------


def _headers(tenant_id, group_id, version: int) -> dict[str, str]:
    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=tenant_id, group_id=group_id, roles=frozenset({AccessRole.SALES}),
    )
    return {"Authorization": f"Bearer {token}", "If-Match": str(version)}


def _assert_refused(response, valuation) -> None:
    assert response.status_code == 422, response.text
    assert response.json()["error"]["details"] == {
        "reason": "trade_in_valuation_names_no_car", "valuationId": str(valuation.id),
    }


def test_the_offer_route_refuses_a_valuation_that_names_no_car(client, db_session):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    valuation = _valuation(db_session, dealership.id, group_id, vin=None)
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())

    response = client.post(
        f"/v1/sales/offers/{offer.id}/trade-in/valuation", json={"valuationId": str(valuation.id)},
        headers=_headers(dealership.id, group_id, offer.version),
    )

    _assert_refused(response, valuation)
    db_session.expire_all()
    assert db_session.get(SalesOffer, offer.id).trade_in_valuation_id is None


def test_the_contract_route_refuses_a_valuation_that_names_no_car(client, db_session):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    valuation = _valuation(db_session, dealership.id, group_id, vin=None)
    item = create_in_stock_item(
        db_session, tenant_id=dealership.id,
        data=StockItemCreate(vehicle_label="Skoda Octavia 2.0 TDI", condition=StockItemCondition.USED, vin="TMBJJ7NE0L0574005"),
    )
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())
    offer = update_offer(
        db_session, offer=offer, group_id=group_id,
        data=OfferUpdate(
            contact_id=_contact(db_session, group_id).id, vehicle_source="stock", stock_item_id=item.id,
            vehicle_label=item.vehicle_label,
        ),
        actor_id=uuid.uuid4(),
    )
    contract = create_contract(db_session, tenant_id=dealership.id, offer=offer, actor_id=uuid.uuid4())

    response = client.post(
        f"/v1/sales/contracts/{contract.id}/trade-in/valuation", json={"valuationId": str(valuation.id)},
        headers=_headers(dealership.id, group_id, contract.version),
    )

    _assert_refused(response, valuation)
    db_session.expire_all()
    assert db_session.get(SalesContract, contract.id).trade_in_valuation_id is None


def test_a_valuation_vin_stored_unnormalised_still_brings_its_car(db_session):
    """A valuation VIN stored before KAN-331 normalised it may still be lower
    case: the attach judges and stores it normalised, never refusing it as
    naming no car."""

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    valuation = _valuation(db_session, dealership.id, group_id, vin=VIN.lower())
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())

    offer = attach_trade_in_valuation(db_session, deal=offer, valuation_id=valuation.id, actor_id=uuid.uuid4())

    assert offer.trade_in_vin == VIN
    assert has_trade_in(offer)


def test_auto_attach_falls_back_to_the_vin_when_the_record_has_only_valuations_without_one(db_session):
    """KAN-584: `set_trade_in` (FR-S-08) filtered its candidates for a VIN
    only *after* choosing between the record lookup and the VIN lookup. A car
    in the register whose only linked valuation is an older one without a VIN
    (refused as a trade-in since KAN-574) made the record lookup non-empty, so
    the VIN lookup never ran and nothing was attached — although a valid
    valuation carrying the car's VIN, made before the car entered the register
    (it links no record), was there. Each lookup is now filtered before the
    fallback."""

    from app.vehicle.services import vehicle_mdm as vehicle_mdm_service

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    # Made while the car was not in the register: it carries the VIN, links no record.
    by_vin = _valuation(db_session, dealership.id, group_id)
    assert by_vin.vehicle_id is None
    record = vehicle_mdm_service.create_vehicle_mdm(db_session, vin=VIN, catalogue_variant_id=None)
    # An older valuation linked to the record, as a row from before KAN-574 stands: no VIN.
    without_vin = _valuation(db_session, dealership.id, group_id)
    assert without_vin.vehicle_id == record.id
    without_vin.vehicle_vin = None
    db_session.commit()

    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())
    offer = set_trade_in(
        db_session, deal=offer, group_id=group_id, vin=VIN, plate=None, canton=None,
        vehicle_label="VW Golf", contact_id=None, actor_id=uuid.uuid4(),
    )

    assert offer.trade_in_vehicle_id == record.id
    assert offer.trade_in_valuation_id == by_vin.id
    assert offer.trade_in_value == Decimal("12000.00")


def test_auto_attach_still_prefers_the_records_own_valuation_with_a_vin(db_session):
    """KAN-584 keeps FR-S-08's order: a valuation linked to the record and
    carrying a VIN wins over a NEWER VIN-only one (made beside a configuration
    without a VIN, KAN-449 A, so it links no record). The VIN lookup, newest
    first, would pick the VIN-only one: only record-first picks the linked."""

    from app.vehicle.services import vehicle_mdm as vehicle_mdm_service

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    record = vehicle_mdm_service.create_vehicle_mdm(db_session, vin=VIN, catalogue_variant_id=None)
    linked = _valuation(db_session, dealership.id, group_id)
    assert linked.vehicle_id == record.id
    vin_only = _valuation(db_session, dealership.id, group_id)
    vin_only.vehicle_id = None
    db_session.commit()
    assert list_valid_valuations_for_vin(db_session, tenant_id=dealership.id, vin=VIN)[0].id == vin_only.id

    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())
    offer = set_trade_in(
        db_session, deal=offer, group_id=group_id, vin=VIN, plate=None, canton=None,
        vehicle_label="VW Golf", contact_id=None, actor_id=uuid.uuid4(),
    )

    assert offer.trade_in_valuation_id == linked.id
