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
    return db_session.query(OutboxMessage).filter_by(aggregate_id=uuid.UUID(offer["id"]), event_type=event_type).all()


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
    assert event.payload == {"offerId": offer["id"], "offerNumber": offer["offerNumber"], "status": "open"}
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
        db_session,
        contact=contact,
        data=ContactUpdate(lifecycle_status="do_not_contact"),
        actor_id=uuid.uuid4(),
        acting_dealership_id=None,
        dealership_id=uuid.UUID(seller["dealershipId"]),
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
    assert event.payload == {"offerId": cancelled["id"], "offerNumber": cancelled["offerNumber"]}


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


def _deactivate(db_session, user: dict) -> None:
    from app.platform.identity.models.user import User, UserStatus

    db_session.get(User, uuid.UUID(user["id"])).status = UserStatus.DEACTIVATED
    db_session.commit()


def test_a_reopened_sent_offer_whose_seller_has_left_goes_to_the_unassigned_queue(client, db_session):
    """sales.md: a leaver's open offers go to the unassigned queue."""

    dealership = create_dealership(client)
    seller = create_user(client, dealership)
    manager = create_user(client, dealership)
    offer = _open_unassigned_offer(client, db_session, seller)
    taken = client.patch(
        f"/v1/sales/offers/{offer['id']}",
        json={"ownerUserId": seller["id"]},
        headers={**_as(seller), "If-Match": str(offer["version"])},
    )
    assert taken.status_code == 200, taken.text
    cancelled = _cancel(client, seller, taken.json())
    _deactivate(db_session, seller)

    response = _reopen(client, manager, cancelled)

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "open"
    assert response.json()["ownerUserId"] is None and response.json()["ownerLabel"] is None


def test_a_reopened_draft_keeps_a_departed_sellers_name(client, db_session):
    """sales.md: a leaver's drafts stay hidden with their seller; only open
    offers go to the unassigned queue."""

    dealership = create_dealership(client)
    seller = create_user(client, dealership)
    manager = create_user(client, dealership)
    draft = client.post("/v1/sales/offers", headers=_as(seller)).json()
    assert draft["ownerUserId"] == seller["id"]
    cancelled = _cancel(client, seller, draft)
    _deactivate(db_session, seller)

    response = _reopen(client, manager, cancelled)

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "draft"
    assert response.json()["ownerUserId"] == seller["id"]


def _offer_with_buyer(client, seller: dict, buyer: dict) -> dict:
    draft = client.post("/v1/sales/offers", headers=_as(seller)).json()
    attached = client.patch(
        f"/v1/sales/offers/{draft['id']}",
        json={"contactId": buyer["id"]},
        headers={**_as(seller), "If-Match": str(draft["version"])},
    )
    assert attached.status_code == 200, attached.text
    return attached.json()


def test_reopen_refuses_a_buyer_merged_into_another_contact(client, db_session):
    """Before `sales.contact_merged` has moved the offer to the survivor, the
    reopen names the survivor in its refusal, as an attach does (KAN-656)."""

    seller = create_user(client, create_dealership(client))
    buyer = _buyer(client, seller)
    survivor = _buyer(client, seller)
    cancelled = _cancel(client, seller, _offer_with_buyer(client, seller, buyer))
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
    assert _events(db_session, cancelled, "sales.offer.reopened") == []


# --- ADR-115: a car price that moved while the offer was closed ------------------------


def _closed_stock_offer(db_session):
    from app.sales.services.offer import cancel_offer
    from tests.sales.test_sales_lifecycle_reservation import _dealership
    from tests.sales.test_sales_offer_refinements import _offer_with_vehicle, _stock_item

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    item = _stock_item(db_session, dealership.id)
    offer = _offer_with_vehicle(db_session, dealership.id, item, group_id=group_id)
    assert offer.vehicle_snapshot_frozen_at is not None
    cancel_offer(db_session, offer=offer, reason="Kunde wartet ab", actor_id=uuid.uuid4())
    return offer, item, group_id


