"""KAN-955 (Anto, 2026-12-11) — creating a contract generates its document automatically, so a
confirmed contract without one cannot arise and «Bestätigen» needs no gate of its own.

- **At creation**, in the contract's own transaction, when there is something to print: a buyer, a
  car and a price — what the offer it was made from usually brings.
- **At confirmation**, in the signing's own transaction, when none exists yet: a contract started
  from a contact, or from an offer that was not complete, is completed first and signed later.
  When one exists and the contract changed since: `test_kan955_document_says_what_was_signed.py`.

A document the Betrieb's standard text cannot fill (A-RULE-4), or that lacks a legal text every
contract states (KAN-1329), never stops a contract from being created; it holds the signing, before
anything is reserved."""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.errors import ConflictError, UnprocessableEntityError
from app.core.i18n import format_date_ch
from app.core.outbox_model import OutboxMessage
from app.inventory.models.stock_item import ReservationState, StockItem
from app.platform.documents.models.standard_text import StandardText
from app.platform.public import StandardTextAppliesTo, StandardTextSlot
from app.sales.models.contract import ContractStatus, SalesContract
from app.sales.models.deal import SalesDeal
from app.sales.models.document import SalesDocument
from app.sales.models.version import SalesContractVersion, VersionKind
from app.sales.schemas.contract import ContractUpdate
from app.sales.schemas.offer import OfferUpdate
from app.sales.services import contract as contract_service
from app.sales.services.contract import confirm_contract, create_contract, update_contract
from app.sales.services.offer import create_offer, update_offer
from tests.sales.test_sales_lifecycle_reservation import _contact, _dealership, _session_factory
from tests.sales.test_sales_offer_contract_api import _bearer, _buyer, _create_dealership, _token
from tests.sales.test_sales_offer_refinements import _stock_item
from tests.sales.test_sales_offer_standard_texts import _own_default_footer

ACTOR = uuid.uuid4()


def _offer(db_session, tenant_id, group_id, *, buyer=True, price: Decimal | None = Decimal("38000.00")):
    offer = create_offer(db_session, tenant_id=tenant_id, actor_id=ACTOR)
    data = {"vehicle_source": "manual", "vehicle_label": "VW Golf GTI", "manual_base_price": price}
    if buyer:
        data["contact_id"] = _contact(db_session, group_id).id
    return update_offer(db_session, offer=offer, group_id=group_id, data=OfferUpdate(**data), actor_id=ACTOR)


def _documents(db_session, contract) -> list[SalesDocument]:
    db_session.expire_all()
    return list(
        db_session.scalars(
            select(SalesDocument).where(SalesDocument.owner_id == contract.id).order_by(SalesDocument.version)
        )
    )


def _versions(db_session, contract) -> list[tuple[int, VersionKind, uuid.UUID | None]]:
    rows = db_session.scalars(
        select(SalesContractVersion)
        .where(SalesContractVersion.contract_id == contract.id)
        .order_by(SalesContractVersion.version_number)
    )
    return [(row.version_number, row.kind, row.document_id) for row in rows]


def _terms(db_session, contract, kind: VersionKind) -> dict[str, dict[str, str]]:
    """The legal texts of the contract's newest version of that kind (KAN-1329)."""

    return db_session.scalars(
        select(SalesContractVersion.terms)
        .where(SalesContractVersion.contract_id == contract.id, SalesContractVersion.kind == kind)
        .order_by(SalesContractVersion.version_number.desc())
    ).first()


def _deal(db_session, contract) -> SalesDeal:
    return db_session.scalars(select(SalesDeal).where(SalesDeal.contract_id == contract.id)).one()


def _confirm(db_session, engine, contract, group_id, **extra) -> SalesContract:
    return confirm_contract(
        db_session, contract=contract, group_id=group_id, actor_id=ACTOR, session_factory=_session_factory(engine),
        **extra,
    )


def _from_a_contact(db_session, tenant_id, group_id) -> SalesContract:
    return create_contract(
        db_session, tenant_id=tenant_id, offer=None, actor_id=ACTOR, group_id=group_id,
        contact_id=_contact(db_session, group_id).id,
    )


def _complete(db_session, contract, group_id, **changes) -> SalesContract:
    data = {"vehicle_source": "manual", "vehicle_label": "VW Golf GTI", "manual_base_price": Decimal("38000.00")}
    return update_contract(
        db_session, contract=contract, group_id=group_id, actor_id=ACTOR, data=ContractUpdate(**{**data, **changes})
    )


# --- at creation -------------------------------------------------------------------------------------


