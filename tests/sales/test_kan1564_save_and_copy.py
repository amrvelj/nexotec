"""KAN-1564 (PRD Sales FR-S-23): «Bestätigen und kopieren» after the offer review (the ticket's «Speichern und kopieren»: on main the review's save is «Bestätigen»).

The review saves the offer (the finalize) and then copies it into a new draft for the next
variant. The copy is the one `copy_offer`; it now carries every line of its source: the seller's
accessories, and what the seller did to the factory options (a deselection, a per-line discount),
so the new draft is priced like the offer it came from. Before, the copy dropped the accessories
and re-froze the factory options untouched. A failed copy leaves the saved offer as it is and
discards the configuration it copied (`test_sales_offer_copy_configuration.py` holds the
compensation; the last test here holds it for the saved offer).
"""

import uuid
from decimal import Decimal

import pytest

from app.sales.models.line_item import LineItemKind, SalesLineItem
from app.sales.models.offer import OfferStatus, SalesOffer
from app.sales.schemas.line_item import LineItemAccessoryInput, LineItemFactoryOptionPatch, LineItemsReplaceRequest
from app.sales.schemas.offer import OfferUpdate
from app.sales.services import offer as offer_service
from app.sales.services.line_items import replace_line_items
from app.sales.services.offer import copy_offer, create_offer, finalize_offer, update_offer
from tests.cross_context.test_configurator_hosts import _bearer, _build_configuration, _dealership
from tests.sales.test_sales_offer_refinements import _make_dealership, _offer_with_vehicle, _stock_item


def _lines(db_session, offer_id, kind):
    return (
        db_session.query(SalesLineItem)
        .filter_by(offer_id=offer_id, kind=kind)
        .order_by(SalesLineItem.position)
        .all()
    )


def _saved_offer_with_lines(db_session):
    """An offer on a new stock car with one factory option, deselected, and two accessories, one
    discounted — reviewed and saved (finalized)."""

    dealership = _make_dealership(db_session)
    item = _stock_item(db_session, dealership.id, with_option=True)
    offer = _offer_with_vehicle(db_session, dealership.id, item)
    option = _lines(db_session, offer.id, LineItemKind.FACTORY_OPTION)[0]
    offer = replace_line_items(
        db_session,
        deal=offer,
        data=LineItemsReplaceRequest(
            accessories=[
                LineItemAccessoryInput(code="MATS", label="Fussmatten", unit_price=Decimal("150.00")),
                LineItemAccessoryInput(
                    code="WINTER", label="Winterräder", unit_price=Decimal("1200.00"), quantity=1,
                    discount_type="amount", discount_value=Decimal("200.00"),
                ),
            ],
            factory_options=[LineItemFactoryOptionPatch(id=option.id, included=False)],
        ),
        actor_id=uuid.uuid4(),
    )
    return finalize_offer(db_session, offer=offer, actor_id=uuid.uuid4())


def test_the_copy_of_a_saved_offer_has_every_line_and_the_same_price(db_session):
    saved = _saved_offer_with_lines(db_session)
    assert saved.status == OfferStatus.OPEN

    copy = copy_offer(db_session, source=saved, actor_id=uuid.uuid4())

    assert copy.status == OfferStatus.DRAFT
    assert copy.copied_from_offer_id == saved.id
    accessories = _lines(db_session, copy.id, LineItemKind.ACCESSORY)
    assert [(a.code, a.label, a.unit_price, a.quantity) for a in accessories] == [
        ("MATS", "Fussmatten", Decimal("150.00"), 1),
        ("WINTER", "Winterräder", Decimal("1200.00"), 1),
    ]
    assert (accessories[1].discount_type, accessories[1].discount_value) == ("amount", Decimal("200.00"))
    options = _lines(db_session, copy.id, LineItemKind.FACTORY_OPTION)
    assert [(o.code, o.included) for o in options] == [("LED", False)]
    assert (copy.options_total, copy.accessories_total, copy.gross_price) == (
        saved.options_total, saved.accessories_total, saved.gross_price,
    )


