"""KAN-1032 (ADR-307) — edits to a published car wait for quiet before the
AutoScout24 feed goes out.

Before: each `listing_changed` / `commercial_changed` fact sent the channel's
full feed unless a feed delivered after it already held it (ADR-297), so a
dealer's edits spaced further apart than the worker's 1-second poll each sent
their own delivery. Now the consumers record the feed as due
(`inventory_marketplace_feed_due`) and the worker's pass `send_due` sends it
30 s after the latest change, at most 5 minutes after the first.
"""

import datetime as dt
import threading
import uuid

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.base import utcnow
from app.core.reconciliation import find_rows_in_state
from app.inventory import reconciliation
from app.inventory.consumers import handle_stock_item_listing_changed_message
from app.inventory.models.marketplace_feed_due import MarketplaceFeedDue
from app.inventory.models.stock_item_publishing import MarketplaceChannel
from app.inventory.schemas.publishing import ListingTextUpdate
from app.inventory.services.feed_window import CAP, QUIET, backoff, record_change, send_due
from app.inventory.services.publishing import LISTING_CHANGED_EVENT, update_listing_text
from app.outbox_drain import drain_pending_events
from tests.inventory.test_inventory_marketplace_transmission import FakeMarketplaceAdapter, _register_fake
from tests.inventory.test_kan957_feed_resent_on_listing_change import _messages, _published_and_delivered
from tests.race_support import wait_until_a_backend_waits_on_a_lock

AS24 = MarketplaceChannel.AUTOSCOUT24
SECOND = dt.timedelta(seconds=1)


def _factory(engine) -> sessionmaker:
    return sessionmaker(bind=engine, expire_on_commit=False)


def _rows(db) -> list[MarketplaceFeedDue]:
    return list(db.scalars(select(MarketplaceFeedDue).execution_options(populate_existing=True)).all())


def _edit(db, item, title: str) -> None:
    """A dealer's save: the listing text written, its fact delivered to the consumer."""

    update_listing_text(db, item=item, channel=AS24, data=ListingTextUpdate(zusatztitel=title), actor_id=uuid.uuid4())
    message = _messages(db, LISTING_CHANGED_EVENT, item.id)[-1]
    handle_stock_item_listing_changed_message(db, message)
    db.commit()


def test_three_facts_ten_seconds_apart_make_one_row_and_no_delivery(db_session, monkeypatch):
    item, adapter = _published_and_delivered(db_session, monkeypatch)
    t0 = utcnow()
    for offset in (0, 10, 20):
        record_change(db_session, tenant_id=item.tenant_id, channel=AS24, occurred_at=t0 + offset * SECOND)
        db_session.commit()

    (row,) = _rows(db_session)
    assert row.changes == 3
    assert row.first_change_at == t0
    assert row.due_at == t0 + 20 * SECOND + QUIET
    assert adapter.transmitted == []


def test_the_pass_sends_nothing_before_the_window_ends_and_exactly_one_feed_after(db_session, engine, monkeypatch):
    item, adapter = _published_and_delivered(db_session, monkeypatch)
    t0 = utcnow()
    for offset in (0, 10, 20):
        record_change(db_session, tenant_id=item.tenant_id, channel=AS24, occurred_at=t0 + offset * SECOND)
        db_session.commit()

    assert send_due(_factory(engine), now=t0 + 49 * SECOND) == 0
    assert adapter.transmitted == []

    assert send_due(_factory(engine), now=t0 + 51 * SECOND) == 1
    assert len(adapter.transmitted) == 1
    assert _rows(db_session) == []
    assert send_due(_factory(engine), now=t0 + 120 * SECOND) == 0
    assert len(adapter.transmitted) == 1