def test_a_contract_from_a_complete_offer_has_its_document_at_once(db_session):
    dealership, group_id = _dealership(db_session), uuid.uuid4()

    contract = create_contract(
        db_session, tenant_id=dealership.id, offer=_offer(db_session, dealership.id, group_id), actor_id=ACTOR
    )

    [document] = _documents(db_session, contract)
    assert (document.version, document.rendered_by, document.correspondence_language) == (1, ACTOR, "de")
    printed = str(document.content_definition)
    assert contract.contract_number in printed
    assert "VW Golf GTI" in printed and "Didier Perrin" in printed
    # As «Dokument generieren» writes it: a version beside it (FR-S-13), counted on the deal row.
    assert _versions(db_session, contract) == [(1, VersionKind.GENERATED, document.id)]
    assert _deal(db_session, contract).documents_count == 1


@pytest.mark.parametrize("missing", [{"buyer": False}, {"price": None}])
def test_an_incomplete_offers_contract_is_made_without_one(db_session, missing):
    """No buyer to address it to, or a car nobody priced yet (which builds to CHF 0.00): nothing
    to print. The contract is made all the same."""

    dealership, group_id = _dealership(db_session), uuid.uuid4()

    contract = create_contract(
        db_session, tenant_id=dealership.id, offer=_offer(db_session, dealership.id, group_id, **missing),
        actor_id=ACTOR,
    )

    assert contract.status == ContractStatus.PENDING
    assert _documents(db_session, contract) == []
    assert _versions(db_session, contract) == []


def test_a_contract_started_from_a_contact_has_nothing_to_print_yet(db_session):
    dealership, group_id = _dealership(db_session), uuid.uuid4()

    contract = _from_a_contact(db_session, dealership.id, group_id)

    assert _documents(db_session, contract) == []


def test_the_document_is_listed_after_the_create_over_http(client):
    dealership_id = _create_dealership(client)
    token = _token(is_dealer_manager=True, tenant_id=uuid.UUID(dealership_id))
    offer = client.post("/v1/sales/offers", headers=_bearer(token)).json()
    changed = client.patch(
        f"/v1/sales/offers/{offer['id']}",
        json={
            "contactId": _buyer(client, token)["id"], "vehicleSource": "manual", "vehicleLabel": "VW Golf GTI",
            "manualBasePrice": "38000.00",
        },
        headers={**_bearer(token), "If-Match": str(offer["version"])},
    )
    assert changed.status_code == 200, changed.text

    contract = client.post("/v1/sales/contracts", json={"offerId": offer["id"]}, headers=_bearer(token))
    assert contract.status_code == 201, contract.text

    listed = client.get(f"/v1/sales/contracts/{contract.json()['id']}/documents", headers=_bearer(token))
    assert [row["version"] for row in listed.json()["items"]] == [1]


# --- at confirmation ---------------------------------------------------------------------------------


def test_a_contract_completed_later_gets_its_document_with_the_signature(db_session, engine):
    """C-000002 on staging: confirmed, and nothing was ever printed."""

    dealership, group_id = _dealership(db_session), uuid.uuid4()
    contract = _complete(db_session, _from_a_contact(db_session, dealership.id, group_id), group_id)
    assert _documents(db_session, contract) == []

    contract = _confirm(db_session, engine, contract, group_id, delivery_date=dt.date(2027, 2, 3))

    assert contract.status == ContractStatus.CONFIRMED
    [document] = _documents(db_session, contract)
    # The delivery day «Vertrag bestätigen» names is on the paper it writes.
    assert format_date_ch(dt.date(2027, 2, 3)) in str(document.content_definition)
    # The document's version first: the contract's last version is the signed one (FR-S-13).
    assert _versions(db_session, contract) == [
        (1, VersionKind.GENERATED, document.id),
        (2, VersionKind.CONFIRMED, None),
    ]
    assert _deal(db_session, contract).documents_count == 1


def test_an_unchanged_contract_that_has_a_document_gets_no_second_one_at_confirmation(db_session, engine):
    dealership, group_id = _dealership(db_session), uuid.uuid4()
    contract = create_contract(
        db_session, tenant_id=dealership.id, offer=_offer(db_session, dealership.id, group_id), actor_id=ACTOR
    )
    [at_creation] = _documents(db_session, contract)

    contract = _confirm(db_session, engine, contract, group_id)

    assert [row.id for row in _documents(db_session, contract)] == [at_creation.id]
    assert [kind for _, kind, _ in _versions(db_session, contract)] == [VersionKind.GENERATED, VersionKind.CONFIRMED]


