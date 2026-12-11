"""KAN-928 (FR-S-10) — «Wieder öffnen» on a cancelled contract.

Anto, 2026-12-11, option 1: only a contract cancelled **before signing**
reopens, back to pending; one signed and then cancelled stays closed
(`contract_signed_before_cancel`). The reopen takes If-Match, is audited and
stated as `sales.contract.reopened`; its offer must be free (no other live
contract, not cancelled), the buyer is held to the attach rules again, a
trade-in valuation is carried as pending again, and every later fact of the
contract carries its `reopenCount`."""

import uuid

import pytest
from sqlalchemy import select

from app.contact.schemas.contact import ContactUpdate
from app.contact.services.contact import update_contact
from app.contact.services.contact_common import get_contact_or_404
from app.core.audit_model import AuditEvent
from app.core.errors import ConflictError
from app.core.outbox_model import OutboxMessage
from app.sales.models.contract import ContractStatus, SalesContract
from app.sales.models.deal import SalesDeal
from app.sales.models.offer import SalesOffer
from app.sales.services.contract import cancel_contract, confirm_contract, create_contract
from app.sales.services.contract_reopen import reopen_contract
from app.sales.services.offer import cancel_offer
from app.valuation.models.contract_carry import ContractCarryState, ValuationContractCarry
from tests.identity_support import create_dealership, create_user
from tests.sales.test_sales_lifecycle_reservation import _dealership, _session_factory
from tests.sales.test_sales_owner import _as, _buyer
from tests.sales.test_sales_seller_only_write import _open_unassigned_offer
from tests.sales.test_sales_trade_in_valuation_use import _trade_in_contract, _valuation
from tests.token_support import dealer_group_of

# --- over the API ---------------------------------------------------------------------


def _contract_from(client, seller: dict, offer: dict) -> dict:
    response = client.post("/v1/sales/contracts", json={"offerId": offer["id"]}, headers=_as(seller))
    assert response.status_code == 201, response.text
    return response.json()