def test_an_edit_committed_between_two_deliveries_sends_a_second_feed_with_it(db_session, engine, monkeypatch):
    item, adapter = _published_and_delivered(db_session, monkeypatch)

    _edit(db_session, item, "Eins")
    send_due(_factory(engine), now=utcnow() + QUIET + SECOND)
    assert [listing.title for (listing,) in adapter.transmitted] == ["Eins"]

    _edit(db_session, item, "Zwei")
    assert len(adapter.transmitted) == 1  # waits for its own window
    send_due(_factory(engine), now=utcnow() + QUIET + SECOND)
    assert [listing.title for (listing,) in adapter.transmitted] == ["Eins", "Zwei"]


def test_edits_that_never_go_quiet_still_send_a_feed_five_minutes_after_the_first(db_session, engine, monkeypatch):
    item, adapter = _published_and_delivered(db_session, monkeypatch)
    t0 = utcnow()
    for offset in range(0, 361, 20):  # a change every 20 s for six minutes
        record_change(db_session, tenant_id=item.tenant_id, channel=AS24, occurred_at=t0 + offset * SECOND)
        db_session.commit()

    (row,) = _rows(db_session)
    assert row.due_at == t0 + CAP
    assert send_due(_factory(engine), now=t0 + CAP) == 1
    assert len(adapter.transmitted) == 1


def test_a_change_recorded_while_the_feed_is_sent_keeps_the_row_for_its_own_window(db_session, engine, monkeypatch):
    """The feed was assembled before the change: deleting the row would lose it."""

    item, _ = _published_and_delivered(db_session, monkeypatch)
    t0 = utcnow() - dt.timedelta(minutes=1)
    record_change(db_session, tenant_id=item.tenant_id, channel=AS24, occurred_at=t0)
    db_session.commit()

    class ChangeDuringSend(FakeMarketplaceAdapter):
        def transmit_feed(self, listings):
            super().transmit_feed(listings)
            other = _factory(engine)()
            try:
                record_change(other, tenant_id=item.tenant_id, channel=AS24, occurred_at=utcnow())
                other.commit()
            finally:
                other.close()

    adapter = ChangeDuringSend()
    _register_fake(monkeypatch, adapter)
    assert send_due(_factory(engine)) == 1
    assert len(adapter.transmitted) == 1

    (row,) = _rows(db_session)
    assert row.changes == 2
    assert row.claimed_until is None
    assert row.due_at == row.last_change_at + QUIET


def test_a_refused_delivery_backs_off_and_goes_out_on_a_later_pass(db_session, engine, monkeypatch):
    item, _ = _published_and_delivered(db_session, monkeypatch)
    t0 = utcnow() - dt.timedelta(minutes=1)
    record_change(db_session, tenant_id=item.tenant_id, channel=AS24, occurred_at=t0)
    db_session.commit()

    _register_fake(monkeypatch, FakeMarketplaceAdapter(to_error=True))
    now = utcnow()
    assert send_due(_factory(engine), now=now) == 1
    (row,) = _rows(db_session)
    assert (row.attempts, row.claimed_until, row.due_at) == (1, None, now + backoff(1))
    assert "FTP connection refused" in row.last_error

    # A change meanwhile does not bring a failing connection's retry forward.
    record_change(db_session, tenant_id=item.tenant_id, channel=AS24, occurred_at=now)
    db_session.commit()
    assert _rows(db_session)[0].due_at == now + backoff(1)

    adapter = FakeMarketplaceAdapter()
    _register_fake(monkeypatch, adapter)
    assert send_due(_factory(engine), now=now + backoff(1) - SECOND) == 0
    assert send_due(_factory(engine), now=now + backoff(1)) == 1
    assert len(adapter.transmitted) == 1
    assert _rows(db_session) == []


def test_backoff_doubles_from_thirty_seconds_to_at_most_an_hour():
    assert [backoff(n).total_seconds() for n in (1, 2, 3, 8, 20)] == [30, 60, 120, 3600, 3600]


