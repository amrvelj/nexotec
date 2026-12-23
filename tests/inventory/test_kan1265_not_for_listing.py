"""KAN-1265 PR 6: «Nicht inserieren» (Anto, 22.12.2026 — one choice per car covering
every listing; publishing the car on any channel clears it, and the history says so).
Over HTTP, on Postgres.

- `POST …/not-for-listing` marks the car (If-Match on the stock item, an
  Idempotency-Key honoured), `DELETE …/not-for-listing` undoes it; both answer
  the stock read, which carries when, the user and the name as it stood.
- Marking a marked car or undoing an unmarked one changes nothing (no version
  step, no audit row).
- A car published on AutoScout24 or listed on the website is refused (409
  `not_for_listing_while_listed`, naming the channels) — on AutoScout24 also
  while an unpublish is not yet delivered (`at_marketplace`: the last
  delivered feed still holds the listing).
- Publishing the car — on AutoScout24 or the website — clears the mark in the
  same transaction, audited with the channel.
- The `marketplace_publishing` write row (a sales user is 403); another Betrieb's car is 404.
- The user id is reconciled nightly (an id naming no user is an orphan).
"""

from __future__ import annotations

import uuid

from sqlalchemy import update

from app.core.audit import list_audit_events
from app.core.auth import AccessRole, create_access_token
from app.core.reconciliation import find_orphans
from app.inventory import reconciliation
from app.inventory.models.stock_item import StockItem, StockItemCondition
from app.inventory.models.stock_item_publishing import MarketplaceChannel, PublishingState, StockItemPublishing
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services.publishing import publish
from app.inventory.services.stock_item import create_stock_item
from app.inventory.services.website_listing import list_on_website
from app.platform.identity.models.user import User
from tests.identapi_support import make_user
from tests.inventory.test_inventory_invoicing_gate import _make_dealership
from tests.website_listing_support import ready_item, website_ready_dealership

_CHECK = "stock_item.not_for_listing_by -> user.id"


def _headers(tenant_id: uuid.UUID, user_id: uuid.UUID | None = None, role: AccessRole = AccessRole.INVENTORY):
    token = create_access_token(
        user_id=user_id or uuid.uuid4(), tenant_id=tenant_id, group_id=uuid.uuid4(),
        roles=frozenset({role}), is_dealer_manager=False,
    )
    return {"Authorization": f"Bearer {token}"}


def _car(db_session, tenant_id: uuid.UUID) -> StockItem:
    item = create_stock_item(
        db_session, tenant_id=tenant_id,
        data=StockItemCreate(vehicle_label="Škoda Octavia", condition=StockItemCondition.USED), actor_id=uuid.uuid4(),
    )
    db_session.commit()
    return item


def _path(item_id) -> str:
    return f"/v1/inventory/stock-items/{item_id}/not-for-listing"


