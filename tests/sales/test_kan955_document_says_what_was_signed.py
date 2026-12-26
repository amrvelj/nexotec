"""KAN-955 — the document of a signed contract says what was signed.

The contract's document is written when it is created, and the contract is edited until it is
signed. At «Vertrag bestätigen» a new version is written when what is printed has changed since the
newest document: price, buyer and his address, car, trade-in, legal texts (KAN-1329), language,
letterhead, and the delivery day the confirmation itself names (KAN-1563: the Kaufvertrag prints
that day). An unchanged contract gets none. The write is the signing's own: refused before anything is reserved when it cannot be
printed, gone with a signing that fails, written once by a retry, and never after the signature."""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.contact.models.contact import Contact, ContactAddress
from app.core.base import utcnow
from app.core.errors import UnprocessableEntityError
from app.core.i18n import format_date_ch
from app.inventory.models.stock_item import ReservationState, StockItem
from app.platform.organisation.models.dealership import Dealership
from app.platform.public import StandardTextAppliesTo, StandardTextSlot
from app.sales.models.contract import ContractStatus, SalesContract
from app.sales.models.contract_handover import SalesContractHandover
from app.sales.models.version import VersionKind
from app.sales.schemas.contract import ContractUpdate
from app.sales.schemas.offer import OfferUpdate
from app.sales.services import contract as contract_service
from app.sales.services import document as document_service
from app.sales.services.contact_label import refresh_contact_labels
from app.sales.services.contract import create_contract, update_contract
from app.sales.services.contract_handover import agree_deposit, set_handover
from app.sales.services.document import generate_contract_document
from app.sales.services.document_basics import printed_day
from app.sales.services.offer import create_offer, update_offer
from app.sales.services.trade_in import set_trade_in
from tests.sales.test_kan717_sales_document_location import _seller, _site, _works_at
from tests.sales.test_kan955_contract_document_written import (
    ACTOR,
    _complete,
    _confirm,
    _deal,
    _documents,
    _from_a_contact,
    _offer,
    _terms,
    _versions,
)
from tests.sales.test_kan1329_contract_terms import _own_text
from tests.sales.test_sales_idempotency import (  # noqa: F401 - the fixture is used by name
    app_sessions_on_the_test_engine,
)
from tests.sales.test_sales_lifecycle_reservation import _contact, _dealership
from tests.sales.test_sales_offer_contract_api import _bearer, _buyer, _create_dealership, _token
from tests.sales.test_sales_offer_refinements import _stock_item
from tests.sales.test_sales_offer_standard_texts import _own_default_footer

DAY = dt.date(2027, 2, 3)
GENERATED, CONFIRMED = VersionKind.GENERATED, VersionKind.CONFIRMED


def _created(db_session, group_id, **offer) -> SalesContract:
    """A pending contract from a complete offer, with the document its creation wrote."""

    dealership = _dealership(db_session)
    contract = create_contract(
        db_session, tenant_id=dealership.id, offer=_offer(db_session, dealership.id, group_id, **offer), actor_id=ACTOR
    )
    assert len(_documents(db_session, contract)) == 1
    return db_session.get(SalesContract, contract.id)


def _edit(db_session, contract, group_id, **changes) -> SalesContract:
    return update_contract(
        db_session, contract=contract, group_id=group_id, actor_id=ACTOR, data=ContractUpdate(**changes)
    )


def _amounts(document) -> list[Decimal]:
    return [
        Decimal(line["amount"])
        for block in document.content_definition["blocks"]
        if block["kind"] == "line_items"
        for line in block["lines"]
    ]


# --- what changed is on the paper --------------------------------------------------------------------


def _another_price(db_session, contract, group_id):
    return _edit(db_session, contract, group_id, manual_base_price=Decimal("35000.00"))


def _another_buyer(db_session, contract, group_id):
    buyer = _contact(db_session, group_id)
    buyer.last_name = "Neukäufer"
    db_session.commit()
    return _edit(db_session, contract, group_id, contact_id=buyer.id)


def _another_car(db_session, contract, group_id):
    return _edit(db_session, contract, group_id, vehicle_label="VW Golf R")


