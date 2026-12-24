"""KAN-957 — a published car's texts, photos or price change, and the
AutoScout24 feed goes out again.

Before: the feed was rebuilt only on `inventory.stock_item.published` /
`.unpublished`, so an edit to a published car reached the marketplace only
when some car was next published or unpublished. Now each of those writes
states a fact in its own transaction (`inventory.stock_item.listing_changed`
for texts and photos; the existing `inventory.stock_item.commercial_changed`
for the price), and the marketplace consumers re-send the channel's full
feed — once for a burst of edits, never twice for one redelivered fact.

KAN-1032 (ADR-307): the consumers record that the feed is due and the
worker's pass (`feed_window.send_due`) sends it once the edits have gone
quiet, so these tests deliver the fact, then run the pass after the window
(`_send_after_window`). The window itself: test_kan1032_feed_window.py.
"""

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.base import utcnow
from app.core.consumer import consume_once
from app.core.outbox_model import OutboxMessage
from app.inventory.consumers import (
    handle_stock_item_commercial_changed_for_feed_message,
    handle_stock_item_listing_changed_message,
)
from app.inventory.models.marketplace_feed_due import MarketplaceFeedDue
from app.inventory.models.stock_item_publishing import MarketplaceChannel, StockItemPublishing, TransmissionStatus
from app.inventory.schemas.publishing import ListingTextUpdate
from app.inventory.schemas.stock_item import StockItemUpdate
from app.inventory.services.feed_window import QUIET, send_due
from app.inventory.services.marketplace_transmission import assemble_and_transmit
from app.inventory.services.publishing import (
    LISTING_CHANGED_EVENT,
    add_media,
    list_media,
    publish,
    remove_media,
    reorder_media,
    unpublish,
    update_listing_text,
)
from app.inventory.services.stock_item import update_stock_item
from tests.inventory.test_inventory_marketplace_transmission import (
    FakeMarketplaceAdapter,
    _make_connection,
    _make_provider,
    _make_ready_item,
    _register_fake,
)

AS24 = MarketplaceChannel.AUTOSCOUT24
COMMERCIAL_CHANGED = "inventory.stock_item.commercial_changed"


def _messages(db, event_type: str, item_id) -> list[OutboxMessage]:
    return list(
        db.scalars(
            select(OutboxMessage)
            .where(OutboxMessage.event_type == event_type, OutboxMessage.aggregate_id == item_id)
            .order_by(OutboxMessage.occurred_at, OutboxMessage.id)
        ).all()
    )


def _published_and_delivered(db_session, monkeypatch, *, vin="1HGCM82633A957001"):
    """A car published on AS24 whose publish feed has gone out, so the next
    delivery counted is the one the edit causes."""

    tenant_id = uuid.uuid4()
    _make_connection(db_session, _make_provider(db_session), tenant_id=tenant_id)
    item = _make_ready_item(db_session, tenant_id, vin=vin)
    publish(db_session, item=item, channel=AS24, actor_id=uuid.uuid4())
    adapter = FakeMarketplaceAdapter()
    _register_fake(monkeypatch, adapter)
    assemble_and_transmit(db_session, tenant_id=tenant_id, channel=AS24)
    adapter.transmitted.clear()
    return item, adapter


def _deliver(db, message: OutboxMessage, handler) -> None:
    handler(db, message)
    db.commit()


def _send_after_window(engine) -> int:
    """The worker's pass, run once the window of every change so far has ended."""

    return send_due(
        sessionmaker(bind=engine, expire_on_commit=False), now=utcnow() + QUIET + dt.timedelta(seconds=1)
    )