def _cancel(client, seller: dict, contract: dict) -> dict:
    response = client.post(
        f"/v1/sales/contracts/{contract['id']}/cancel",
        json={"reason": "Kunde verzichtet"},
        headers={**_as(seller), "If-Match": str(contract["version"])},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _reopen(client, seller: dict, contract: dict, version: int | None = None):
    return client.post(
        f"/v1/sales/contracts/{contract['id']}/reopen",
        headers={**_as(seller), "If-Match": str(contract["version"] if version is None else version)},
    )


def _events(db_session, contract_id, event_type: str) -> list[OutboxMessage]:
    return list(
        db_session.scalars(
            select(OutboxMessage).where(
                OutboxMessage.aggregate_id == uuid.UUID(str(contract_id)), OutboxMessage.event_type == event_type
            )
        ).all()
    )


def test_a_contract_cancelled_before_signing_reopens_as_pending_audited_and_stated(client, db_session):
    seller = create_user(client, create_dealership(client))
    offer = _open_unassigned_offer(client, db_session, seller)
    cancelled = _cancel(client, seller, _contract_from(client, seller, offer))
    assert client.get(f"/v1/sales/offers/{offer['id']}", headers=_as(seller)).json()["liveContractId"] is None

    response = _reopen(client, seller, cancelled)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "pending"
    assert body["cancelledReason"] is None
    assert body["version"] == cancelled["version"] + 1
    assert body["contractNumber"] == cancelled["contractNumber"]
    [audit] = db_session.scalars(
        select(AuditEvent).where(
            AuditEvent.entity_id == uuid.UUID(body["id"]), AuditEvent.action == "sales_contract_reopened"
        )
    ).all()
    assert audit.before == {"status": "cancelled", "cancelledReason": "Kunde verzichtet"}
    assert audit.after == {"status": "pending", "reopenCount": 1}
    assert audit.actor_id == uuid.UUID(seller["id"])
    [event] = _events(db_session, body["id"], "sales.contract.reopened")
    assert event.payload == {
        "contractId": body["id"],
        "contractNumber": body["contractNumber"],
        "reopenCount": 1,
        "status": "pending",
    }
    # The offer is bound to it again (read-only, KAN-408), and the deal row
    # follows the live contract.
    read = client.get(f"/v1/sales/offers/{offer['id']}", headers=_as(seller)).json()
    assert read["liveContractId"] == body["id"]
    deal = db_session.get(SalesDeal, uuid.UUID(offer["id"]))
    db_session.refresh(deal)
    assert deal.status == "pending"
    # And the reopened contract can be cancelled again — a fact of its
    # second life.
    again = _cancel(client, seller, body)
    [first, second] = sorted(
        _events(db_session, body["id"], "sales.contract.cancelled"), key=lambda m: m.payload["reopenCount"]
    )
    assert (first.payload["reopenCount"], second.payload["reopenCount"]) == (0, 1)
    assert again["status"] == "cancelled"


def test_reopen_refuses_a_contract_that_is_not_cancelled(client, db_session):
    seller = create_user(client, create_dealership(client))
    contract = _contract_from(client, seller, _open_unassigned_offer(client, db_session, seller))

    response = _reopen(client, seller, contract)

    assert response.status_code == 409, response.text
    details = response.json()["error"]["details"]
    assert details == {"reason": "contract_not_cancelled", "status": "pending"}
    assert _events(db_session, contract["id"], "sales.contract.reopened") == []


def test_reopen_takes_if_match(client, db_session):
    seller = create_user(client, create_dealership(client))
    cancelled = _cancel(client, seller, _contract_from(client, seller, _open_unassigned_offer(client, db_session, seller)))

    missing = client.post(f"/v1/sales/contracts/{cancelled['id']}/reopen", headers=_as(seller))
    assert missing.status_code == 400, missing.text
    stale = _reopen(client, seller, cancelled, version=cancelled["version"] - 1)
    assert stale.status_code == 409, stale.text
    assert stale.json()["error"]["details"]["currentVersion"] == cancelled["version"]
    assert client.get(f"/v1/sales/contracts/{cancelled['id']}", headers=_as(seller)).json()["status"] == "cancelled"


def test_another_betriebs_contract_is_a_404(client, db_session):
    seller = create_user(client, create_dealership(client))
    stranger = create_user(client, create_dealership(client))
    cancelled = _cancel(client, seller, _contract_from(client, seller, _open_unassigned_offer(client, db_session, seller)))

    assert _reopen(client, stranger, cancelled).status_code == 404
    stored = db_session.get(SalesContract, uuid.UUID(cancelled["id"]))
    db_session.refresh(stored)
    assert stored.status == ContractStatus.CANCELLED and stored.reopen_count == 0


def test_reopen_refuses_while_the_offer_has_another_live_contract(client, db_session):
    seller = create_user(client, create_dealership(client))
    offer = _open_unassigned_offer(client, db_session, seller)
    cancelled = _cancel(client, seller, _contract_from(client, seller, offer))
    second = _contract_from(client, seller, offer)  # a cancelled contract frees its offer

    response = _reopen(client, seller, cancelled)

    assert response.status_code == 409, response.text
    details = response.json()["error"]["details"]
    assert details == {"reason": "offer_already_contracted", "contractNumber": second["contractNumber"]}


def test_reopen_refuses_when_the_offer_was_cancelled_since(client, db_session):
    seller = create_user(client, create_dealership(client))
    offer = _open_unassigned_offer(client, db_session, seller)
    cancelled = _cancel(client, seller, _contract_from(client, seller, offer))
    stored_offer = db_session.get(SalesOffer, uuid.UUID(offer["id"]))
    db_session.refresh(stored_offer)
    cancel_offer(db_session, offer=stored_offer, reason="Kunde weg", actor_id=None)

    response = _reopen(client, seller, cancelled)

    assert response.status_code == 409, response.text
    assert response.json()["error"]["details"] == {"reason": "offer_cancelled", "offerNumber": offer["offerNumber"]}


def test_reopen_refuses_a_buyer_who_became_do_not_contact(client, db_session):
    seller = create_user(client, create_dealership(client))
    buyer = _buyer(client, seller)
    contract = client.post("/v1/sales/contracts", json={"contactId": buyer["id"]}, headers=_as(seller))
    assert contract.status_code == 201, contract.text
    cancelled = _cancel(client, seller, contract.json())
    group_id = uuid.UUID(str(dealer_group_of(seller["dealershipId"])))
    update_contact(
        db_session,
        contact=get_contact_or_404(db_session, group_id, uuid.UUID(buyer["id"])),
        data=ContactUpdate(lifecycle_status="do_not_contact"),
        actor_id=uuid.uuid4(),
        acting_dealership_id=None,
        dealership_id=uuid.UUID(seller["dealershipId"]),
    )

    response = _reopen(client, seller, cancelled)

    assert response.status_code == 409, response.text
    assert response.json()["error"]["details"]["reason"] == "contact_do_not_contact"
    stored = db_session.get(SalesContract, uuid.UUID(cancelled["id"]))
    db_session.refresh(stored)
    assert stored.status == ContractStatus.CANCELLED


# --- the signed contract, the valuation, the confirmation ------------------------------


def test_a_contract_signed_and_then_cancelled_stays_closed(db_session, engine):
    """Anto's option 1: a signed contract that was cancelled is not reopened;
    the seller makes a new contract from the freed offer."""

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    contract, _item = _trade_in_contract(db_session, dealership.id, group_id, _valuation(db_session, dealership.id, group_id))
    signed = confirm_contract(
        db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(), session_factory=_session_factory(engine)
    )
    cancelled = cancel_contract(
        db_session, contract=signed, reason="Rücktritt", actor_id=None, session_factory=_session_factory(engine)
    )

    with pytest.raises(ConflictError) as refused:
        reopen_contract(
            db_session, contract=cancelled, version_seen=cancelled.version, group_id=group_id, actor_id=None,
            session_factory=_session_factory(engine),
        )

    assert refused.value.details == {"reason": "contract_signed_before_cancel"}
    db_session.rollback()
    db_session.refresh(cancelled)
    assert cancelled.status == ContractStatus.CANCELLED and cancelled.reopen_count == 0


def _carry(db_session, valuation_id, contract_id) -> ContractCarryState:
    db_session.expire_all()
    return db_session.scalars(
        select(ValuationContractCarry.state).where(
            ValuationContractCarry.valuation_id == valuation_id, ValuationContractCarry.contract_id == contract_id
        )
    ).one()


def test_a_reopened_contract_carries_its_trade_in_valuation_again_and_can_be_signed(db_session, engine):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    valuation = _valuation(db_session, dealership.id, group_id)
    contract, _item = _trade_in_contract(db_session, dealership.id, group_id, valuation)
    cancelled = cancel_contract(
        db_session, contract=contract, reason="Später", actor_id=None, session_factory=_session_factory(engine)
    )
    assert _carry(db_session, valuation.id, contract.id) == ContractCarryState.RELEASED

    reopened = reopen_contract(
        db_session, contract=cancelled, version_seen=cancelled.version, group_id=group_id, actor_id=None,
        session_factory=_session_factory(engine),
    )

    assert (reopened.status, reopened.reopen_count) == (ContractStatus.PENDING, 1)
    assert _carry(db_session, valuation.id, contract.id) == ContractCarryState.PENDING

    signed = confirm_contract(
        db_session, contract=reopened, group_id=group_id, actor_id=uuid.uuid4(), session_factory=_session_factory(engine)
    )

    assert signed.status == ContractStatus.CONFIRMED
    assert _carry(db_session, valuation.id, contract.id) == ContractCarryState.SIGNED
    [confirmed] = _events(db_session, contract.id, "sales.contract.confirmed")
    assert confirmed.payload["reopenCount"] == 1


def test_a_contract_without_an_offer_reopens_without_one(db_session, engine):
    dealership = _dealership(db_session)
    contract = create_contract(db_session, tenant_id=dealership.id, offer=None, actor_id=uuid.uuid4())
    cancelled = cancel_contract(
        db_session, contract=contract, reason="Doppelt", actor_id=None, session_factory=_session_factory(engine)
    )

    reopened = reopen_contract(
        db_session, contract=cancelled, version_seen=cancelled.version, group_id=uuid.uuid4(), actor_id=None,
        session_factory=_session_factory(engine),
    )

    assert reopened.status == ContractStatus.PENDING and reopened.offer_id is None


def test_the_deal_row_says_whether_its_contract_was_signed(client, db_session, engine):
    """The Sales list disables «Wieder öffnen» on a contract signed and then
    cancelled before the click (ADR-061): the row carries the signature."""

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    contract, _item = _trade_in_contract(db_session, dealership.id, group_id, _valuation(db_session, dealership.id, group_id))
    deal_id = contract.offer_id
    db_session.expire_all()
    assert db_session.get(SalesDeal, deal_id).contract_signed_at is None

    signed = confirm_contract(
        db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(), session_factory=_session_factory(engine)
    )

    db_session.expire_all()
    assert db_session.get(SalesDeal, deal_id).contract_signed_at == signed.signed_at


def test_an_offers_own_row_names_no_signature(client, db_session):
    seller = create_user(client, create_dealership(client))
    offer = _open_unassigned_offer(client, db_session, seller)
    cancelled = _cancel(client, seller, _contract_from(client, seller, offer))
    assert cancelled["status"] == "cancelled"

    rows = client.get("/v1/sales/deals", headers=_as(seller)).json()["items"]

    [row] = [r for r in rows if r["id"] == offer["id"]]
    assert row["entityType"] == "offer" and row["contractSignedAt"] is None


# --- the seller, the merged buyer, the deleted offer, the moved price -------------------


def _deactivate(db_session, user: dict) -> None:
    from app.platform.identity.models.user import User, UserStatus

    db_session.get(User, uuid.UUID(user["id"])).status = UserStatus.DEACTIVATED
    db_session.commit()


def _contract_for_buyer(client, seller: dict, buyer: dict) -> dict:
    response = client.post("/v1/sales/contracts", json={"contactId": buyer["id"]}, headers=_as(seller))
    assert response.status_code == 201, response.text
    return response.json()


def test_a_reopened_contract_whose_seller_has_left_goes_to_the_unassigned_queue(client, db_session):
    """sales.md: a leaver's pending contracts go to the unassigned queue."""

    dealership = create_dealership(client)
    seller = create_user(client, dealership)
    manager = create_user(client, dealership)
    contract = _contract_for_buyer(client, seller, _buyer(client, seller))
    assert contract["ownerUserId"] == seller["id"]
    cancelled = _cancel(client, seller, contract)
    _deactivate(db_session, seller)

    response = _reopen(client, manager, cancelled)

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "pending"
    assert response.json()["ownerUserId"] is None and response.json()["ownerLabel"] is None


def test_a_reopened_contract_keeps_a_seller_who_is_still_here(client, db_session):
    seller = create_user(client, create_dealership(client))
    cancelled = _cancel(client, seller, _contract_for_buyer(client, seller, _buyer(client, seller)))

    response = _reopen(client, seller, cancelled)

    assert response.status_code == 200, response.text
    assert response.json()["ownerUserId"] == seller["id"]


def test_reopen_refuses_a_buyer_merged_into_another_contact(client, db_session):
    seller = create_user(client, create_dealership(client))
    buyer = _buyer(client, seller)
    survivor = _buyer(client, seller)
    cancelled = _cancel(client, seller, _contract_for_buyer(client, seller, buyer))
    merged = client.post(
        f"/v1/contacts/{buyer['id']}/merge",
        json={"duplicateOfContactId": survivor["id"]},
        headers={**_as(seller), "If-Match": str(buyer["version"])},
    )
    assert merged.status_code == 200, merged.text

    response = _reopen(client, seller, cancelled)

    assert response.status_code == 409, response.text
    details = response.json()["error"]["details"]
    assert details["reason"] == "contact_merged"
    assert details["mergedIntoContactId"] == survivor["id"]
    assert _events(db_session, cancelled["id"], "sales.contract.reopened") == []


def test_reopen_refuses_when_the_offer_is_gone(client, db_session):
    """`delete_offer` refuses an offer a contract was made from, so this is
    defensive: a deleted offer counts as cancelled."""

    from app.core.base import utcnow

    seller = create_user(client, create_dealership(client))
    offer = _open_unassigned_offer(client, db_session, seller)
    cancelled = _cancel(client, seller, _contract_from(client, seller, offer))
    stored_offer = db_session.get(SalesOffer, uuid.UUID(offer["id"]))
    stored_offer.deleted_at = utcnow()
    db_session.commit()

    response = _reopen(client, seller, cancelled)

    assert response.status_code == 409, response.text
    assert response.json()["error"]["details"]["reason"] == "offer_cancelled"


def test_a_reopened_contract_is_flagged_when_the_cars_price_moved_while_it_was_cancelled(db_session, engine):
    """ADR-115: Stock's `commercial_changed` flags open deals only; a reopened
    contract missed it while cancelled and is flagged now."""

    import datetime as dt
    from decimal import Decimal

    from sqlalchemy import update

    from app.inventory.models.stock_item import StockItem

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    contract, item = _trade_in_contract(db_session, dealership.id, group_id, _valuation(db_session, dealership.id, group_id))
    assert contract.vehicle_snapshot_frozen_at is not None
    cancelled = cancel_contract(
        db_session, contract=contract, reason="Später", actor_id=None, session_factory=_session_factory(engine)
    )
    two_hours_ago = dt.datetime.now(dt.UTC) - dt.timedelta(hours=2)
    db_session.execute(
        update(StockItem).where(StockItem.id == item.id).values(list_price=Decimal("35000.00"), updated_at=two_hours_ago)
    )
    db_session.execute(
        update(SalesContract)
        .where(SalesContract.id == contract.id)
        .values(vehicle_snapshot_frozen_at=two_hours_ago - dt.timedelta(hours=1))
    )
    db_session.commit()
    db_session.refresh(cancelled)
    assert cancelled.vehicle_changed_at is None

    reopened = reopen_contract(
        db_session, contract=cancelled, version_seen=cancelled.version, group_id=group_id, actor_id=None,
        session_factory=_session_factory(engine),
    )

    assert reopened.vehicle_changed_at is not None
    assert "listPrice" in reopened.vehicle_changed_fields
    db_session.expire_all()
    assert db_session.get(SalesDeal, contract.offer_id).vehicle_changed_at is not None