def _a_trade_in(db_session, contract, group_id):
    return set_trade_in(
        db_session, deal=contract, group_id=group_id, vin="WVWZZZ1KZAW000955", plate=None, canton=None,
        vehicle_label="Audi A3", contact_id=None, actor_id=ACTOR, final_offer=Decimal("5000.00"), final_offer_sent=True,
    )


def _leasing(db_session, contract, group_id):
    return _edit(db_session, contract, group_id, leasing_term_months=48)


def _another_warranty(db_session, contract, group_id):
    """KAN-1329: the seller picks one of the Betrieb's lines."""

    _own_text(
        db_session, db_session.get(Dealership, contract.tenant_id), code="contract.warranty.own",
        slot=StandardTextSlot.WARRANTY, body="Zwei Jahre Garantie.", is_default=False,
    )
    return _edit(db_session, contract, group_id, warranty_text_code="contract.warranty.own")


def _other_general_terms(db_session, contract, group_id):
    """KAN-1329: the Betrieb words its general terms itself; nobody touched the contract."""

    _own_text(
        db_session, db_session.get(Dealership, contract.tenant_id), code="contract.general_terms.standard",
        slot=StandardTextSlot.GENERAL_TERMS, body="Gerichtsstand Zürich.",
    )
    return contract


@pytest.mark.parametrize(
    ("change", "says"),
    [
        (_another_price, lambda document: Decimal(35000) in _amounts(document) and Decimal(38000) not in _amounts(document)),
        (_another_buyer, lambda document: document.content_definition["addressee"]["lines"][0] == "Didier Neukäufer"),
        (_another_car, lambda document: "VW Golf R" in str(document.content_definition)),
        (_a_trade_in, lambda document: {Decimal(-5000), Decimal(33000)} <= set(_amounts(document))),
        (_leasing, lambda document: "48" in str(document.content_definition)),
        (_another_warranty, lambda document: "Zwei Jahre Garantie." in str(document.content_definition)),
        (_other_general_terms, lambda document: "Gerichtsstand Zürich." in str(document.content_definition)),
    ],
    ids=["price", "buyer", "car", "trade-in", "leasing", "warranty", "general-terms"],
)
def test_an_edit_after_the_creation_is_on_the_signed_contracts_document(db_session, engine, change, says):
    group_id = uuid.uuid4()
    contract = _created(db_session, group_id)
    [at_creation] = _documents(db_session, contract)
    printed_then = dict(at_creation.content_definition)
    assert not says(at_creation)

    contract = _confirm(db_session, engine, change(db_session, contract, group_id), group_id)

    assert contract.status == ContractStatus.CONFIRMED
    first, signed = _documents(db_session, contract)
    assert says(signed)
    assert (signed.version, signed.rendered_by) == (2, ACTOR)
    # The earlier one stays as it was printed.
    assert (first.id, first.content_definition) == (at_creation.id, printed_then)
    # The signature's own version is still the last one, counted after the document's (FR-S-13).
    assert _versions(db_session, contract) == [
        (1, GENERATED, first.id), (2, GENERATED, signed.id), (3, CONFIRMED, None),
    ]
    assert _deal(db_session, contract).documents_count == 2


def test_the_delivery_day_of_the_confirmation_alone_is_printed(db_session, engine):
    """KAN-1563 (Anto, 24.12.2026): the day is named in the confirm dialog, after the document of
    the creation was written. The ordinary way to sell a car, and the Kaufvertrag prints it."""

    group_id = uuid.uuid4()
    contract = _confirm(db_session, engine, _created(db_session, group_id), group_id, delivery_date=DAY)

    first, signed = _documents(db_session, contract)
    assert format_date_ch(DAY) not in str(first.content_definition)
    assert format_date_ch(DAY) in str(signed.content_definition)
    assert [kind for _, kind, _ in _versions(db_session, contract)] == [GENERATED, GENERATED, CONFIRMED]