def test_a_text_edit_on_a_published_car_resends_the_feed_with_the_new_text(db_session, engine, monkeypatch):
    item, adapter = _published_and_delivered(db_session, monkeypatch)

    update_listing_text(
        db_session, item=item, channel=AS24, data=ListingTextUpdate(zusatztitel="Neu: Winterräder"),
        actor_id=uuid.uuid4(),
    )

    (message,) = _messages(db_session, LISTING_CHANGED_EVENT, item.id)
    assert message.payload["channel"] == "autoscout24"
    assert message.payload["stockItemId"] == str(item.id)
    _deliver(db_session, message, handle_stock_item_listing_changed_message)
    assert adapter.transmitted == []  # due, not sent: the window waits for quiet

    _send_after_window(engine)
    assert len(adapter.transmitted) == 1
    (listing,) = adapter.transmitted[0]
    assert listing.title == "Neu: Winterräder"


def test_each_photo_write_on_a_published_car_states_a_fact_and_the_feed_goes_out_once(
    db_session, engine, monkeypatch
):
    item, adapter = _published_and_delivered(db_session, monkeypatch)

    def deliver_latest() -> None:
        message = _messages(db_session, LISTING_CHANGED_EVENT, item.id)[-1]
        assert message.payload["channel"] == "autoscout24"
        _deliver(db_session, message, handle_stock_item_listing_changed_message)

    add_media(db_session, item=item, url="https://example.com/photo2.jpg", actor_id=None)
    deliver_latest()
    media = list_media(db_session, tenant_id=item.tenant_id, stock_item_id=item.id)
    reorder_media(db_session, item=item, ordered_media_ids=[m.id for m in reversed(media)], actor_id=None)
    deliver_latest()
    remove_media(db_session, item=item, media_id=media[0].id, actor_id=None)
    deliver_latest()

    assert len(_messages(db_session, LISTING_CHANGED_EVENT, item.id)) == 3
    assert adapter.transmitted == []
    _send_after_window(engine)
    assert len(adapter.transmitted) == 1  # three writes inside one window: one delivery (KAN-1032)


def test_a_price_change_on_a_published_car_resends_the_feed_with_the_new_price(db_session, engine, monkeypatch):
    item, adapter = _published_and_delivered(db_session, monkeypatch)

    update_stock_item(
        db_session, item=item, data=StockItemUpdate(effective_price=Decimal("18500.00")), actor_id=uuid.uuid4()
    )

    message = _messages(db_session, COMMERCIAL_CHANGED, item.id)[-1]
    assert "effectivePrice" in message.payload["changedFields"]
    _deliver(db_session, message, handle_stock_item_commercial_changed_for_feed_message)

    _send_after_window(engine)
    assert len(adapter.transmitted) == 1
    (listing,) = adapter.transmitted[0]
    assert listing.price == Decimal("18500.00")


def test_a_burst_of_edits_leads_to_one_delivery(db_session, engine, monkeypatch):
    item, adapter = _published_and_delivered(db_session, monkeypatch)

    for title in ("Eins", "Zwei", "Drei"):
        update_listing_text(
            db_session, item=item, channel=AS24, data=ListingTextUpdate(zusatztitel=title), actor_id=uuid.uuid4()
        )
    add_media(db_session, item=item, url="https://example.com/photo2.jpg", actor_id=None)

    messages = _messages(db_session, LISTING_CHANGED_EVENT, item.id)
    assert len(messages) == 4
    for message in messages:
        _deliver(db_session, message, handle_stock_item_listing_changed_message)

    _send_after_window(engine)
    assert len(adapter.transmitted) == 1
    assert adapter.transmitted[0][0].title == "Drei"


def test_a_redelivered_fact_sends_nothing_twice(db_session, engine, monkeypatch):
    item, adapter = _published_and_delivered(db_session, monkeypatch)
    update_listing_text(
        db_session, item=item, channel=AS24, data=ListingTextUpdate(bemerkungen="Service neu"), actor_id=uuid.uuid4()
    )
    (message,) = _messages(db_session, LISTING_CHANGED_EVENT, item.id)

    for _ in range(2):
        consume_once(
            db_session, message=message, consumer_name="inventory.marketplace_transmission_on_listing_changed",
            handler=handle_stock_item_listing_changed_message,
        )
    (due,) = db_session.scalars(select(MarketplaceFeedDue)).all()
    assert due.changes == 1  # the redelivery recorded nothing
    _send_after_window(engine)
    assert len(adapter.transmitted) == 1