def test_a_reopened_offer_is_flagged_when_the_cars_price_moved_while_it_was_closed(db_session):
    import datetime as dt
    from decimal import Decimal

    from sqlalchemy import update

    from app.core.reconciliation import find_rows_in_state
    from app.inventory.models.stock_item import StockItem
    from app.sales import reconciliation
    from app.sales.services.offer import reopen_offer

    offer, item, group_id = _closed_stock_offer(db_session)
    # While the offer is closed the car's price moves; Stock's event flags open deals only.
    two_hours_ago = dt.datetime.now(dt.UTC) - dt.timedelta(hours=2)
    db_session.execute(
        update(StockItem)
        .where(StockItem.id == item.id)
        .values(list_price=Decimal("35000.00"), updated_at=two_hours_ago)
    )
    db_session.execute(
        update(SalesOffer)
        .where(SalesOffer.id == offer.id)
        .values(vehicle_snapshot_frozen_at=two_hours_ago - dt.timedelta(hours=1))
    )
    db_session.commit()
    db_session.refresh(offer)
    assert offer.vehicle_changed_at is None

    reopened = reopen_offer(db_session, offer=offer, group_id=group_id, actor_id=uuid.uuid4())

    assert reopened.status == OfferStatus.DRAFT
    assert reopened.vehicle_changed_at is not None
    # The raw price write states no fact; the price comparison names it. (The
    # freeze is backdated past the set-up's own pricing fact, which counts too.)
    assert "listPrice" in reopened.vehicle_changed_fields
    db_session.expire_all()
    assert db_session.get(SalesDeal, offer.id).vehicle_changed_at is not None
    check = next(
        c
        for c in reconciliation.CHECKS
        if getattr(c, "label", "").startswith("sales_offer on a stock car whose price changed")
    )
    assert find_rows_in_state(db_session, check) == []


def test_a_reopened_offer_on_an_unchanged_car_is_not_flagged(db_session):
    from app.sales.services.offer import reopen_offer

    offer, _item, group_id = _closed_stock_offer(db_session)

    reopened = reopen_offer(db_session, offer=offer, group_id=group_id, actor_id=uuid.uuid4())

    assert reopened.vehicle_changed_at is None
    assert reopened.vehicle_changed_fields is None


def test_a_reopened_offer_is_flagged_for_a_changed_option_set(db_session):
    """Same price, another option: only `options` moved while the offer was closed."""

    from decimal import Decimal

    from app.inventory.schemas.pricing import OptionInput
    from app.inventory.services.pricing import set_options
    from app.sales.services.offer import reopen_offer

    offer, item, group_id = _closed_stock_offer(db_session)
    set_options(
        db_session,
        item=item,
        base_price=Decimal("38000.00"),
        options=[OptionInput(code="NAV", label="Navigation", price=Decimal("800.00"))],
        actor_id=uuid.uuid4(),
    )
    db_session.commit()

    reopened = reopen_offer(db_session, offer=offer, group_id=group_id, actor_id=uuid.uuid4())

    assert reopened.vehicle_changed_at is not None
    assert reopened.vehicle_changed_fields == ["options"]


def test_a_reopened_offer_is_flagged_for_odometer_and_colour(db_session):
    from app.inventory.schemas.stock_item import StockItemUpdate
    from app.inventory.services.stock_item import update_stock_item
    from app.sales.services.offer import reopen_offer

    offer, item, group_id = _closed_stock_offer(db_session)
    update_stock_item(
        db_session,
        item=item,
        data=StockItemUpdate(odometer_km=1200, exterior_colour="Tornadorot"),
        actor_id=uuid.uuid4(),
    )
    db_session.commit()

    reopened = reopen_offer(db_session, offer=offer, group_id=group_id, actor_id=uuid.uuid4())

    assert reopened.vehicle_changed_at is not None
    assert reopened.vehicle_changed_fields == ["exteriorColour", "odometerKm"]
    audit = db_session.query(AuditEvent).filter_by(entity_id=offer.id, action="vehicle_changed_in_stock").one()
    assert audit.reason == "sales.offer.reopened"


