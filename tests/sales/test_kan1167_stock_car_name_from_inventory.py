"""KAN-1167 — a stock car's name on an offer or a contract is Stock's fact (rule 1): Sales copies
it through `inventory.public.get_stock_item_pricing` when the car is chosen, with the pair's
refresh time, and ignores a `vehicleLabel` a client sends for a stock car. A deal given a stock car
without one names the car in the Sales list (deal row), the workspace answer and the document.
A manual car keeps its typed name. Postgres lane.
"""

import uuid

from sqlalchemy import select

from app.core.i18n import SwissLanguage
from app.sales.api.contracts import _contract_read
from app.sales.api.offers import _offer_read
from app.sales.models.deal import SalesDeal
from app.sales.schemas.contract import ContractUpdate
from app.sales.schemas.offer import OfferUpdate
from app.sales.services.contract import create_contract, update_contract
from app.sales.services.document import build_contract_content, build_offer_content
from app.sales.services.offer import create_offer, update_offer
from tests.sales.test_sales_offer_refinements import _make_dealership, _stock_item


def _deal_row_label(db_session, **owner) -> str | None:
    column = SalesDeal.offer_id if "offer_id" in owner else SalesDeal.contract_id
    return db_session.scalars(select(SalesDeal.vehicle_label).where(column == next(iter(owner.values())))).one()


def _printed_vehicle(content) -> str:
    rows = [row.value for block in content.blocks for row in getattr(block, "rows", []) or []]
    return rows[0]


def test_an_offer_given_a_stock_car_without_a_label_names_the_car_everywhere(db_session):
    dealership = _make_dealership(db_session)
    item = _stock_item(db_session, dealership.id)
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())

    offer = update_offer(
        db_session, offer=offer, group_id=uuid.uuid4(),
        data=OfferUpdate(vehicle_source="stock", stock_item_id=item.id), actor_id=uuid.uuid4(),
    )
    db_session.commit()

    assert offer.vehicle_label == "VW Golf GTI"
    assert offer.stock_item_denorm_refreshed_at is not None
    assert offer.vehicle_snapshot["vehicleLabel"] == "VW Golf GTI"
    assert _offer_read(db_session, offer).vehicle_label == "VW Golf GTI"
    assert _deal_row_label(db_session, offer_id=offer.id) == "VW Golf GTI"
    content = build_offer_content(offer, language=SwissLanguage.DE, vat_rate=None)
    assert _printed_vehicle(content) == "VW Golf GTI"


def test_a_label_sent_for_a_stock_car_never_names_another_car(db_session):
    dealership = _make_dealership(db_session)
    item = _stock_item(db_session, dealership.id)
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())

    offer = update_offer(
        db_session, offer=offer, group_id=uuid.uuid4(),
        data=OfferUpdate(vehicle_source="stock", stock_item_id=item.id, vehicle_label="Ferrari F40"),
        actor_id=uuid.uuid4(),
    )
    assert offer.vehicle_label == "VW Golf GTI"

    # Renaming the same car on its own is ignored too.
    offer = update_offer(
        db_session, offer=offer, group_id=uuid.uuid4(), data=OfferUpdate(vehicle_label="Ferrari F40"),
        actor_id=uuid.uuid4(),
    )
    assert offer.vehicle_label == "VW Golf GTI"
    assert _deal_row_label(db_session, offer_id=offer.id) == "VW Golf GTI"


def test_a_contract_created_on_a_stock_car_without_a_label_names_the_car(db_session):
    dealership = _make_dealership(db_session)
    item = _stock_item(db_session, dealership.id)

    contract = create_contract(
        db_session, tenant_id=dealership.id, offer=None, actor_id=uuid.uuid4(), stock_item_id=item.id
    )
    db_session.commit()

    assert contract.vehicle_label == "VW Golf GTI"
    assert _contract_read(contract).vehicle_label == "VW Golf GTI"
    assert _deal_row_label(db_session, contract_id=contract.id) == "VW Golf GTI"
    content = build_contract_content(contract, language=SwissLanguage.DE, vat_rate=None)
    assert _printed_vehicle(content) == "VW Golf GTI"


def test_a_pending_contract_switching_stock_cars_takes_the_new_cars_name(db_session):
    dealership = _make_dealership(db_session)
    first = _stock_item(db_session, dealership.id)
    second = _stock_item(db_session, dealership.id, with_option=False)
    second.vehicle_label = "Kia Sportage"
    db_session.commit()
    contract = create_contract(
        db_session, tenant_id=dealership.id, offer=None, actor_id=uuid.uuid4(), stock_item_id=first.id,
        vehicle_label="Ferrari F40",
    )
    assert contract.vehicle_label == "VW Golf GTI"

    contract = update_contract(
        db_session, contract=contract, group_id=uuid.uuid4(),
        data=ContractUpdate(vehicle_source="stock", stock_item_id=second.id), actor_id=uuid.uuid4(),
    )

    assert contract.vehicle_label == "Kia Sportage"
    assert contract.stock_item_label == second.stock_number


def test_a_manual_car_keeps_its_typed_name(db_session):
    dealership = _make_dealership(db_session)
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())

    offer = update_offer(
        db_session, offer=offer, group_id=uuid.uuid4(),
        data=OfferUpdate(vehicle_source="manual", vehicle_label="VW Käfer", manual_vehicle_condition="used"),
        actor_id=uuid.uuid4(),
    )

    assert offer.vehicle_label == "VW Käfer"
    assert _deal_row_label(db_session, offer_id=offer.id) == "VW Käfer"


def test_aktualisieren_after_stock_renamed_the_car_takes_the_new_name(db_session):
    """ADR-115: «Aktualisieren» re-freezes the car's current data, its name included, and stamps
    when the pair (stock number, name) was read; until then the deal keeps the name it was given."""
    from datetime import UTC, datetime

    from app.sales.services.vehicle_change import flag_deal, refresh_vehicle

    dealership = _make_dealership(db_session)
    item = _stock_item(db_session, dealership.id)
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())
    offer = update_offer(
        db_session, offer=offer, group_id=uuid.uuid4(),
        data=OfferUpdate(vehicle_source="stock", stock_item_id=item.id), actor_id=uuid.uuid4(),
    )
    db_session.commit()
    copied_at = offer.stock_item_denorm_refreshed_at

    item.vehicle_label = "VW Golf GTI Clubsport"
    assert flag_deal(
        db_session, deal=offer, changed_fields=["configurationLabel"], changed_at=datetime.now(UTC), reason="test"
    )
    db_session.commit()
    assert offer.vehicle_label == "VW Golf GTI"

    offer = refresh_vehicle(db_session, deal=offer, version_seen=offer.version, actor_id=uuid.uuid4())
    db_session.commit()

    assert offer.vehicle_label == "VW Golf GTI Clubsport"
    assert offer.vehicle_snapshot["vehicleLabel"] == "VW Golf GTI Clubsport"
    assert offer.stock_item_denorm_refreshed_at > copied_at
    assert _deal_row_label(db_session, offer_id=offer.id) == "VW Golf GTI Clubsport"