def test_the_buyers_new_address_prints_it_again(db_session, engine):
    """KAN-1329: his domicile stands under his name, read when the document is made."""

    dealership = _dealership(db_session)
    group_id = dealership.dealer_group_id
    contract = create_contract(
        db_session, tenant_id=dealership.id, offer=_offer(db_session, dealership.id, group_id), actor_id=ACTOR
    )
    address = db_session.scalars(select(ContactAddress).where(ContactAddress.contact_id == contract.contact_id)).one()
    address.address_street = "Seestrasse"
    db_session.commit()

    contract = _confirm(db_session, engine, db_session.get(SalesContract, contract.id), group_id)

    assert [row.content_definition["addressee"]["lines"][1] for row in _documents(db_session, contract)] == [
        "Bahnhofstrasse 1", "Seestrasse 1",
    ]


def test_the_buyers_other_language_prints_it_again(db_session, engine):
    """The buyer asks for French; the nightly refresh carries it onto the pending contract (KAN-590)."""

    group_id = uuid.uuid4()
    contract = _created(db_session, group_id)
    [at_creation] = _documents(db_session, contract)
    assert at_creation.correspondence_language == "de"
    db_session.get(Contact, contract.contact_id).language = "fr"
    db_session.commit()
    refresh_contact_labels(db_session)

    contract = _confirm(db_session, engine, db_session.get(SalesContract, contract.id), group_id)

    assert [row.correspondence_language for row in _documents(db_session, contract)] == ["de", "fr"]


def test_another_letterhead_prints_it_again(db_session, engine):
    """KAN-717: the responsible seller's primary location is on the paper, in its letterhead."""

    group_id = uuid.uuid4()
    dealership = _dealership(db_session)
    seller = _seller(db_session, dealership.id)
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=seller.id)
    offer = update_offer(
        db_session, offer=offer, group_id=group_id, actor_id=seller.id,
        data=OfferUpdate(
            contact_id=_contact(db_session, group_id).id, vehicle_source="manual", vehicle_label="VW Golf GTI",
            manual_base_price=Decimal("38000.00"),
        ),
    )
    contract = create_contract(db_session, tenant_id=dealership.id, offer=offer, actor_id=seller.id)
    [at_creation] = _documents(db_session, contract)
    assert at_creation.location_id is None
    site = _site(db_session, dealership.id, "Filiale Winterthur")
    _works_at(db_session, seller, site, primary=True)

    contract = _confirm(db_session, engine, db_session.get(SalesContract, contract.id), group_id)

    assert [row.location_id for row in _documents(db_session, contract)] == [None, site.id]


# --- nothing printed changed, nothing written ----------------------------------------------------------


def _unchanged(db_session, contract, group_id):
    return contract


def _changed_and_back(db_session, contract, group_id):
    contract = _edit(db_session, contract, group_id, manual_base_price=Decimal("35000.00"))
    return _edit(db_session, contract, group_id, manual_base_price=Decimal(38000))


def _not_printed(db_session, contract, group_id):
    """The deposit is agreed on the contract and stands on no document (KAN-1376)."""

    return _edit(db_session, contract, group_id, deposit_amount=Decimal("2000.00"))


@pytest.mark.parametrize(
    ("price", "edit"),
    [
        ("38000", _unchanged), ("38000.00", _unchanged), ("38000.5", _unchanged),
        ("38000.00", _changed_and_back), ("38000.00", _not_printed),
    ],
)
def test_a_contract_that_would_print_the_same_gets_no_new_document(db_session, engine, price, edit):
    group_id = uuid.uuid4()
    contract = _created(db_session, group_id, price=Decimal(price))
    [at_creation] = _documents(db_session, contract)

    contract = _confirm(db_session, engine, edit(db_session, contract, group_id), group_id)

    assert [row.id for row in _documents(db_session, contract)] == [at_creation.id]
    assert [kind for _, kind, _ in _versions(db_session, contract)] == [GENERATED, CONFIRMED]


