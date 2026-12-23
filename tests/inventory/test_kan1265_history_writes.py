"""KAN-1265 PR 8b: the writes the car's «Verlauf» needs that Stock did not audit — the sale price,
AutoScout24's publish and withdrawal, the website's listing, the photos — each audited in its own
write's transaction (`entity_type` `stock_item`, the acting user), and their entries. On Postgres.

- The sale price (`effectivePrice`) is audited wherever it changes (`commercial_change.publish_if_changed`,
  the one place every write of a commercial field passes): before, after, and the channels the car
  was published on then (the board's «…, Inserat aktualisiert»). A write that leaves the price as it
  is — another field, the pricing dialog's list price — writes none. The price is never withheld.
- Publishing and withdrawing, listing and unlisting are audited only when the state changes.
- A day's photo rows (Swiss day) of one kind by one user fold into one entry with their count.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

from app.core.audit import list_audit_events
from app.core.audit_model import AuditEvent
from app.inventory.models.stock_item import StockItem
from app.inventory.models.stock_item_publishing import MarketplaceChannel
from app.inventory.schemas.stock_item import StockItemUpdate
from app.inventory.services.pricing import set_options
from app.inventory.services.publishing import publish, unpublish
from app.inventory.services.stock_item import update_stock_item
from app.inventory.services.website_listing import list_on_website, unlist_from_website
from tests.inventory.test_kan1265_history import (
    F,
    _car,
    _garage,
    _headers,
    _history,
    _in_session,
    _kinds,
    _manager,
    _set,
    _user,
)
from tests.website_listing_support import ready_item, website_ready_dealership

PHOTO = "https://example.com/photo.jpg"


def _rows(engine, item_id: uuid.UUID, action: str) -> list[AuditEvent]:
    def work(session):
        item = session.get(StockItem, item_id)
        return [
            row
            for row in list_audit_events(session, entity_type="stock_item", entity_id=item.id, tenant_id=item.tenant_id)
            if row.action == action
        ]

    return _in_session(engine, work)


def _patch(client, headers, item_id, **body):
    version = client.get(f"/v1/inventory/stock-items/{item_id}", headers=headers).json()["version"]
    response = client.patch(
        f"/v1/inventory/stock-items/{item_id}", json=body, headers={**headers, "If-Match": str(version)}
    )
    assert response.status_code == 200, response.text


def test_a_sale_price_change_over_the_patch_is_audited_with_the_user_and_both_prices(client, engine):
    betrieb = _garage(client, engine)
    marco = _user(engine, betrieb, "Marco", "Bernasconi")
    headers = _headers(engine, betrieb, user_id=marco)
    item_id = _car(engine, betrieb, actor_id=None)

    _patch(client, headers, item_id, effectivePrice="19900.00")
    _patch(client, headers, item_id, effectivePrice="18900.00")
    _patch(client, headers, item_id, effectivePrice="18900.00", exteriorColour="Blau")  # the price as it stands
    _patch(client, headers, item_id, effectivePrice=None)  # cleared: «Verkaufspreis CHF … entfernt»

    rows = _rows(engine, item_id, "sale_price_changed")
    assert [(r.actor_id, r.before, r.after) for r in rows] == [
        (marco, {"effectivePrice": None}, {"effectivePrice": "19900.00", "publishedOn": []}),
        (marco, {"effectivePrice": "19900.00"}, {"effectivePrice": "18900.00", "publishedOn": []}),
        (marco, {"effectivePrice": "18900.00"}, {"effectivePrice": None, "publishedOn": []}),
    ]
    entries = [e for e in _history(client, headers, item_id) if e["kind"] == "sale_price_changed"]
    assert [(e["params"]["fromPrice"], e["params"]["toPrice"], e["params"]["publishedOn"]) for e in entries] == [
        (None, "19900.00", []),
        ("19900.00", "18900.00", []),
        ("18900.00", None, []),
    ]
    assert {e["actorLabel"] for e in entries} == {"Marco Bernasconi"}


def test_the_pricing_dialog_changes_no_sale_price_and_writes_no_price_row(client, engine):
    betrieb = _garage(client, engine)
    item_id = _car(engine, betrieb, actor_id=None)

    _in_session(
        engine,
        lambda session: set_options(
            session, item=session.get(StockItem, item_id), base_price=Decimal("31000.00"), options=[], actor_id=uuid.uuid4()
        ),
    )

    assert _rows(engine, item_id, "sale_price_changed") == []


def test_a_price_change_on_a_car_published_on_autoscout24_names_the_channel_and_the_price_shows_without_prices(
    client, engine, db_session
):
    dealership = website_ready_dealership(db_session)
    item = ready_item(db_session, dealership)  # its price set by a PATCH: the first price row
    publish(db_session, item=item, channel=MarketplaceChannel.AUTOSCOUT24, actor_id=uuid.uuid4())
    update_stock_item(
        db_session, item=db_session.get(StockItem, item.id), data=StockItemUpdate(effective_price=Decimal("18900.00")),
        actor_id=uuid.uuid4(),
    )

    first, second = _rows(engine, item.id, "sale_price_changed")
    assert first.after == {"effectivePrice": "19900.00", "publishedOn": []}
    assert (second.before, second.after) == (
        {"effectivePrice": "19900.00"}, {"effectivePrice": "18900.00", "publishedOn": ["autoscout24"]}
    )

    # Anto, 23.12.2026: «ohne Preise» withholds the private figures; the sale price is not one.
    betrieb = str(dealership.id)
    manager = _manager(engine, betrieb)
    stored = _set(client, betrieb, manager, "finance", "stock", may_read=True, with_prices=False)
    assert stored.status_code == 200, stored.text
    entry = [e for e in _history(client, _headers(engine, betrieb, F), item.id) if e["kind"] == "sale_price_changed"][-1]
    assert (entry["params"]["fromPrice"], entry["params"]["toPrice"]) == ("19900.00", "18900.00")


def test_publishing_and_withdrawing_on_autoscout24_are_audited_once_each_with_the_user(client, engine, db_session):
    dealership = website_ready_dealership(db_session)
    item = ready_item(db_session, dealership)
    anna = _user(engine, str(dealership.id), "Anna", "Meier")

    publish(db_session, item=item, channel=MarketplaceChannel.AUTOSCOUT24, actor_id=anna)
    publish(db_session, item=item, channel=MarketplaceChannel.AUTOSCOUT24, actor_id=anna)  # already published
    unpublish(db_session, item=item, channel=MarketplaceChannel.AUTOSCOUT24, confirm=True, actor_id=anna)

    (published,) = _rows(engine, item.id, "listing_published")
    (withdrawn,) = _rows(engine, item.id, "listing_withdrawn")
    assert (published.actor_id, published.after) == (anna, {"channel": "autoscout24"})
    assert (withdrawn.actor_id, withdrawn.after) == (anna, {"channel": "autoscout24"})
    entries = _history(client, _headers(engine, str(dealership.id)), item.id)
    listing = [e for e in entries if e["kind"] in {"listing_published", "listing_withdrawn"}]
    assert [(e["kind"], e["params"]["channel"], e["actorLabel"]) for e in listing] == [
        ("listing_published", "autoscout24", "Anna Meier"),
        ("listing_withdrawn", "autoscout24", "Anna Meier"),
    ]


def test_listing_and_unlisting_on_the_website_are_audited_once_each_with_the_user(client, engine, db_session):
    dealership = website_ready_dealership(db_session)
    item = ready_item(db_session, dealership)
    anna = uuid.uuid4()

    list_on_website(db_session, item=item, actor_id=anna)
    list_on_website(db_session, item=item, actor_id=anna)  # already listed
    unlist_from_website(db_session, item=item, actor_id=anna)
    unlist_from_website(db_session, item=item, actor_id=anna)  # already off

    assert [r.actor_id for r in _rows(engine, item.id, "website_listed")] == [anna]
    assert [r.actor_id for r in _rows(engine, item.id, "website_unlisted")] == [anna]
    kinds = _kinds(_history(client, _headers(engine, str(dealership.id)), item.id))
    assert kinds[-2:] == ["website_listed", "website_unlisted"]


def test_photo_writes_over_http_are_audited_with_the_user(client, engine):
    betrieb = _garage(client, engine)
    peter = _user(engine, betrieb, "Peter", "Keller")
    headers = _headers(engine, betrieb, user_id=peter)
    item_id = _car(engine, betrieb, actor_id=None)
    media = f"/v1/inventory/stock-items/{item_id}/media"

    ids = [client.post(media, json={"url": f"{PHOTO}?{n}"}, headers=headers).json()["id"] for n in range(3)]
    assert client.post(f"{media}/reorder", json={"orderedMediaIds": ids}, headers=headers).status_code == 200  # unchanged
    assert client.post(f"{media}/reorder", json={"orderedMediaIds": ids[::-1]}, headers=headers).status_code == 200
    assert client.delete(f"{media}/{ids[0]}", headers=headers).status_code == 204
    assert client.delete(f"{media}/{ids[0]}", headers=headers).status_code == 204  # gone already

    added = _rows(engine, item_id, "photos_added")
    assert [(r.actor_id, r.after["mediaId"]) for r in added] == [(peter, i) for i in ids]
    (reordered,) = _rows(engine, item_id, "photos_reordered")
    assert (reordered.actor_id, reordered.before, reordered.after) == (
        peter, {"mediaIds": ids}, {"mediaIds": ids[::-1]}
    )
    (removed,) = _rows(engine, item_id, "photos_removed")
    assert (removed.actor_id, removed.before["mediaId"]) == (peter, ids[0])


def _photo_rows(engine, item_id: uuid.UUID, betrieb: str, *rows: tuple[str, uuid.UUID, dt.datetime]) -> None:
    """Photo rows at a given instant (the writer stamps now; these need yesterday too)."""

    def work(session):
        for action, actor, at in rows:
            session.add(
                AuditEvent(
                    entity_type="stock_item", entity_id=item_id, tenant_id=uuid.UUID(betrieb), action=action,
                    actor_id=actor, after={"mediaId": str(uuid.uuid4())}, created_at=at,
                )
            )
        session.commit()

    _in_session(engine, work)


def test_a_days_photo_rows_of_one_kind_by_one_user_fold_into_one_entry_with_their_count(client, engine):
    betrieb = _garage(client, engine)
    item_id = _car(engine, betrieb, actor_id=None)
    peter, anna = uuid.uuid4(), uuid.uuid4()
    at = lambda day, hour, minute=0: dt.datetime(2026, 12, day, hour, minute, tzinfo=dt.UTC)
    _photo_rows(
        engine, item_id, betrieb,
        ("photos_added", peter, at(1, 8)),
        ("photos_added", peter, at(1, 9)),
        ("photos_removed", peter, at(1, 10)),
        ("photos_added", anna, at(1, 11)),
        ("photos_reordered", peter, at(1, 12)),
        ("photos_reordered", peter, at(1, 13)),
        ("photos_added", peter, at(1, 22, 30)),  # 23:30 in Zurich: still the 1st
        ("photos_added", peter, at(1, 23, 30)),  # 00:30 in Zurich: the 2nd
    )

    entries = [e for e in _history(client, _headers(engine, betrieb), item_id) if e["kind"].startswith("photos_")]

    assert [(e["kind"], e["actorId"], e["params"]["photoCount"]) for e in entries] == [
        ("photos_added", str(peter), 3),
        ("photos_removed", str(peter), 1),
        ("photos_added", str(anna), 1),
        ("photos_reordered", str(peter), 2),
        ("photos_added", str(peter), 1),
    ]
    # The entry stands where the day's first row does.
    assert entries[0]["occurredAt"].startswith("2026-12-01T08:00")
