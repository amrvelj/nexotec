"""KAN-1816 (Anto, 28.12.2026, KAN-1828 question 6, answer b): «Offerte erstellen» takes the user's own empty
offer again instead of making another. `POST /v1/sales/offers` with `reuseEmpty` is that button's; the pages that
fill their offer at once (contact, stock, valuation) ask for a new one as before."""

import datetime as dt
import uuid

import pytest
from sqlalchemy import func, null, select, text, update
from sqlalchemy.orm import sessionmaker

from app.core.base import utcnow
from app.core.outbox_model import OutboxMessage
from app.sales.models.contract import SalesContract
from app.sales.models.deal import SalesDeal
from app.sales.models.offer import OfferStatus, SalesOffer
from app.sales.schemas.line_item import LineItemAccessoryInput, LineItemsReplaceRequest
from app.sales.schemas.offer import OfferUpdate
from app.sales.services.contract import create_contract
from app.sales.services.draft_retention import purge_untouched_drafts
from app.sales.services.empty_offer import _ENTRIES, take_empty_offer
from app.sales.services.line_items import replace_line_items
from app.sales.services.offer import copy_offer, create_offer, update_offer
from app.sales.services.trade_in import set_trade_in
from tests.identity_support import create_dealership, create_user
from tests.postgres_only import ROW_LOCKS
from tests.sales.test_sales_owner import _as, _buyer

OFFERS = "/v1/sales/offers"


@pytest.fixture
def seller(client) -> dict:
    return create_user(client, create_dealership(client))


def _press(client, user: dict, **headers: str):
    """«Offerte erstellen»."""

    return client.post(OFFERS, json={"reuseEmpty": True}, headers={**_as(user), **headers})


def _change(client, user: dict, offer: dict, body: dict) -> None:
    changed = client.patch(
        f"{OFFERS}/{offer['id']}", json=body, headers={**_as(user), "If-Match": str(offer["version"])}
    )
    assert changed.status_code == 200, changed.text


def _count(db, model) -> int:
    db.expire_all()
    return db.scalar(select(func.count()).select_from(model)) or 0


# --- taken again -----------------------------------------------------------------


def test_pressing_twice_without_typing_leaves_one_empty_offer(client, db_session, seller):
    first, second = _press(client, seller), _press(client, seller)

    assert (first.status_code, second.status_code) == (201, 201), second.text
    assert second.json()["id"] == first.json()["id"]
    assert second.json()["version"] == 1  # the page's If-Match goes on from where it was
    assert (_count(db_session, SalesOffer), _count(db_session, SalesDeal)) == (1, 1)
    created = db_session.scalars(select(OutboxMessage.event_type).where(OutboxMessage.event_type.like("sales.offer.%"))).all()
    assert list(created) == ["sales.offer.created"]


def test_after_weiterfahren_the_empty_one_is_taken_again_and_the_draft_stays_a_suggestion(client, seller):
    buyer = _buyer(client, seller)
    draft = _press(client, seller).json()
    _change(client, seller, draft, {"contactId": buyer["id"]})
    empty = _press(client, seller).json()  # opened, then left with «Weiterfahren»

    again = _press(client, seller).json()

    assert again["id"] == empty["id"] != draft["id"]
    suggested = client.get(f"{OFFERS}/recent-drafts", params={"exceptOfferId": again["id"]}, headers=_as(seller)).json()
    assert [i["id"] for i in suggested["items"]] == [draft["id"]]


def test_it_begins_on_the_day_it_is_taken_again(client, db_session, seller):
    """Otherwise its 30 days would run out under the seller's hands, and «Erstellt am» would name a day nobody
    began this offer."""

    offer_id = uuid.UUID(_press(client, seller).json()["id"])
    before = utcnow() - dt.timedelta(days=29)
    db_session.execute(update(SalesOffer).where(SalesOffer.id == offer_id).values(created_at=before, edited_at=before))
    db_session.execute(update(SalesDeal).where(SalesDeal.offer_id == offer_id).values(created_at=before))
    db_session.commit()

    again = _press(client, seller)

    assert uuid.UUID(again.json()["id"]) == offer_id
    db_session.expire_all()
    offer = db_session.get(SalesOffer, offer_id)
    listed = db_session.scalar(select(SalesDeal.created_at).where(SalesDeal.offer_id == offer_id))
    assert offer.edited_at > utcnow() - dt.timedelta(minutes=5)
    assert offer.created_at == offer.edited_at == listed
    assert purge_untouched_drafts(db_session, now=utcnow() + dt.timedelta(days=2)) == 0