def test_a_signing_that_fails_leaves_no_document_behind(db_session, engine, monkeypatch):
    dealership, group_id = _dealership(db_session), uuid.uuid4()
    contract = _complete(db_session, _from_a_contact(db_session, dealership.id, group_id), group_id)

    def fails(*args, **kwargs):
        raise RuntimeError("the signing failed")

    monkeypatch.setattr(contract_service, "confirmed_payload", fails)
    with pytest.raises(RuntimeError, match="the signing failed"):
        _confirm(db_session, engine, contract, group_id)

    assert _documents(db_session, contract) == []
    assert _versions(db_session, contract) == []
    assert db_session.get(SalesContract, contract.id).status == ContractStatus.PENDING


# --- a standard text that cannot be filled (A-RULE-4) --------------------------------------------------


def test_a_footer_that_cannot_be_filled_holds_the_signing_but_not_the_contract(db_session, engine):
    """The Betrieb's own contract footer names the seller, and the contract has none."""

    dealership, group_id = _dealership(db_session), uuid.uuid4()
    footer = _own_default_footer(
        db_session, dealership, applies_to=StandardTextAppliesTo.CONTRACT, code="contract.footer.own",
        body="Ihr Verkäufer: {{user.full_name}}",
    )
    item = _stock_item(db_session, dealership.id, with_option=False)
    offer = _offer(db_session, dealership.id, group_id)
    offer = update_offer(
        db_session, offer=offer, group_id=group_id, actor_id=ACTOR,
        data=OfferUpdate(vehicle_source="stock", stock_item_id=item.id, vehicle_label=item.vehicle_label),
    )

    contract = create_contract(db_session, tenant_id=dealership.id, offer=offer, actor_id=ACTOR)
    assert contract.owner_label is None
    assert _documents(db_session, contract) == []

    with pytest.raises(UnprocessableEntityError) as refused:
        _confirm(db_session, engine, contract, group_id)

    assert refused.value.details["reason"] == "standard_text_placeholder_unresolved"
    db_session.expire_all()
    assert db_session.get(SalesContract, contract.id).status == ContractStatus.PENDING
    # Refused before the car was reserved, not after and undone.
    assert db_session.get(StockItem, item.id).reservation_state == ReservationState.NONE
    assert not db_session.scalars(
        select(OutboxMessage).where(
            OutboxMessage.aggregate_id == item.id, OutboxMessage.event_type == "inventory.stock_item.reserved"
        )
    ).all()

    footer.body = "Vielen Dank für Ihr Vertrauen."
    db_session.commit()
    contract = _confirm(db_session, engine, db_session.get(SalesContract, contract.id), group_id)
    [document] = _documents(db_session, contract)
    assert document.content_definition["footer_text"] == "Vielen Dank für Ihr Vertrauen."


@pytest.mark.parametrize("slot", [StandardTextSlot.TITLE_RETENTION, StandardTextSlot.GENERAL_TERMS])
def test_a_legal_text_the_betrieb_lacks_holds_the_signing_but_not_the_contract(db_session, engine, slot):
    """KAN-1329: the reservation of ownership and the general terms are always on the contract. A
    Betrieb without one makes its contract, as before, and signs it once it has the text again."""

    dealership, group_id = _dealership(db_session), uuid.uuid4()
    rows = db_session.scalars(select(StandardText).where(StandardText.slot == slot)).all()
    assert rows
    for row in rows:
        row.active = False
    db_session.commit()
    item = _stock_item(db_session, dealership.id, with_option=False)
    offer = update_offer(
        db_session, offer=_offer(db_session, dealership.id, group_id), group_id=group_id, actor_id=ACTOR,
        data=OfferUpdate(vehicle_source="stock", stock_item_id=item.id, vehicle_label=item.vehicle_label),
    )

    contract = create_contract(db_session, tenant_id=dealership.id, offer=offer, actor_id=ACTOR)
    assert contract.status == ContractStatus.PENDING
    assert _documents(db_session, contract) == [] and _versions(db_session, contract) == []

    with pytest.raises(ConflictError) as refused:
        _confirm(db_session, engine, contract, group_id)
    assert refused.value.details == {"reason": "contract_text_missing", "slot": slot.value}
    db_session.expire_all()
    assert db_session.get(SalesContract, contract.id).status == ContractStatus.PENDING
    assert db_session.get(StockItem, item.id).reservation_state == ReservationState.NONE

    for row in db_session.scalars(select(StandardText).where(StandardText.slot == slot)):
        row.active = True
    db_session.commit()
    contract = _confirm(db_session, engine, db_session.get(SalesContract, contract.id), group_id)
    [document] = _documents(db_session, contract)
    assert slot.value in _terms(db_session, contract, VersionKind.CONFIRMED)
    assert _terms(db_session, contract, VersionKind.CONFIRMED)[slot.value]["text"] in str(document.content_definition)
