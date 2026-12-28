"""KAN-1695 (Anto, 27.12.2026, option A): a draft stands in no list; a new offer suggests it to whoever
started it, and to the colleague it was handed to (KAN-1842; Anto, 28.12.2026).

Not on the contact, not on the stock car, not on the Sales list and in no search. `GET
/v1/sales/offers/recent-drafts` hands the signed-in user the drafts they started or are
responsible for in this Betrieb: with a contact or a car, changed within 30 days, the newest first, at most
five, never one with a live contract."""

import datetime as dt
import uuid

import pytest
from sqlalchemy import update

from app.core.auth import AccessRole, create_access_token
from app.core.base import utcnow
from app.sales.models.offer import OfferStatus, SalesOffer
from app.sales.services.contract import cancel_contract, create_contract
from app.sales.services.offer import create_offer
from app.sales.services.recent_drafts import RECENT_DRAFTS_SHOWN, UNTOUCHED_FOR, list_recent_drafts
from tests.identity_support import PasswordLogin, create_dealership, create_user, deactivate
from tests.sales.offer_support import as_sent
from tests.sales.test_sales_offer_refinements import _make_dealership, _offer_with_vehicle, _stock_item
from tests.sales.test_sales_owner import _as, _buyer
from tests.token_support import dealer_group_of

RECENT = "/v1/sales/offers/recent-drafts"


def _items(client, headers, path=RECENT, **params) -> list[dict]:
    response = client.get(path, params=params, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["items"]


def _started(db, tenant_id: uuid.UUID, user_id: uuid.UUID, *, days_ago: float = 0, **values) -> SalesOffer:
    """A draft with a car, last changed `days_ago`."""

    offer = create_offer(db, tenant_id=tenant_id, actor_id=user_id)
    changed = {"vehicle_label": "VW Golf", "edited_at": utcnow() - dt.timedelta(days=days_ago), **values}
    db.execute(update(SalesOffer).where(SalesOffer.id == offer.id).values(**changed))
    db.commit()
    db.expire_all()
    return offer


def _suggested(db, tenant_id: uuid.UUID, user_id: uuid.UUID, **kwargs) -> list[uuid.UUID]:
    return [row.id for row in list_recent_drafts(db, tenant_id=tenant_id, user_id=user_id, **kwargs)]


# --- in no list ---------------------------------------------------------------


def test_a_draft_is_not_on_its_contact_nor_on_its_stock_car_until_it_is_generated(client, db_session):
    dealership = _make_dealership(db_session)
    car = _stock_item(db_session, dealership.id)
    draft = _offer_with_vehicle(db_session, dealership.id, car)
    db_session.commit()
    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=dealership.id, group_id=dealer_group_of(str(dealership.id)),
        roles=frozenset({AccessRole.SALES}),
    )
    headers = {"Authorization": f"Bearer {token}"}
    lists = [
        ("/v1/sales/offers", {"contactId": str(draft.contact_id)}),
        ("/v1/sales/offers", {"stockItemId": str(car.id)}),
        ("/v1/sales/offers", {}),
        ("/v1/sales/deals", {}),
        ("/v1/sales/deals", {"q": draft.contact_label}),
    ]

    assert [_items(client, headers, path, **params) for path, params in lists] == [[]] * len(lists)

    as_sent(db_session, draft)
    db_session.commit()
    for path, params in lists:
        assert len(_items(client, headers, path, **params)) == 1, (path, params)


# --- suggested to whoever started it -------------------------------------------


def test_a_new_offer_is_told_the_drafts_the_user_started_newest_first(client):
    seller = create_user(client, create_dealership(client))
    headers = _as(seller)
    buyer = _buyer(client, seller)
    with_contact = client.post("/v1/sales/offers", headers=headers).json()
    client.patch(
        f"/v1/sales/offers/{with_contact['id']}", json={"contactId": buyer["id"]}, headers={**headers, "If-Match": "1"}
    )
    with_car = client.post("/v1/sales/offers", headers=headers).json()
    changed = client.patch(
        f"/v1/sales/offers/{with_car['id']}",
        json={"vehicleSource": "manual", "vehicleLabel": "Cupra Born 170 kW", "manualVehicleCondition": "new"},
        headers={**headers, "If-Match": "1"},
    )
    assert changed.status_code == 200, changed.text
    empty = client.post("/v1/sales/offers", headers=headers).json()

    items = _items(client, headers, exceptOfferId=empty["id"])

    assert [(i["id"], i["contactLabel"], i["vehicleLabel"]) for i in items] == [
        (with_car["id"], None, "Cupra Born 170 kW"),
        (with_contact["id"], "Ursula Vogt", None),
    ]
    assert all(set(i) == {"id", "contactLabel", "vehicleLabel", "changedAt"} for i in items)
    # The open one is never suggested to itself.
    assert [i["id"] for i in _items(client, headers, exceptOfferId=with_car["id"])] == [with_contact["id"]]