def _read(client, item_id, headers) -> dict:
    response = client.get(f"/v1/inventory/stock-items/{item_id}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _actions(db_session, item: StockItem) -> list[str]:
    db_session.expire_all()
    return [
        e.action
        for e in list_audit_events(db_session, entity_type="stock_item", entity_id=item.id, tenant_id=item.tenant_id)
        if e.action.startswith("not_for_listing")
    ]


def _mark(client, item_id, headers, version: int, **extra):
    return client.post(_path(item_id), headers={**headers, "If-Match": str(version), **extra})


def test_marking_says_when_and_who_by_name_and_undo_takes_it_back(client, db_session):
    tenant_id = _make_dealership(db_session).id
    peter = make_user(db_session, tenant_id=tenant_id, first_name="Peter", last_name="Keller")
    item = _car(db_session, tenant_id)
    headers = _headers(tenant_id, peter.id)
    before = _read(client, item.id, headers)
    assert before["notForListingAt"] is None and before["notForListingByLabel"] is None

    marked = _mark(client, item.id, headers, before["version"])

    assert marked.status_code == 200, marked.text
    body = marked.json()
    assert body["notForListingAt"] is not None
    assert body["notForListingBy"] == str(peter.id)
    assert body["notForListingByLabel"] == "Peter Keller"
    assert body["version"] == before["version"] + 1
    assert _read(client, item.id, headers)["notForListingByLabel"] == "Peter Keller"
    assert _actions(db_session, item) == ["not_for_listing_marked"]

    undone = client.delete(_path(item.id), headers={**headers, "If-Match": str(body["version"])})

    assert undone.status_code == 200, undone.text
    assert undone.json()["notForListingAt"] is None
    assert undone.json()["notForListingBy"] is None
    assert undone.json()["notForListingByLabel"] is None
    assert undone.json()["version"] == body["version"] + 1
    assert _actions(db_session, item) == ["not_for_listing_marked", "not_for_listing_undone"]


def test_the_name_is_the_one_that_stood(client, db_session):
    tenant_id = _make_dealership(db_session).id
    peter = make_user(db_session, tenant_id=tenant_id, first_name="Peter", last_name="Keller")
    item = _car(db_session, tenant_id)
    headers = _headers(tenant_id, peter.id)
    _mark(client, item.id, headers, item.version)

    db_session.execute(update(User).where(User.id == peter.id).values(last_name="Neuname"))
    db_session.commit()

    assert _read(client, item.id, headers)["notForListingByLabel"] == "Peter Keller"


def test_marking_twice_and_undoing_an_unmarked_car_change_nothing(client, db_session):
    tenant_id = _make_dealership(db_session).id
    item = _car(db_session, tenant_id)
    headers = _headers(tenant_id)

    unmarked = client.delete(_path(item.id), headers={**headers, "If-Match": str(item.version)})
    assert unmarked.status_code == 200, unmarked.text
    assert unmarked.json()["version"] == item.version

    first = _mark(client, item.id, headers, item.version).json()
    second = _mark(client, item.id, headers, first["version"])

    assert second.status_code == 200, second.text
    assert second.json()["version"] == first["version"]
    assert second.json()["notForListingAt"] == first["notForListingAt"]
    assert _actions(db_session, item) == ["not_for_listing_marked"]


def test_if_match_is_required_and_a_stale_one_is_refused(client, db_session):
    tenant_id = _make_dealership(db_session).id
    item = _car(db_session, tenant_id)
    headers = _headers(tenant_id)

    assert client.post(_path(item.id), headers=headers).status_code == 400
    assert client.delete(_path(item.id), headers=headers).status_code == 400
    stale = _mark(client, item.id, headers, item.version + 7)
    assert stale.status_code == 409
    assert stale.json()["error"]["details"]["currentVersion"] == item.version
    assert _actions(db_session, item) == []


def test_undo_needs_if_match_and_refuses_a_stale_one(client, db_session):
    tenant_id = _make_dealership(db_session).id
    item = _car(db_session, tenant_id)
    headers = _headers(tenant_id)
    marked = _mark(client, item.id, headers, item.version).json()

    missing = client.delete(_path(item.id), headers=headers)
    assert missing.status_code == 400, missing.text
    stale = client.delete(_path(item.id), headers={**headers, "If-Match": str(marked["version"] - 1)})
    assert stale.status_code == 409, stale.text
    assert stale.json()["error"]["details"]["currentVersion"] == marked["version"]

    assert _read(client, item.id, headers)["notForListingAt"] == marked["notForListingAt"]
    assert _actions(db_session, item) == ["not_for_listing_marked"]


def test_an_idempotency_key_replays_the_first_answer(client, db_session):
    tenant_id = _make_dealership(db_session).id
    item = _car(db_session, tenant_id)
    headers = _headers(tenant_id)
    key = {"Idempotency-Key": str(uuid.uuid4())}

    first = _mark(client, item.id, headers, item.version, **key)
    replay = _mark(client, item.id, headers, item.version, **key)

    assert first.status_code == 200, first.text
    assert replay.status_code == 200, replay.text
    assert replay.json() == first.json()
    assert _actions(db_session, item) == ["not_for_listing_marked"]


def test_a_car_on_autoscout24_or_the_website_is_refused_naming_the_channels(client, db_session):
    dealership = website_ready_dealership(db_session)
    item = ready_item(db_session, dealership)
    publish(db_session, item=item, channel=MarketplaceChannel.AUTOSCOUT24, actor_id=uuid.uuid4())
    db_session.refresh(item)
    headers = _headers(dealership.id)

    refused = _mark(client, item.id, headers, item.version)
    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["details"] == {"reason": "not_for_listing_while_listed", "channels": ["autoscout24"]}

    list_on_website(db_session, item=item, actor_id=uuid.uuid4())
    db_session.refresh(item)
    refused = _mark(client, item.id, headers, item.version)
    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["details"]["channels"] == ["autoscout24", "website"]
    assert _read(client, item.id, headers)["notForListingAt"] is None
    assert _actions(db_session, item) == []


def test_a_car_unpublished_but_still_on_autoscout24_is_refused(client, db_session):
    """The unpublish is the dealer's intent; the last delivered feed still
    holds the listing, so AutoScout24 shows the car until the next one omits it."""

    dealership = website_ready_dealership(db_session)
    item = ready_item(db_session, dealership)
    publish(db_session, item=item, channel=MarketplaceChannel.AUTOSCOUT24, actor_id=uuid.uuid4())
    db_session.execute(
        update(StockItemPublishing)
        .where(StockItemPublishing.stock_item_id == item.id)
        .values(state=PublishingState.NOT_PUBLISHED, at_marketplace=True)
    )
    db_session.commit()
    db_session.refresh(item)
    headers = _headers(dealership.id)

    refused = _mark(client, item.id, headers, item.version)

    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["details"] == {"reason": "not_for_listing_while_listed", "channels": ["autoscout24"]}
    assert _read(client, item.id, headers)["notForListingAt"] is None
    assert _actions(db_session, item) == []


def test_publishing_on_autoscout24_clears_the_mark_and_the_history_says_so(client, db_session):
    dealership = website_ready_dealership(db_session)
    item = ready_item(db_session, dealership)
    headers = _headers(dealership.id)
    marked = _mark(client, item.id, headers, item.version).json()

    db_session.expire_all()
    item = db_session.get(StockItem, item.id)
    publish(db_session, item=item, channel=MarketplaceChannel.AUTOSCOUT24, actor_id=uuid.uuid4())

    after = _read(client, item.id, headers)
    assert after["notForListingAt"] is None and after["notForListingByLabel"] is None
    assert after["version"] == marked["version"] + 1
    assert _actions(db_session, item) == ["not_for_listing_marked", "not_for_listing_cleared"]
    cleared = next(
        e
        for e in list_audit_events(db_session, entity_type="stock_item", entity_id=item.id, tenant_id=item.tenant_id)
        if e.action == "not_for_listing_cleared"
    )
    assert cleared.after == {"notForListing": False, "channel": "autoscout24"}


def test_listing_on_the_website_clears_the_mark_over_http(client, db_session):
    dealership = website_ready_dealership(db_session)
    item = ready_item(db_session, dealership)
    headers = _headers(dealership.id)
    _mark(client, item.id, headers, item.version)
    website = client.get(f"/v1/inventory/stock-items/{item.id}/website-listing", headers=headers).json()

    listed = client.post(
        f"/v1/inventory/stock-items/{item.id}/website-listing/publish",
        headers={**headers, "If-Match": str(website["version"])},
    )

    assert listed.status_code == 200, listed.text
    assert _read(client, item.id, headers)["notForListingAt"] is None
    events = list_audit_events(db_session, entity_type="stock_item", entity_id=item.id, tenant_id=item.tenant_id)
    assert [e.after for e in events if e.action == "not_for_listing_cleared"] == [
        {"notForListing": False, "channel": "website"}
    ]


def test_a_role_without_the_publishing_write_row_is_403_and_another_betriebs_car_404(client, db_session):
    tenant_id = _make_dealership(db_session).id
    item = _car(db_session, tenant_id)

    for method in ("post", "delete"):
        sales = getattr(client, method)(_path(item.id), headers={**_headers(tenant_id, role=AccessRole.SALES), "If-Match": "1"})
        assert sales.status_code == 403, sales.text
        other = getattr(client, method)(_path(item.id), headers={**_headers(uuid.uuid4()), "If-Match": str(item.version)})
        assert other.status_code == 404, other.text
    assert _actions(db_session, item) == []


def test_the_user_is_reconciled_an_id_naming_nobody_is_an_orphan(client, db_session):
    tenant_id = _make_dealership(db_session).id
    item = _car(db_session, tenant_id)
    nobody = uuid.uuid4()
    marked = _mark(client, item.id, _headers(tenant_id, nobody), item.version).json()
    assert marked["notForListingBy"] == str(nobody)
    assert marked["notForListingByLabel"] is None

    check = next(c for c in reconciliation.CHECKS if getattr(c, "label", None) == _CHECK)
    assert (item.id, nobody) in [(row_id, fk) for row_id, fk in find_orphans(db_session, check)]
