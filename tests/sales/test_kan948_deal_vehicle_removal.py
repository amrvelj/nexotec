"""KAN-948 — a draft offer (and a pending contract, through the one edit
path, ADR-083) can take its car off again: `vehicleSource: null` on the
PATCH clears the vehicle fields, the configuration, the price the car
brought, the snapshot frozen for it and its factory-option lines, so the
next car freezes and prices from scratch. Postgres lane.
"""

import uuid
from decimal import Decimal

from sqlalchemy import select

from app.core.auth import AccessRole, create_access_token
from app.sales.models.deal import SalesDeal
from app.sales.models.line_item import LineItemKind, SalesLineItem
from app.sales.schemas.contract import ContractUpdate
from app.sales.schemas.offer import OfferUpdate
from app.sales.services.contract import create_contract, update_contract
from app.sales.services.offer import create_offer, update_offer
from app.sales.services.priced_deal import compute_containers
from tests.sales.test_sales_offer_refinements import _make_dealership, _offer_with_vehicle, _stock_item


def _factory_lines(db_session, *, offer_id=None, contract_id=None) -> list[SalesLineItem]:
    clause = SalesLineItem.offer_id == offer_id if offer_id else SalesLineItem.contract_id == contract_id
    return list(db_session.scalars(select(SalesLineItem).where(clause, SalesLineItem.kind == LineItemKind.FACTORY_OPTION)))


def test_removing_the_stock_car_clears_the_car_its_snapshot_lines_and_price(db_session):
    dealership = _make_dealership(db_session)
    item = _stock_item(db_session, dealership.id, with_option=True)
    offer = _offer_with_vehicle(db_session, dealership.id, item)
    offer = update_offer(
        db_session, offer=offer, group_id=uuid.uuid4(),
        data=OfferUpdate(discount_type="amount", discount_value=Decimal("500.00")), actor_id=uuid.uuid4(),
    )
    assert offer.gross_price is not None and offer.stock_item_label is not None
    assert len(_factory_lines(db_session, offer_id=offer.id)) == 1

    removed = update_offer(
        db_session, offer=offer, group_id=uuid.uuid4(), data=OfferUpdate(vehicle_source=None), actor_id=uuid.uuid4()
    )

    assert removed.vehicle_source is None
    assert removed.stock_item_id is None
    assert removed.stock_item_label is None
    assert removed.vehicle_label is None
    assert removed.vehicle_snapshot is None
    assert removed.vehicle_snapshot_frozen_at is None
    assert removed.base_price is None
    assert removed.gross_price is None
    assert removed.margin is None
    assert removed.payable is None
    assert _factory_lines(db_session, offer_id=offer.id) == []
    # The seller's own input on the deal stays.
    assert removed.discount_value == Decimal("500.00")
    containers = {c.id: c.status for c in compute_containers(removed)}
    assert containers["vehicle"] == "not_started"
    assert containers["pricing"] == "not_started"


def test_another_car_after_a_removal_freezes_and_prices_from_its_own_figures(db_session):
    dealership = _make_dealership(db_session)
    first = _stock_item(db_session, dealership.id, with_option=True)
    second = _stock_item(db_session, dealership.id, with_option=False)
    offer = _offer_with_vehicle(db_session, dealership.id, first)
    offer = update_offer(
        db_session, offer=offer, group_id=uuid.uuid4(), data=OfferUpdate(vehicle_source=None), actor_id=uuid.uuid4()
    )

    changed = update_offer(
        db_session, offer=offer, group_id=uuid.uuid4(),
        data=OfferUpdate(vehicle_source="stock", stock_item_id=second.id, vehicle_label=second.vehicle_label),
        actor_id=uuid.uuid4(),
    )

    assert changed.stock_item_id == second.id
    assert changed.stock_item_label == second.stock_number
    assert changed.options_total == 0
    assert changed.gross_price == Decimal("38000.00")
    assert _factory_lines(db_session, offer_id=offer.id) == []


def test_removing_a_manual_car_drops_the_price_typed_for_it(db_session):
    offer = create_offer(db_session, tenant_id=uuid.uuid4(), actor_id=uuid.uuid4())
    offer = update_offer(
        db_session, offer=offer, group_id=uuid.uuid4(),
        data=OfferUpdate(vehicle_source="manual", vehicle_label="VW Käfer", manual_vehicle_condition="used",
                         manual_base_price=Decimal("12000.00")),
        actor_id=uuid.uuid4(),
    )
    assert offer.gross_price == Decimal("12000.00")

    removed = update_offer(
        db_session, offer=offer, group_id=uuid.uuid4(), data=OfferUpdate(vehicle_source=None), actor_id=uuid.uuid4()
    )

    assert removed.vehicle_label is None
    assert removed.manual_vehicle_condition is None
    assert removed.manual_base_price is None
    assert removed.gross_price is None


def test_the_patch_takes_the_car_off_and_the_sales_list_row_follows(client, db_session):
    dealership = _make_dealership(db_session)
    item = _stock_item(db_session, dealership.id, with_option=False)
    group_id = dealership.dealer_group_id
    offer = _offer_with_vehicle(db_session, dealership.id, item, group_id=group_id)
    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=dealership.id, group_id=group_id, roles=frozenset({AccessRole.SALES})
    )

    response = client.patch(
        f"/v1/sales/offers/{offer.id}",
        json={"vehicleSource": None, "stockItemId": None, "vehicleLabel": None},
        headers={"Authorization": f"Bearer {token}", "If-Match": str(offer.version)},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["vehicleSource"] is None
    assert body["stockItemId"] is None
    assert body["stockItemLabel"] is None
    assert body["grossPrice"] is None
    assert body["contactId"] == str(offer.contact_id)
    db_session.expire_all()
    row = db_session.scalar(select(SalesDeal).where(SalesDeal.offer_id == offer.id))
    assert row is not None
    assert row.stock_item_label is None


def test_a_pending_contract_takes_its_car_off_through_the_same_edit(db_session):
    dealership = _make_dealership(db_session)
    item = _stock_item(db_session, dealership.id, with_option=True)
    contract = create_contract(
        db_session, tenant_id=dealership.id, offer=None, actor_id=uuid.uuid4(), stock_item_id=item.id,
        vehicle_label=item.vehicle_label,
    )
    assert contract.stock_item_id == item.id

    removed = update_contract(
        db_session, contract=contract, group_id=dealership.dealer_group_id,
        data=ContractUpdate(vehicle_source=None), actor_id=uuid.uuid4(),
    )

    assert removed.stock_item_id is None
    assert removed.vehicle_snapshot is None
    assert removed.gross_price is None
    assert _factory_lines(db_session, contract_id=contract.id) == []