def test_a_change_accepted_with_ignorieren_before_the_cancel_does_not_flag_the_reopen(db_session):
    """«Ignorieren» accepted what came before it; only a later change counts."""

    import datetime as dt

    from app.inventory.schemas.stock_item import StockItemUpdate
    from app.inventory.services.stock_item import update_stock_item
    from app.sales.services.offer import cancel_offer, reopen_offer
    from app.sales.services.vehicle_change import dismiss_vehicle_change, record_stock_commercial_change
    from tests.sales.test_sales_lifecycle_reservation import _dealership
    from tests.sales.test_sales_offer_refinements import _offer_with_vehicle, _stock_item

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    item = _stock_item(db_session, dealership.id)
    offer = _offer_with_vehicle(db_session, dealership.id, item, group_id=group_id)
    update_stock_item(db_session, item=item, data=StockItemUpdate(odometer_km=900), actor_id=uuid.uuid4())
    db_session.commit()
    record_stock_commercial_change(
        db_session,
        tenant_id=dealership.id,
        stock_item_id=item.id,
        changed_fields=["odometerKm"],
        changed_at=dt.datetime.now(dt.UTC),
    )
    db_session.commit()
    db_session.refresh(offer)
    assert offer.vehicle_changed_at is not None
    offer = dismiss_vehicle_change(db_session, deal=offer, version_seen=offer.version, actor_id=uuid.uuid4())
    cancel_offer(db_session, offer=offer, reason="Kunde wartet ab", actor_id=uuid.uuid4())

    reopened = reopen_offer(db_session, offer=offer, group_id=group_id, actor_id=uuid.uuid4())

    assert reopened.vehicle_changed_at is None


# --- a deleted offer's documents are gone with it -----------------------------------------


def _deleted_offer_with_document(client, db_session, seller: dict) -> tuple[dict, dict]:
    offer = _open_unassigned_offer(client, db_session, seller)
    document = client.post(f"/v1/sales/offers/{offer['id']}/documents", headers=_as(seller))
    assert document.status_code == 201, document.text
    current = client.get(f"/v1/sales/offers/{offer['id']}", headers=_as(seller)).json()
    cancelled = _cancel(client, seller, current)
    # Before the delete every document route answers.
    assert client.get(f"/v1/sales/offers/{offer['id']}/documents", headers=_as(seller)).json()["items"]
    assert client.get(f"/v1/sales/documents/{document.json()['id']}/pdf", headers=_as(seller)).status_code == 200
    assert _delete(client, seller, cancelled).status_code == 204
    return cancelled, document.json()


def test_a_deleted_offers_document_list_is_a_404(client, db_session):
    seller = create_user(client, create_dealership(client))
    offer, _document = _deleted_offer_with_document(client, db_session, seller)

    assert client.get(f"/v1/sales/offers/{offer['id']}/documents", headers=_as(seller)).status_code == 404


def test_another_betriebs_offer_document_list_is_a_404(client, db_session):
    seller = create_user(client, create_dealership(client))
    stranger = create_user(client, create_dealership(client))
    offer = _open_unassigned_offer(client, db_session, seller)

    assert client.get(f"/v1/sales/offers/{offer['id']}/documents", headers=_as(stranger)).status_code == 404


def test_a_deleted_offers_document_pdf_is_a_404(client, db_session):
    seller = create_user(client, create_dealership(client))
    _offer, document = _deleted_offer_with_document(client, db_session, seller)

    assert client.get(f"/v1/sales/documents/{document['id']}/pdf", headers=_as(seller)).status_code == 404