def test_only_ones_own_drafts_in_this_betrieb(client, db_session):
    dealership = create_dealership(client)
    seller, colleague, third = (create_user(client, dealership) for _ in range(3))
    tenant, me, them = uuid.UUID(dealership), uuid.UUID(seller["id"]), uuid.UUID(colleague["id"])
    mine = _started(db_session, tenant, me)
    theirs = _started(db_session, tenant, them, days_ago=2)
    # The same people in another Betrieb: what they started there, and what they were handed there.
    _started(db_session, uuid.uuid4(), me, owner_user_id=them)
    # Handed to a colleague: still the draft its starter began, and the colleague's too (KAN-1842).
    handed_over = _started(db_session, tenant, me, days_ago=1, owner_user_id=them)

    assert [i["id"] for i in _items(client, _as(seller))] == [str(mine.id), str(handed_over.id)]
    assert [i["id"] for i in _items(client, _as(colleague))] == [str(handed_over.id), str(theirs.id)]
    assert _items(client, _as(third)) == []


def test_the_colleague_a_leavers_drafts_go_to_is_suggested_them(client, mailbox):
    """KAN-1842, through the deactivation itself: the draft was in no list and suggested to nobody."""

    dealership = create_dealership(client)
    leaver, colleague, third = (create_user(client, dealership) for _ in range(3))
    PasswordLogin(client, mailbox).accept_invitation(colleague)  # records go to an active colleague
    buyer = _buyer(client, third)
    draft = client.post("/v1/sales/offers", headers=_as(leaver)).json()
    chosen = client.patch(
        f"/v1/sales/offers/{draft['id']}", json={"contactId": buyer["id"]}, headers={**_as(leaver), "If-Match": "1"}
    )
    assert chosen.status_code == 200, chosen.text
    assert _items(client, _as(colleague)) == []

    left = deactivate(
        client, dealership, leaver, transfers=[{"module": "sales", "group": "offers", "toUserId": colleague["id"]}]
    )

    assert left.status_code == 200, left.text
    assert [(i["id"], i["contactLabel"]) for i in _items(client, _as(colleague))] == [(draft["id"], "Ursula Vogt")]
    assert _items(client, _as(third)) == []


def test_at_most_five(db_session):
    tenant, me = uuid.uuid4(), uuid.uuid4()
    drafts = [_started(db_session, tenant, me, days_ago=day) for day in range(RECENT_DRAFTS_SHOWN + 2)]

    assert _suggested(db_session, tenant, me) == [d.id for d in drafts[:RECENT_DRAFTS_SHOWN]]


@pytest.mark.parametrize(
    "values",
    [
        {"status": OfferStatus.OPEN, "offer_number": "O-000001"},
        {"status": OfferStatus.CANCELLED},
        {"status": OfferStatus.CANCELLED, "deleted_at": dt.datetime(2026, 12, 1, tzinfo=dt.UTC)},
        {"vehicle_label": None},
        {"vehicle_label": None, "trade_in_label": "Opel Corsa"},
    ],
    ids=["sent", "cancelled", "deleted", "without contact and car", "with a trade-in only"],
)
def test_what_is_never_suggested(db_session, values):
    tenant, me = uuid.uuid4(), uuid.uuid4()
    _started(db_session, tenant, me, **values)

    assert _suggested(db_session, tenant, me) == []


def test_it_is_suggested_for_thirty_days_from_its_last_change(db_session):
    tenant, me = uuid.uuid4(), uuid.uuid4()
    draft = _started(db_session, tenant, me)
    changed = db_session.get(SalesOffer, draft.id).edited_at

    just_before, on_the_day = changed + UNTOUCHED_FOR - dt.timedelta(seconds=1), changed + UNTOUCHED_FOR
    assert _suggested(db_session, tenant, me, now=just_before) == [draft.id]
    assert _suggested(db_session, tenant, me, now=on_the_day) == []


def test_a_draft_with_a_live_contract_is_not_suggested_and_is_again_once_it_is_cancelled(db_session):
    tenant, me = uuid.uuid4(), uuid.uuid4()
    draft = _started(db_session, tenant, me)
    contract = create_contract(db_session, tenant_id=tenant, offer=draft, actor_id=me)
    assert _suggested(db_session, tenant, me) == []

    cancel_contract(db_session, contract=contract, reason="doch nicht", actor_id=me)
    assert _suggested(db_session, tenant, me) == [draft.id]


def test_a_role_that_reads_no_offers_is_told_none(client):
    seller = create_user(client, create_dealership(client))
    tenant = uuid.UUID(seller["dealershipId"])
    technician = create_access_token(
        user_id=uuid.UUID(seller["id"]), tenant_id=tenant, group_id=dealer_group_of(str(tenant)),
        roles=frozenset({AccessRole.TECHNICIAN}),
    )

    assert client.get(RECENT, headers={"Authorization": f"Bearer {technician}"}).status_code == 403