def test_a_row_another_worker_holds_or_has_claimed_is_not_sent_twice(db_session, engine, monkeypatch):
    item, adapter = _published_and_delivered(db_session, monkeypatch)
    record_change(db_session, tenant_id=item.tenant_id, channel=AS24, occurred_at=utcnow() - dt.timedelta(minutes=1))
    db_session.commit()

    # Another worker's claim transaction holds the row: this pass skips it, it does not wait.
    holder = _factory(engine)()
    try:
        holder.scalars(select(MarketplaceFeedDue).with_for_update()).all()
        assert send_due(_factory(engine)) == 0
    finally:
        holder.rollback()
        holder.close()

    # Another worker has claimed it and is sending: skipped until the claim runs out.
    (row,) = _rows(db_session)
    row.claimed_until = utcnow() + dt.timedelta(minutes=5)
    db_session.commit()
    assert send_due(_factory(engine)) == 0
    assert adapter.transmitted == []

    # That worker died: once its claim has run out the feed goes out.
    assert send_due(_factory(engine), now=utcnow() + dt.timedelta(minutes=6)) == 1
    assert len(adapter.transmitted) == 1


def test_two_passes_at_once_send_one_feed(db_session, engine, monkeypatch):
    item, _ = _published_and_delivered(db_session, monkeypatch)
    record_change(db_session, tenant_id=item.tenant_id, channel=AS24, occurred_at=utcnow() - dt.timedelta(minutes=1))
    db_session.commit()

    started = threading.Barrier(2)

    adapter = FakeMarketplaceAdapter()
    _register_fake(monkeypatch, adapter)
    counts: list[int] = []

    def run() -> None:
        started.wait()
        counts.append(send_due(_factory(engine)))

    threads = [threading.Thread(target=run) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(counts) == [0, 1]
    assert len(adapter.transmitted) == 1


def test_reconciliation_reports_a_feed_not_sent_fifteen_minutes_after_its_window(db_session):
    tenant_id = uuid.uuid4()
    now = utcnow()
    record_change(db_session, tenant_id=tenant_id, channel=AS24, occurred_at=now - CAP - dt.timedelta(minutes=16))
    # Another Betrieb's feed, inside its window: not reported (KAN-1081: once another channel's).
    record_change(db_session, tenant_id=uuid.uuid4(), channel=AS24, occurred_at=now - CAP)
    db_session.commit()

    (check,) = [
        c for c in reconciliation.CHECKS if getattr(c, "label", "").startswith("inventory_marketplace_feed_due not sent")
    ]
    (overdue,) = [r for r in _rows(db_session) if r.tenant_id == tenant_id]
    assert find_rows_in_state(db_session, check) == [(overdue.id, overdue.id)]


def test_staging_drain_sends_the_feeds_that_are_due(db_session, engine, monkeypatch):
    """Staging runs no worker: its drain runs the pass after the consumers."""

    item, adapter = _published_and_delivered(db_session, monkeypatch)
    record_change(db_session, tenant_id=item.tenant_id, channel=AS24, occurred_at=utcnow() - dt.timedelta(minutes=1))
    db_session.commit()

    drain_pending_events(_factory(engine))
    # The setup's own `published` fact is drained too (its consumer sends at once); the second
    # feed is the pass's.
    assert len(adapter.transmitted) == 2
    assert _rows(db_session) == []


def test_staging_drain_sends_a_feed_whose_edit_is_seconds_old(db_session, engine, monkeypatch):
    """The drain delivers everything once and stops: it does not leave a fresh edit's feed waiting
    for a window no worker will ever close on staging."""

    item, adapter = _published_and_delivered(db_session, monkeypatch)
    drain_pending_events(_factory(engine))  # the setup's own `published` fact
    adapter.transmitted.clear()
    update_listing_text(
        db_session, item=item, channel=AS24, data=ListingTextUpdate(zusatztitel="Gerade eben"), actor_id=uuid.uuid4()
    )

    drain_pending_events(_factory(engine))
    assert [listing.title for (listing,) in adapter.transmitted] == ["Gerade eben"]
    assert _rows(db_session) == []


def test_a_change_recorded_while_a_pass_deletes_the_row_inserts_it_again(db_session, engine, monkeypatch):
    """The consumer's insert meets the row, then the pass deletes it before the consumer's lock:
    the consumer inserts it again instead of failing (no harness retry for the feed)."""

    item, _ = _published_and_delivered(db_session, monkeypatch)
    record_change(db_session, tenant_id=item.tenant_id, channel=AS24, occurred_at=utcnow() - dt.timedelta(minutes=1))
    db_session.commit()

    holder = _factory(engine)()
    holder.scalars(select(MarketplaceFeedDue).with_for_update()).one()  # the pass's `_finish`
    errors: list[BaseException] = []

    def consumer() -> None:
        session = _factory(engine)()
        try:
            record_change(session, tenant_id=item.tenant_id, channel=AS24, occurred_at=utcnow())
            session.commit()
        except BaseException as exc:  # noqa: BLE001 - reported by the assertion below
            errors.append(exc)
        finally:
            session.close()

    thread = threading.Thread(target=consumer)
    thread.start()
    try:
        wait_until_a_backend_waits_on_a_lock(engine)
        for row in holder.scalars(select(MarketplaceFeedDue)).all():
            holder.delete(row)
        holder.commit()
    finally:
        thread.join()
        holder.close()

    assert errors == []
    (row,) = _rows(db_session)
    assert row.changes == 1  # a new row for the change the deleted one never held


def test_a_drain_whose_feed_pass_fails_still_reports_the_drained_outbox(engine, monkeypatch, caplog):
    from app.inventory.services import feed_window

    def boom(factory, *, now=None, flush=False):
        raise RuntimeError("database gone")

    monkeypatch.setattr(feed_window, "send_due", boom)
    result = drain_pending_events(_factory(engine))
    assert result.more_pending is False
    assert "marketplace feed pass failed" in caplog.text


def test_the_worker_loop_runs_the_pass(monkeypatch):
    from app import worker

    calls: list[object] = []
    monkeypatch.setattr(worker, "send_due_marketplace_feeds", lambda factory: calls.append(factory) or 0)
    monkeypatch.setattr(worker, "poll_once", lambda db, transport: _NoClaims())
    monkeypatch.setattr(worker, "run_due_daily_jobs", lambda db: [])
    monkeypatch.setattr(worker, "_heartbeat", lambda db, transport: None)
    monkeypatch.setattr(worker, "_run_due_work", lambda: None)  # KAN-1592: not this test's
    for name in ("register_daily_jobs", "register_process_registries"):
        monkeypatch.setattr(worker, name, lambda: None)
    monkeypatch.setattr(worker, "register_handlers", lambda transport: None)
    monkeypatch.setattr(worker, "register_mail_grant_revokers", lambda factory: None)
    monkeypatch.setattr(worker, "freeze_start_up_heap", lambda: 0)  # KAN-1226: not the test process's heap
    worker.run(max_iterations=1)
    assert calls == [worker.SessionLocal]


def test_the_worker_loop_survives_a_pass_that_raises(monkeypatch, caplog):
    from app import worker
    from app.inventory.services import feed_window

    def boom(factory, *, now=None, flush=False):
        raise RuntimeError("database gone")

    monkeypatch.setattr(feed_window, "send_due", boom)
    monkeypatch.setattr(worker, "poll_once", lambda db, transport: _NoClaims())
    monkeypatch.setattr(worker, "run_due_daily_jobs", lambda db: [])
    monkeypatch.setattr(worker, "_heartbeat", lambda db, transport: None)
    monkeypatch.setattr(worker, "_run_due_work", lambda: None)  # KAN-1592: not this test's
    for name in ("register_daily_jobs", "register_process_registries"):
        monkeypatch.setattr(worker, name, lambda: None)
    monkeypatch.setattr(worker, "register_handlers", lambda transport: None)
    monkeypatch.setattr(worker, "register_mail_grant_revokers", lambda factory: None)
    monkeypatch.setattr(worker, "freeze_start_up_heap", lambda: 0)  # KAN-1226: not the test process's heap
    worker.run(max_iterations=1)
    assert "marketplace feed pass failed" in caplog.text


class _NoClaims:
    claimed = published = retried = dead = 0