def test_a_feed_the_connection_refused_is_sent_on_the_retry(db_session, engine, monkeypatch):
    """A failed attempt is no delivery: the pass tries the due feed again
    after its backoff (KAN-1032; before, the outbox's retry of the fact did)."""

    item, _ = _published_and_delivered(db_session, monkeypatch)
    update_listing_text(
        db_session, item=item, channel=AS24, data=ListingTextUpdate(zusatztitel="Neu"), actor_id=uuid.uuid4()
    )
    (message,) = _messages(db_session, LISTING_CHANGED_EVENT, item.id)
    _deliver(db_session, message, handle_stock_item_listing_changed_message)

    _register_fake(monkeypatch, FakeMarketplaceAdapter(to_error=True))
    _send_after_window(engine)
    (due,) = db_session.scalars(select(MarketplaceFeedDue).execution_options(populate_existing=True)).all()
    assert due.attempts == 1
    assert "FTP connection refused" in due.last_error

    adapter = FakeMarketplaceAdapter()
    _register_fake(monkeypatch, adapter)
    send_due(sessionmaker(bind=engine, expire_on_commit=False), now=due.due_at)
    assert len(adapter.transmitted) == 1
    assert db_session.scalars(select(MarketplaceFeedDue).execution_options(populate_existing=True)).all() == []


def test_an_edit_on_a_car_not_published_states_nothing(db_session, monkeypatch):
    tenant_id = uuid.uuid4()
    _make_connection(db_session, _make_provider(db_session), tenant_id=tenant_id)
    item = _make_ready_item(db_session, tenant_id, vin="1HGCM82633A957002")

    update_listing_text(
        db_session, item=item, channel=AS24, data=ListingTextUpdate(zusatztitel="Entwurf"), actor_id=uuid.uuid4()
    )
    add_media(db_session, item=item, url="https://example.com/photo2.jpg", actor_id=None)

    assert _messages(db_session, LISTING_CHANGED_EVENT, item.id) == []


def test_a_fact_about_a_car_unpublished_since_sends_nothing(db_session, monkeypatch):
    """The unpublish's own consumer sends the feed without the car."""

    item, adapter = _published_and_delivered(db_session, monkeypatch)
    update_listing_text(
        db_session, item=item, channel=AS24, data=ListingTextUpdate(zusatztitel="Neu"), actor_id=uuid.uuid4()
    )
    unpublish(db_session, item=item, channel=AS24, confirm=True, actor_id=uuid.uuid4())
    (message,) = _messages(db_session, LISTING_CHANGED_EVENT, item.id)

    _deliver(db_session, message, handle_stock_item_listing_changed_message)
    assert adapter.transmitted == []


def test_a_price_change_on_a_car_not_published_sends_nothing(db_session, monkeypatch):
    tenant_id = uuid.uuid4()
    _make_connection(db_session, _make_provider(db_session), tenant_id=tenant_id)
    item = _make_ready_item(db_session, tenant_id, vin="1HGCM82633A957003")
    adapter = FakeMarketplaceAdapter()
    _register_fake(monkeypatch, adapter)

    update_stock_item(
        db_session, item=item, data=StockItemUpdate(effective_price=Decimal("18500.00")), actor_id=uuid.uuid4()
    )
    _deliver(
        db_session, _messages(db_session, COMMERCIAL_CHANGED, item.id)[-1],
        handle_stock_item_commercial_changed_for_feed_message,
    )
    assert adapter.transmitted == []
    row = db_session.scalar(select(StockItemPublishing).where(StockItemPublishing.stock_item_id == item.id))
    assert row is None or row.transmission_status != TransmissionStatus.TRANSMITTED