def test_the_day_it_was_printed_is_no_change(db_session, engine, monkeypatch):
    """Signed three weeks after it was printed: the date in the head, and the one a footer or a legal
    text names (`{{document.date}}`), say when it was printed, not what was agreed. The words the
    signature freezes are the ones on that paper (KAN-1329)."""

    dealership, group_id = _dealership(db_session), uuid.uuid4()
    _own_default_footer(
        db_session, dealership, applies_to=StandardTextAppliesTo.CONTRACT, code="contract.footer.own",
        body="Gedruckt am {{document.date}}.",
    )
    _own_text(
        db_session, dealership, code="contract.general_terms.standard", slot=StandardTextSlot.GENERAL_TERMS,
        body="AGB, Stand {{document.date}}.",
    )
    offer = _offer(db_session, dealership.id, group_id)
    printed_on = utcnow() - dt.timedelta(days=21)
    with monkeypatch.context() as three_weeks_ago:
        three_weeks_ago.setattr(document_service, "utcnow", lambda: printed_on)
        contract = create_contract(db_session, tenant_id=dealership.id, offer=offer, actor_id=ACTOR)
    [at_creation] = _documents(db_session, contract)
    day = printed_day(printed_on)
    assert at_creation.content_definition["footer_text"] == f"Gedruckt am {day}."

    contract = _confirm(db_session, engine, db_session.get(SalesContract, contract.id), group_id)

    assert [row.id for row in _documents(db_session, contract)] == [at_creation.id]
    assert _terms(db_session, contract, CONFIRMED)["general_terms"]["text"] == f"AGB, Stand {day}."


@pytest.mark.parametrize("edited_after", [False, True])
def test_a_document_made_by_hand_is_judged_the_same_way(db_session, engine, edited_after):
    """A contract started from a contact, its only document from «Dokument generieren»."""

    dealership, group_id = _dealership(db_session), uuid.uuid4()
    contract = _complete(db_session, _from_a_contact(db_session, dealership.id, group_id), group_id)
    by_hand = generate_contract_document(db_session, contract=contract, actor_id=ACTOR)
    if edited_after:
        contract = _another_price(db_session, contract, group_id)

    contract = _confirm(db_session, engine, contract, group_id)

    documents = _documents(db_session, contract)
    assert documents[0].id == by_hand.id
    assert len(documents) == (2 if edited_after else 1)
    assert Decimal("35000" if edited_after else "38000") in _amounts(documents[-1])


def test_nothing_is_printed_again_after_the_signature(db_session, engine):
    """The day moved and the deposit agreed later live beside the signed contract (KAN-1375, KAN-1376)."""

    group_id = uuid.uuid4()
    contract = _confirm(db_session, engine, _created(db_session, group_id), group_id, delivery_date=DAY)
    signed = [row.id for row in _documents(db_session, contract)]
    contract = db_session.get(SalesContract, contract.id)

    set_handover(
        db_session, contract=contract, if_match=1, delivery_date=DAY + dt.timedelta(days=7), delivery_time=None,
        delivery_tentative=False, actor_id=ACTOR,
    )
    agree_deposit(
        db_session, contract=contract, if_match=2, amount=Decimal("2000.00"), due_date=None, actor_id=ACTOR
    )

    assert len(signed) == 2
    assert [row.id for row in _documents(db_session, contract)] == signed


# --- a signing that does not happen ---------------------------------------------------------------------


def test_a_signing_that_fails_leaves_the_earlier_document_alone_and_a_retry_writes_one(db_session, engine, monkeypatch):
    group_id = uuid.uuid4()
    contract = _another_price(db_session, _created(db_session, group_id), group_id)
    [at_creation] = _documents(db_session, contract)
    contract = db_session.get(SalesContract, contract.id)

    def fails(*args, **kwargs):
        raise RuntimeError("the signing failed")

    with monkeypatch.context() as broken:
        broken.setattr(contract_service, "confirmed_payload", fails)
        with pytest.raises(RuntimeError, match="the signing failed"):
            _confirm(db_session, engine, contract, group_id, delivery_date=DAY)

    assert [row.id for row in _documents(db_session, contract)] == [at_creation.id]
    assert _versions(db_session, contract) == [(1, GENERATED, at_creation.id)]
    assert not db_session.scalars(
        select(SalesContractHandover).where(SalesContractHandover.contract_id == contract.id)
    ).all()
    contract = db_session.get(SalesContract, contract.id)
    assert contract.status == ContractStatus.PENDING

    contract = _confirm(db_session, engine, contract, group_id, delivery_date=DAY)

    _, signed = _documents(db_session, contract)
    assert Decimal(35000) in _amounts(signed) and format_date_ch(DAY) in str(signed.content_definition)
    assert [kind for _, kind, _ in _versions(db_session, contract)] == [GENERATED, GENERATED, CONFIRMED]


