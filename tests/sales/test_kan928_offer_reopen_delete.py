"""KAN-928 PR-2 (FR-S-10) — «Wieder öffnen» and «Löschen» on a cancelled offer.

A reopen gives the offer back the status it was cancelled from (a sent offer
as sent, a draft as a draft), audited and stated as `sales.offer.reopened`; the
buyer is held to the attach rules again. A delete is soft: the row stays, every
read is a 404, the Sales list row goes; an offer a contract was made from is
kept with that contract. Both take If-Match, both are tenant-scoped (404)."""

import uuid

from app.contact.schemas.contact import ContactUpdate
from app.contact.services.contact import update_contact
from app.contact.services.contact_common import get_contact_or_404
from app.core.audit_model import AuditEvent
from app.core.outbox_model import OutboxMessage
from app.sales.models.deal import SalesDeal
from app.sales.models.offer import OfferStatus, SalesOffer
from tests.identity_support import create_dealership, create_user
from tests.sales.test_sales_owner import _as, _buyer
from tests.sales.test_sales_seller_only_write import _open_unassigned_offer
from tests.token_support import dealer_group_of


def _cancel(client, user: dict, offer: dict) -> dict:
    response = client.post(
        f"/v1/sales/offers/{offer['id']}/cancel",
        json={"reason": "Kunde hat abgesagt"},
        headers={**_as(user), "If-Match": str(offer["version"])},
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "cancelled"
    return response.json()


def _reopen(client, user: dict, offer: dict, version: int | None = None):
    return client.post(
        f"/v1/sales/offers/{offer['id']}/reopen",
        headers={**_as(user), "If-Match": str(offer["version"] if version is None else version)},
    )


def _delete(client, user: dict, offer: dict, version: int | None = None):
    return client.delete(
        f"/v1/sales/offers/{offer['id']}",
        headers={**_as(user), "If-Match": str(offer["version"] if version is None else version)},
    )


def _events(db_session, offer: dict, event_type: str) -> list[OutboxMessage]:
    return (
        db_session.query(OutboxMessage)
        .filter_by(aggregate_id=uuid.UUID(offer["id"]), event_type=event_type)
        .all()
    )


def _audit(db_session, offer: dict, action: str) -> list[AuditEvent]:
    return db_session.query(AuditEvent).filter_by(entity_id=uuid.UUID(offer["id"]), action=action).all()


def test_a_cancelled_sent_offer_reopens_as_sent_audited_and_stated(client, db_session):
    seller = create_user(client, create_dealership(client))
    offer = _open_unassigned_offer(client, db_session, seller)
    cancelled = _cancel(client, seller, offer)

    response = _reopen(client, seller, cancelled)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "open"
    assert body["cancelledReason"] is None
    assert body["version"] == cancelled["version"] + 1
    [audit] = _audit(db_session, offer, "sales_offer_reopened")
    assert audit.before["status"] == "cancelled" and audit.after == {"status": "open"}
    assert audit.actor_id == uuid.UUID(seller["id"])
    [event] = _events(db_session, offer, "sales.offer.reopened")
    assert event.payload == {"offerNumber": offer["offerNumber"], "status": "open"}
    deal = db_session.get(SalesDeal, uuid.UUID(offer["id"]))
    db_session.refresh(deal)
    assert deal.status == "open"


def test_a_cancelled_draft_reopens_as_a_draft(client, db_session):
    seller = create_user(client, create_dealership(client))
    draft = client.post("/v1/sales/offers", headers=_as(seller)).json()
    cancelled = _cancel(client, seller, draft)

    response = _reopen(client, seller, cancelled)

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "draft"


def test_an_offer_cancelled_before_the_status_was_recorded_reopens_as_a_draft(client, db_session):
    seller = create_user(client, create_dealership(client))
    offer = _open_unassigned_offer(client, db_session, seller)
    cancelled = _cancel(client, seller, offer)
    stored = db_session.get(SalesOffer, uuid.UUID(offer["id"]))
    db_session.refresh(stored)
    stored.status_before_cancel = None  # as every offer cancelled before KAN-928
    db_session.commit()

    response = _reopen(client, seller, cancelled)

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "draft"


def test_reopen_refuses_an_offer_that_is_not_cancelled(client, db_session):
    seller = create_user(client, create_dealership(client))
    offer = _open_unassigned_offer(client, db_session, seller)

    response = _reopen(client, seller, offer)

    assert response.status_code == 409, response.text
    details = response.json()["error"]["details"]
    assert details["reason"] == "offer_not_cancelled" and details["status"] == "open"
    assert _events(db_session, offer, "sales.offer.reopened") == []


def test_reopen_and_delete_take_if_match(client, db_session):
    seller = create_user(client, create_dealership(client))
    cancelled = _cancel(client, seller, _open_unassigned_offer(client, db_session, seller))

    missing = client.post(f"/v1/sales/offers/{cancelled['id']}/reopen", headers=_as(seller))
    assert missing.status_code == 400, missing.text
    stale = _reopen(client, seller, cancelled, version=cancelled["version"] - 1)
    assert stale.status_code == 409, stale.text
    assert stale.json()["error"]["details"]["currentVersion"] == cancelled["version"]

    missing_delete = client.delete(f"/v1/sales/offers/{cancelled['id']}", headers=_as(seller))
    assert missing_delete.status_code == 400, missing_delete.text
    stale_delete = _delete(client, seller, cancelled, version=cancelled["version"] - 1)
    assert stale_delete.status_code == 409, stale_delete.text
    assert client.get(f"/v1/sales/offers/{cancelled['id']}", headers=_as(seller)).status_code == 200


def test_reopen_refuses_a_buyer_who_became_do_not_contact(client, db_session):
    seller = create_user(client, create_dealership(client))
    buyer = _buyer(client, seller)
    draft = client.post("/v1/sales/offers", headers=_as(seller)).json()
    attached = client.patch(
        f"/v1/sales/offers/{draft['id']}",
        json={"contactId": buyer["id"]},
        headers={**_as(seller), "If-Match": str(draft["version"])},
    )
    assert attached.status_code == 200, attached.text
    cancelled = _cancel(client, seller, attached.json())
    group_id = uuid.UUID(str(dealer_group_of(seller["dealershipId"])))
    contact = get_contact_or_404(db_session, group_id, uuid.UUID(buyer["id"]))
    update_contact(
        db_session, contact=contact, data=ContactUpdate(lifecycle_status="do_not_contact"),
        actor_id=uuid.uuid4(), acting_dealership_id=None, dealership_id=uuid.UUID(seller["dealershipId"]),
    )

    response = _reopen(client, seller, cancelled)

    assert response.status_code == 409, response.text
    assert response.json()["error"]["details"]["reason"] == "contact_do_not_contact"
    stored = db_session.get(SalesOffer, uuid.UUID(draft["id"]))
    db_session.refresh(stored)
    assert stored.status == OfferStatus.CANCELLED


def test_another_betriebs_offer_is_a_404_for_reopen_and_delete(client, db_session):
    seller = create_user(client, create_dealership(client))
    stranger = create_user(client, create_dealership(client))
    cancelled = _cancel(client, seller, _open_unassigned_offer(client, db_session, seller))

    assert _reopen(client, stranger, cancelled).status_code == 404
    assert _delete(client, stranger, cancelled).status_code == 404
    stored = db_session.get(SalesOffer, uuid.UUID(cancelled["id"]))
    db_session.refresh(stored)
    assert stored.status == OfferStatus.CANCELLED and stored.deleted_at is None


def test_a_deleted_offer_is_kept_but_gone_from_every_read_and_the_list(client, db_session):
    seller = create_user(client, create_dealership(client))
    cancelled = _cancel(client, seller, _open_unassigned_offer(client, db_session, seller))
    assert db_session.get(SalesDeal, uuid.UUID(cancelled["id"])) is not None

    response = _delete(client, seller, cancelled)

    assert response.status_code == 204, response.text
    assert client.get(f"/v1/sales/offers/{cancelled['id']}", headers=_as(seller)).status_code == 404
    assert _reopen(client, seller, {**cancelled, "version": cancelled["version"] + 1}).status_code == 404
    listed = client.get("/v1/sales/offers", headers=_as(seller)).json()["items"]
    assert cancelled["id"] not in {item["id"] for item in listed}
    deals = client.get("/v1/sales/deals", headers=_as(seller)).json()["items"]
    assert cancelled["id"] not in {item["id"] for item in deals}
    db_session.expire_all()
    assert db_session.get(SalesDeal, uuid.UUID(cancelled["id"])) is None
    stored = db_session.get(SalesOffer, uuid.UUID(cancelled["id"]))
    assert stored is not None and stored.deleted_at is not None  # soft: the row stays
    assert stored.updated_by == uuid.UUID(seller["id"])
    [audit] = _audit(db_session, cancelled, "sales_offer_deleted")
    assert audit.actor_id == uuid.UUID(seller["id"])
    [event] = _events(db_session, cancelled, "sales.offer.deleted")
    assert event.payload == {"offerNumber": cancelled["offerNumber"]}


def test_delete_refuses_an_offer_that_is_not_cancelled(client, db_session):
    seller = create_user(client, create_dealership(client))
    offer = _open_unassigned_offer(client, db_session, seller)

    response = _delete(client, seller, offer)

    assert response.status_code == 409, response.text
    assert response.json()["error"]["details"]["reason"] == "offer_not_cancelled"
    assert client.get(f"/v1/sales/offers/{offer['id']}", headers=_as(seller)).status_code == 200


def test_delete_refuses_an_offer_a_contract_was_made_from(client, db_session):
    """A contract, cancelled or not, is kept ten years and names its offer."""

    seller = create_user(client, create_dealership(client))
    offer = _open_unassigned_offer(client, db_session, seller)
    contract = client.post("/v1/sales/contracts", json={"offerId": offer["id"]}, headers=_as(seller)).json()
    cancelled_contract = client.post(
        f"/v1/sales/contracts/{contract['id']}/cancel",
        json={"reason": "Kunde verzichtet"},
        headers={**_as(seller), "If-Match": str(contract["version"])},
    )
    assert cancelled_contract.status_code == 200, cancelled_contract.text
    current = client.get(f"/v1/sales/offers/{offer['id']}", headers=_as(seller)).json()
    cancelled = _cancel(client, seller, current)

    response = _delete(client, seller, cancelled)

    assert response.status_code == 409, response.text
    details = response.json()["error"]["details"]
    assert details["reason"] == "offer_has_contract_record"
    assert details["contractNumber"] == contract["contractNumber"]


def test_a_reopened_offer_whose_seller_has_left_goes_to_the_unassigned_queue(client, db_session):
    dealership = create_dealership(client)
    seller = create_user(client, dealership)
    manager = create_user(client, dealership)
    draft = client.post("/v1/sales/offers", headers=_as(seller)).json()
    assert draft["ownerUserId"] == seller["id"]
    cancelled = _cancel(client, seller, draft)
    from app.platform.identity.models.user import User, UserStatus

    leaver = db_session.get(User, uuid.UUID(seller["id"]))
    leaver.status = UserStatus.DEACTIVATED
    db_session.commit()

    response = _reopen(client, manager, cancelled)

    assert response.status_code == 200, response.text
    assert response.json()["ownerUserId"] is None and response.json()["ownerLabel"] is None