def test_the_copy_leaves_the_saved_offers_own_lines_alone(db_session):
    saved = _saved_offer_with_lines(db_session)
    before = {(row.id, row.code, row.included) for row in db_session.query(SalesLineItem).filter_by(offer_id=saved.id)}

    copy_offer(db_session, source=saved, actor_id=uuid.uuid4())

    after = {(row.id, row.code, row.included) for row in db_session.query(SalesLineItem).filter_by(offer_id=saved.id)}
    assert after == before


def test_a_failed_copy_leaves_the_saved_offer_and_writes_no_copy(db_session, monkeypatch):
    saved = _saved_offer_with_lines(db_session)
    offers_before = db_session.query(SalesOffer).count()

    def fail(*_args, **_kwargs):
        raise RuntimeError("the copy's write failed")

    monkeypatch.setattr(offer_service, "carry_seller_lines", fail)
    with pytest.raises(RuntimeError):
        copy_offer(db_session, source=saved, actor_id=uuid.uuid4())

    db_session.expire_all()
    assert db_session.query(SalesOffer).count() == offers_before
    assert db_session.get(SalesOffer, saved.id).status == OfferStatus.OPEN
    assert len(_lines(db_session, saved.id, LineItemKind.ACCESSORY)) == 2


def test_the_save_and_copy_endpoints_answer_a_draft_with_the_lines(client, db_session):
    """The two calls the review's «Bestätigen und kopieren» makes, over the API."""

    saved = _saved_offer_with_lines(db_session)
    response = client.post(
        f"/v1/sales/offers/{saved.id}/copy",
        headers={**_bearer(saved.tenant_id), "Idempotency-Key": str(uuid.uuid4())},
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "draft"
    assert body["copiedFromOfferId"] == str(saved.id)
    assert Decimal(body["grossPrice"]) == saved.gross_price


def test_a_configured_cars_copy_keeps_the_sellers_choice_on_its_own_configuration(db_session):
    dealership = _dealership(db_session)
    config = _build_configuration(db_session, dealership.id)
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())
    offer = update_offer(
        db_session, offer=offer, group_id=uuid.uuid4(), data=OfferUpdate(configuration_id=config.id),
        actor_id=uuid.uuid4(),
    )
    lines = _lines(db_session, offer.id, LineItemKind.FACTORY_OPTION)
    roof = next(line for line in lines if line.code == "PD2")
    offer = replace_line_items(
        db_session, deal=offer,
        data=LineItemsReplaceRequest(factory_options=[LineItemFactoryOptionPatch(id=roof.id, included=False)]),
        actor_id=uuid.uuid4(),
    )

    copy = copy_offer(db_session, source=offer, actor_id=uuid.uuid4())

    assert copy.configuration_id not in (None, config.id)  # a copy of the configuration (FR-C-11)
    copied = {line.code: line.included for line in _lines(db_session, copy.id, LineItemKind.FACTORY_OPTION)}
    assert copied == {line.code: line.included for line in _lines(db_session, offer.id, LineItemKind.FACTORY_OPTION)}
    assert copied["PD2"] is False
    assert copy.gross_price == offer.gross_price


def test_the_copy_of_an_offer_without_a_car_prices_its_accessories(db_session):
    """Review finding: «Offerte kopieren» of an offer whose car was taken off (its accessories stay,
    KAN-948) copied the lines but built no price from them."""

    dealership = _make_dealership(db_session)
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())
    offer = replace_line_items(
        db_session, deal=offer,
        data=LineItemsReplaceRequest(
            accessories=[LineItemAccessoryInput(code="MATS", label="Fussmatten", unit_price=Decimal("150.00"))]
        ),
        actor_id=uuid.uuid4(),
    )
    assert offer.vehicle_snapshot is None
    assert offer.gross_price == Decimal("150.00")

    copy = copy_offer(db_session, source=offer, actor_id=uuid.uuid4())

    assert [line.code for line in _lines(db_session, copy.id, LineItemKind.ACCESSORY)] == ["MATS"]
    assert (copy.accessories_total, copy.gross_price) == (Decimal("150.00"), Decimal("150.00"))