@pytest.mark.usefixtures("app_sessions_on_the_test_engine")
def test_the_request_sent_twice_writes_one_document(client, db_session):
    """As the page does it: create from a complete offer, change the price, confirm with a day."""

    dealership_id = _create_dealership(client)
    token = _token(is_dealer_manager=True, tenant_id=uuid.UUID(dealership_id))
    offer = client.post("/v1/sales/offers", headers=_bearer(token)).json()
    offered = client.patch(
        f"/v1/sales/offers/{offer['id']}",
        json={
            "contactId": _buyer(client, token)["id"], "vehicleSource": "manual", "vehicleLabel": "VW Golf GTI",
            "manualBasePrice": "38000.00",
        },
        headers={**_bearer(token), "If-Match": str(offer["version"])},
    )
    assert offered.status_code == 200, offered.text
    contract = client.post("/v1/sales/contracts", json={"offerId": offer["id"]}, headers=_bearer(token)).json()
    changed = client.patch(
        f"/v1/sales/contracts/{contract['id']}", json={"manualBasePrice": "35000.00"},
        headers={**_bearer(token), "If-Match": str(contract["version"])},
    )
    assert changed.status_code == 200, changed.text

    def confirm(**headers):
        return client.post(
            f"/v1/sales/contracts/{contract['id']}/confirm", json={"deliveryDate": DAY.isoformat()},
            headers={**_bearer(token), "If-Match": str(changed.json()["version"]), **headers},
        )

    first, again = (confirm(**{"Idempotency-Key": "kan-955-sign"}) for _ in range(2))
    assert (first.status_code, again.status_code) == (200, 200), first.text
    assert again.json() == first.json()
    # And one sent without the key is refused: the contract is signed.
    assert confirm().status_code == 409

    listed = client.get(f"/v1/sales/contracts/{contract['id']}/documents", headers=_bearer(token)).json()["items"]
    assert [row["version"] for row in listed] == [2, 1]
    versions = client.get(f"/v1/sales/contracts/{contract['id']}/versions", headers=_bearer(token)).json()["items"]
    assert [row["kind"] for row in versions] == ["confirmed", "generated", "generated"]


def test_what_cannot_be_printed_is_refused_before_the_car_is_reserved(db_session, engine):
    """The Betrieb's footer names the seller since the document was printed, and this contract has
    none. A document exists, but not of what would be signed now."""

    dealership, group_id = _dealership(db_session), uuid.uuid4()
    item = _stock_item(db_session, dealership.id, with_option=False)
    offer = update_offer(
        db_session, offer=_offer(db_session, dealership.id, group_id), group_id=group_id, actor_id=ACTOR,
        data=OfferUpdate(vehicle_source="stock", stock_item_id=item.id, vehicle_label=item.vehicle_label),
    )
    contract = create_contract(db_session, tenant_id=dealership.id, offer=offer, actor_id=ACTOR)
    [at_creation] = _documents(db_session, contract)
    _own_default_footer(
        db_session, dealership, applies_to=StandardTextAppliesTo.CONTRACT, code="contract.footer.own",
        body="Ihr Verkäufer: {{user.full_name}}",
    )

    with pytest.raises(UnprocessableEntityError) as refused:
        _confirm(db_session, engine, db_session.get(SalesContract, contract.id), group_id)

    assert refused.value.details["reason"] == "standard_text_placeholder_unresolved"
    assert [row.id for row in _documents(db_session, contract)] == [at_creation.id]
    assert db_session.get(SalesContract, contract.id).status == ContractStatus.PENDING
    assert db_session.get(StockItem, item.id).reservation_state == ReservationState.NONE