def test_a_lost_answer_is_replayed_and_not_taken_as_a_second_press(client, db_session, seller):
    key = {"Idempotency-Key": str(uuid.uuid4())}

    first, replayed = _press(client, seller, **key), _press(client, seller, **key)

    assert (replayed.status_code, replayed.json()["id"]) == (first.status_code, first.json()["id"])


# --- never one with an entry ------------------------------------------------------


def _a_car(db, offer: SalesOffer, me: uuid.UUID) -> None:
    data = OfferUpdate(vehicle_source="manual", vehicle_label="Cupra Born", manual_vehicle_condition="new")
    update_offer(db, offer=offer, group_id=uuid.uuid4(), data=data, actor_id=me)


def _the_leasing(db, offer: SalesOffer, me: uuid.UUID) -> None:
    update_offer(db, offer=offer, group_id=uuid.uuid4(), data=OfferUpdate(leasing_term_months=48), actor_id=me)


def _an_accessory(db, offer: SalesOffer, me: uuid.UUID) -> None:
    line = LineItemAccessoryInput(code="MATS", label="Fussmatten", unit_price="150.00")
    replace_line_items(db, deal=offer, data=LineItemsReplaceRequest(accessories=[line]), actor_id=me)


def _a_trade_in(db, offer: SalesOffer, me: uuid.UUID) -> None:
    set_trade_in(
        db, deal=offer, group_id=uuid.uuid4(), vin="WVWZZZ1KZAW133100", plate=None, canton=None,
        vehicle_label="Opel Corsa", contact_id=None, actor_id=me,
    )


@pytest.mark.parametrize("enter", [_a_car, _the_leasing, _an_accessory, _a_trade_in])
def test_an_offer_with_any_entry_is_never_taken(db_session, enter):
    tenant, me = uuid.uuid4(), uuid.uuid4()
    offer = create_offer(db_session, tenant_id=tenant, actor_id=me)
    enter(db_session, offer, me)
    db_session.commit()

    assert take_empty_offer(db_session, tenant_id=tenant, user_id=me) is None


def test_nor_one_whose_responsible_seller_was_changed(client, seller):
    colleague = create_user(client, seller["dealershipId"])
    entered = _press(client, seller).json()
    _change(client, seller, entered, {"ownerUserId": colleague["id"]})

    assert _press(client, seller).json()["id"] != entered["id"]


def test_one_emptied_again_is_not_taken_either(client, seller):
    buyer = _buyer(client, seller)
    entered = _press(client, seller).json()
    _change(client, seller, entered, {"contactId": buyer["id"]})
    _change(client, seller, {**entered, "version": 2}, {"contactId": None})

    assert _press(client, seller).json()["id"] != entered["id"]


def test_nor_a_copy_which_starts_at_version_1(client, seller):
    source = _press(client, seller).json()
    _change(client, seller, source, {"leasingTermMonths": 48})
    copy = client.post(f"{OFFERS}/{source['id']}/copy", headers=_as(seller))
    assert (copy.status_code, copy.json()["version"]) == (201, 1), copy.text

    assert _press(client, seller).json()["id"] not in (source["id"], copy.json()["id"])


def test_nor_a_copy_whose_source_was_deleted(db_session):
    """The 30-day job deletes the source, and the copy loses the one link that called it a copy (KAN-1695)."""

    tenant, me = uuid.uuid4(), uuid.uuid4()
    source = create_offer(db_session, tenant_id=tenant, actor_id=me)
    _the_leasing(db_session, source, me)
    copy_id = copy_offer(db_session, source=source, actor_id=me).id
    long_ago = utcnow() - dt.timedelta(days=31)
    db_session.execute(update(SalesOffer).where(SalesOffer.id == source.id).values(edited_at=long_ago))
    db_session.commit()
    assert purge_untouched_drafts(db_session, now=utcnow()) == 1
    db_session.expire_all()
    copy = db_session.get(SalesOffer, copy_id)
    assert (copy.version, copy.copied_from_offer_id, copy.leasing_term_months) == (1, None, 48)

    assert take_empty_offer(db_session, tenant_id=tenant, user_id=me) is None