def test_a_deleted_offers_document_has_no_send_options_and_cannot_be_sent(client, db_session):
    seller = create_user(client, create_dealership(client))
    _offer, document = _deleted_offer_with_document(client, db_session, seller)

    options = client.get(f"/v1/sales/documents/{document['id']}/send-options", headers=_as(seller))
    assert options.status_code == 404, options.text
    sent = client.post(f"/v1/sales/documents/{document['id']}/send", json={"channel": "email"}, headers=_as(seller))
    assert sent.status_code == 404, sent.text


def test_a_deleted_offers_document_link_serves_nothing(client, db_session):
    from app.sales.services.document import linked_offer_document

    seller = create_user(client, create_dealership(client))
    _offer, document = _deleted_offer_with_document(client, db_session, seller)

    assert linked_offer_document(db_session, uuid.UUID(seller["dealershipId"]), uuid.UUID(document["id"])) is None


# --- ADR-202 / ADR-253: every sales.offer.* fact carries the offer's envelope ----------


def test_every_offer_fact_carries_the_offers_envelope(client, db_session):
    seller = create_user(client, create_dealership(client))
    offer = _open_unassigned_offer(client, db_session, seller)
    copied = client.post(f"/v1/sales/offers/{offer['id']}/copy", headers=_as(seller))
    assert copied.status_code == 201, copied.text
    cancelled = _cancel(client, seller, offer)
    reopened = _reopen(client, seller, cancelled).json()
    assert _delete(client, seller, _cancel(client, seller, reopened)).status_code == 204

    for subject in (offer, copied.json()):
        facts = (
            db_session.query(OutboxMessage)
            .filter(
                OutboxMessage.aggregate_id == uuid.UUID(subject["id"]), OutboxMessage.event_type.like("sales.offer.%")
            )
            .all()
        )
        assert facts
        for fact in facts:
            assert fact.payload["offerId"] == subject["id"], fact.event_type
            # KAN-1695: what happened on the draft names no number, what happened since does.
            on_the_draft = fact.event_type not in (
                "sales.offer.cancelled", "sales.offer.reopened", "sales.offer.deleted"
            )
            assert fact.payload["offerNumber"] == (None if on_the_draft else subject["offerNumber"]), fact.event_type
    kinds = {
        fact.event_type
        for fact in db_session.query(OutboxMessage).filter(OutboxMessage.aggregate_id == uuid.UUID(offer["id"]))
    }
    assert {"sales.offer.created", "sales.offer.cancelled", "sales.offer.reopened", "sales.offer.deleted"} <= kinds


def test_a_stated_change_without_changed_at_counts_at_the_messages_own_time(db_session):
    """ADR-271: Stock's commercial_changed rows are read back as history. A row
    whose payload lacks `changedAt` (or names no fields) is read as the Sales
    consumer reads it — the message's `occurred_at` — never a 500."""

    from app.core.base import utcnow
    from app.inventory.public import commercial_changes_since
    from app.sales.services.offer import reopen_offer

    offer, item, group_id = _closed_stock_offer(db_session)
    common = {
        "event_type": "inventory.stock_item.commercial_changed",
        "occurred_at": utcnow(),
        "tenant_id": item.tenant_id,
        "producer": "inventory",
        "aggregate_type": "stock_item",
        "aggregate_id": item.id,
        "correlation_id": uuid.uuid4(),
    }
    db_session.add(OutboxMessage(payload={"changedFields": ["options"]}, **common))
    db_session.add(OutboxMessage(payload={}, **common))
    db_session.commit()

    changes = commercial_changes_since(
        db_session, tenant_id=item.tenant_id, stock_item_id=item.id, since=offer.vehicle_snapshot_frozen_at
    )
    assert changes is not None and changes.fields == ["options"]

    reopened = reopen_offer(db_session, offer=offer, group_id=group_id, actor_id=uuid.uuid4())
    assert "options" in (reopened.vehicle_changed_fields or [])