def test_nor_one_that_was_printed(client, seller):
    """The screen cannot print an empty offer; the API can, and a document raises no version."""

    printed = _press(client, seller).json()
    assert client.post(f"{OFFERS}/{printed['id']}/documents", headers=_as(seller)).status_code == 201
    assert client.get(f"{OFFERS}/{printed['id']}", headers=_as(seller)).json()["version"] == 1

    assert _press(client, seller).json()["id"] != printed["id"]


def test_nor_one_with_a_line(db_session):
    tenant, me = uuid.uuid4(), uuid.uuid4()
    offer = create_offer(db_session, tenant_id=tenant, actor_id=me)
    _an_accessory(db_session, offer, me)
    empty = {column.name: null() for column in _ENTRIES}
    db_session.execute(update(SalesOffer).where(SalesOffer.id == offer.id).values(version=1, **empty))
    db_session.commit()

    assert take_empty_offer(db_session, tenant_id=tenant, user_id=me) is None


@pytest.mark.parametrize(
    "values",
    [
        {"status": OfferStatus.CANCELLED},
        {"deleted_at": dt.datetime(2026, 12, 1, tzinfo=dt.UTC)},
        {"offer_number": "O-000777"},
        {"contact_id": uuid.uuid4()},
        {"vehicle_source": "manual"},
    ],
    ids=["cancelled", "deleted", "numbered before KAN-1695", "contact", "car"],
)
def test_nor_one_that_is_no_empty_draft(db_session, values):
    tenant, me = uuid.uuid4(), uuid.uuid4()
    offer = create_offer(db_session, tenant_id=tenant, actor_id=me)
    db_session.execute(update(SalesOffer).where(SalesOffer.id == offer.id).values(**values))
    db_session.commit()

    assert take_empty_offer(db_session, tenant_id=tenant, user_id=me) is None


def test_nor_one_a_contract_was_made_from(db_session):
    tenant, me = uuid.uuid4(), uuid.uuid4()
    offer = create_offer(db_session, tenant_id=tenant, actor_id=me)
    create_contract(db_session, tenant_id=tenant, actor_id=me, offer=offer)
    assert _count(db_session, SalesContract) == 1

    assert take_empty_offer(db_session, tenant_id=tenant, user_id=me) is None


# --- whose ------------------------------------------------------------------------


def test_only_the_users_own_in_this_betrieb(client, db_session, seller):
    colleague = create_user(client, seller["dealershipId"])
    theirs = _press(client, colleague).json()
    elsewhere = create_offer(db_session, tenant_id=uuid.uuid4(), actor_id=uuid.UUID(seller["id"]))

    assert _press(client, seller).json()["id"] not in (theirs["id"], str(elsewhere.id))
    assert _press(client, colleague).json()["id"] == theirs["id"]


def test_without_reuse_empty_every_press_makes_a_new_one(client, seller):
    """The contact's, the stock car's and the valuation's «Offerte erstellen» fill their offer at once: one that
    is open and empty in another tab is not filled under the seller's hands."""

    empty = _press(client, seller).json()

    made = client.post(OFFERS, headers=_as(seller))

    assert (made.status_code, made.json()["id"] != empty["id"]) == (201, True)


@ROW_LOCKS
def test_one_being_written_to_in_another_tab_is_passed_over(db_session, engine):
    tenant, me = uuid.uuid4(), uuid.uuid4()
    offer_id = create_offer(db_session, tenant_id=tenant, actor_id=me).id
    with sessionmaker(engine)() as other_tab:
        other_tab.execute(select(SalesOffer.id).where(SalesOffer.id == offer_id).with_for_update())
        db_session.execute(text("SET LOCAL lock_timeout = '2s'"))  # one that waited would fail here, not hang
        assert take_empty_offer(db_session, tenant_id=tenant, user_id=me) is None
        other_tab.rollback()
    db_session.rollback()

    assert take_empty_offer(db_session, tenant_id=tenant, user_id=me).id == offer_id
