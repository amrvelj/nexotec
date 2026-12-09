"""KAN-963 (ADR-267; review finding): what the contact's advisory lock is for, in two sessions.

`services/locks.py::lock_supplier_contact` is taken by a save of a supplier's parts data and by
the consumer `parts.contact_merged` (the duplicate's and the survivor's, sorted). Without it:

- a save naming the duplicate that read the contact as live commits after the consumer ran,
  and its row stays on the merged contact for good;
- two first saves for one contact both read «no row» — the unique constraint then refuses one
  with an error nobody wrote a sentence for;
- a first save for the survivor inserts its row between the consumer's read and its flush, and
  the consumer dies on the unique constraint;
- a consumer that read where the chain ends, and only then took the lock, moves the row onto a
  survivor that was merged on in between — after the consumer of that later merge has passed.

The first four fail without the lock they name: the second session must be seen **waiting**
(`pg_locks`), not merely finish in a lucky order. The last waits on nothing: it lets a later
merge and its consumer run to the end while the first consumer stands between its read of the
chain and its lock, and fails without the second read. Postgres only (`tests/postgres_only.py`); the pattern of
Stock's `test_kan465_booking_racing_supplier_merge.py`.
"""

import threading
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.errors import ConflictError
from app.core.outbox_model import OutboxMessage
from app.parts import consumers as parts_consumers
from app.parts.consumers import handle_contact_merged_message
from app.parts.models.supplier import Supplier
from app.parts.services import suppliers as suppliers_service
from tests import parts_support as p
from tests.contact.test_contact_vehicle_party_close_rule import _merge, _run
from tests.postgres_only import ROW_LOCKS
from tests.race_support import (
    LOCK_WAIT_SECONDS,
    hold_until_released,
    wait_until_a_backend_waits_on_a_lock,
    wait_until_paused,
)
from tests.stock_support import supplier_contact
from tests.token_support import dealer_group_of

# Two sessions and the locks between them: the SQLite lane has one connection and no locks.
pytestmark = ROW_LOCKS


@pytest.fixture()
def shop(client, db_session):
    dealership_id = p.betrieb(client, db_session)
    duplicate = supplier_contact(db_session, tenant_id=dealership_id, name="Teile Keler AG", business=True)
    survivor = supplier_contact(db_session, tenant_id=dealership_id, name="Teile Keller AG", business=True)
    db_session.commit()
    return dealership_id, dealer_group_of(dealership_id), duplicate, survivor


def _save(session, dealership_id, group_id, contact_id, number: str) -> None:
    """What the PATCH route does after its guards: the service, then the commit."""

    suppliers_service.save_supplier(
        session,
        dealership_id=dealership_id,
        group_id=group_id,
        contact_id=contact_id,
        expected_version=0,
        actor_id=uuid.uuid4(),
        changes={"account_number": number},
    )
    session.commit()


def _consume(session, duplicate_id) -> None:
    message = session.scalars(
        select(OutboxMessage).where(OutboxMessage.event_type == "contact.merged", OutboxMessage.aggregate_id == duplicate_id)
    ).one()
    handle_contact_merged_message(session, message)
    session.commit()


def _pause(monkeypatch, module, name: str, thread: str):
    """`module.name` returns as usual; in the thread named `thread` it then waits to be released
    — once, so the session holds what it took before the call and has read what the call read."""

    reached, release = threading.Event(), threading.Event()
    real = getattr(module, name)

    def paused(*args, **kwargs):
        result = real(*args, **kwargs)
        if threading.current_thread().name == thread and not reached.is_set():
            reached.set()
            hold_until_released(release)  # KAN-988: never resumes on a timer
        return result

    monkeypatch.setattr(module, name, paused)
    return reached, release


def _rows(db_session) -> list[tuple[uuid.UUID, str | None]]:
    db_session.expire_all()
    return [(row.contact_id, row.account_number) for row in db_session.scalars(select(Supplier).order_by(Supplier.id))]


def test_a_save_in_flight_during_the_merge_is_moved_to_the_survivor(engine, db_session, shop, monkeypatch):
    dealership_id, group_id, duplicate, survivor = shop
    # The save has taken the duplicate's lock and read the contact as live.
    reached, release = _pause(monkeypatch, suppliers_service, "supplier_contact", "saving")
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    errors: list[Exception] = []

    def saving():
        with factory() as session:
            _save(session, dealership_id, group_id, duplicate, "104482")

    def consuming():
        with factory() as session:
            _consume(session, duplicate)

    saver = _run("saving", errors, saving)
    try:
        wait_until_paused(reached, saver, errors, "the save never read its contact")
        with factory() as merging:
            _merge(merging, duplicate, survivor, group_id)  # commits; takes no Parts lock
        consumer = _run("consumer", errors, consuming)
        wait_until_a_backend_waits_on_a_lock(engine)  # the consumer waits on the save's lock
        release.set()
        saver.join(timeout=LOCK_WAIT_SECONDS)
        consumer.join(timeout=LOCK_WAIT_SECONDS)
    finally:
        release.set()

    assert not saver.is_alive() and not consumer.is_alive()
    assert errors == []
    assert _rows(db_session) == [(survivor, "104482")]


def test_a_save_while_the_consumer_moves_the_row_waits_and_reads_the_contact_merged(
    engine, db_session, shop, monkeypatch
):
    dealership_id, group_id, duplicate, survivor = shop
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as merging:
        _merge(merging, duplicate, survivor, group_id)
    # The consumer holds both locks and found no row to move; it has not committed.
    reached, release = _pause(monkeypatch, parts_consumers, "repoint_merged_supplier", "consumer")
    errors: list[Exception] = []

    def consuming():
        with factory() as session:
            _consume(session, duplicate)

    def saving():
        with factory() as session:
            _save(session, dealership_id, group_id, duplicate, "104482")

    consumer = _run("consumer", errors, consuming)
    try:
        wait_until_paused(reached, consumer, errors, "the consumer never ran")
        saver = _run("saving", errors, saving)
        wait_until_a_backend_waits_on_a_lock(engine)  # the save waits on the consumer's lock
        release.set()
        consumer.join(timeout=LOCK_WAIT_SECONDS)
        saver.join(timeout=LOCK_WAIT_SECONDS)
    finally:
        release.set()

    assert not saver.is_alive() and not consumer.is_alive()
    # The duplicate reads as merged once the save gets the lock: not found, nothing kept.
    assert [type(error).__name__ for error in errors] == ["NotFoundError"]
    assert _rows(db_session) == []


def test_two_first_saves_for_one_contact_keep_one_row_and_tell_the_second_it_is_stale(
    engine, db_session, shop, monkeypatch
):
    dealership_id, group_id, _duplicate, contact_id = shop
    reached, release = _pause(monkeypatch, suppliers_service, "supplier_contact", "first")
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    errors: list[Exception] = []

    def first():
        with factory() as session:
            _save(session, dealership_id, group_id, contact_id, "A")

    def second():
        with factory() as session:
            _save(session, dealership_id, group_id, contact_id, "B")

    one = _run("first", errors, first)
    try:
        wait_until_paused(reached, one, errors, "the first save never read its contact")
        two = _run("second", errors, second)
        wait_until_a_backend_waits_on_a_lock(engine)  # the second waits on the contact's lock
        release.set()
        one.join(timeout=LOCK_WAIT_SECONDS)
        two.join(timeout=LOCK_WAIT_SECONDS)
    finally:
        release.set()

    assert not one.is_alive() and not two.is_alive()
    assert len(errors) == 1 and isinstance(errors[0], ConflictError)
    assert errors[0].details == {"ifMatchVersion": 0, "currentVersion": 1}
    assert _rows(db_session) == [(contact_id, "A")]


def test_a_first_save_for_the_survivor_while_the_consumer_runs_waits_and_meets_the_moved_row(
    engine, db_session, shop, monkeypatch
):
    """The consumer holds the survivor's lock too: without it the save inserts the survivor's
    row between the consumer's read and its flush, and the consumer dies on the constraint."""

    dealership_id, group_id, duplicate, survivor = shop
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as session:
        _save(session, dealership_id, group_id, duplicate, "104482")
    with factory() as merging:
        _merge(merging, duplicate, survivor, group_id)
    # Paused inside the move: both locks held, the duplicate's rows read and locked.
    reached, release = _pause(monkeypatch, suppliers_service, "get_contact_or_404", "consumer")
    errors: list[Exception] = []

    def consuming():
        with factory() as session:
            _consume(session, duplicate)

    def saving():
        with factory() as session:
            _save(session, dealership_id, group_id, survivor, "K-20317")

    consumer = _run("consumer", errors, consuming)
    try:
        wait_until_paused(reached, consumer, errors, "the consumer never read the survivor's name")
        saver = _run("saving", errors, saving)
        wait_until_a_backend_waits_on_a_lock(engine)  # the save waits on the survivor's lock
        release.set()
        consumer.join(timeout=LOCK_WAIT_SECONDS)
        saver.join(timeout=LOCK_WAIT_SECONDS)
    finally:
        release.set()

    assert not saver.is_alive() and not consumer.is_alive()
    # The save's «no row yet» (If-Match 0) is stale: the moved row is the survivor's, version 2.
    assert len(errors) == 1 and isinstance(errors[0], ConflictError)
    assert errors[0].details == {"ifMatchVersion": 0, "currentVersion": 2}
    assert _rows(db_session) == [(survivor, "104482")]


def test_a_survivor_merged_on_while_the_consumer_waits_does_not_keep_the_row(engine, db_session, shop, monkeypatch):
    """The consumer reads where the chain ends **again once it holds that contact's lock**.
    Without the second read: it resolved the survivor as live, the survivor was merged on and
    that merge's consumer ran (nothing to move yet), and the row then lands on a merged contact
    for good — no later fact moves it."""

    dealership_id, group_id, duplicate, survivor = shop
    final = supplier_contact(db_session, tenant_id=dealership_id, name="Teile Keller Holding AG", business=True)
    db_session.commit()
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as session:
        _save(session, dealership_id, group_id, duplicate, "104482")
    with factory() as merging:
        _merge(merging, duplicate, survivor, group_id)
    # The first consumer has read the survivor as live and holds no lock yet.
    reached, release = _pause(monkeypatch, parts_consumers, "resolve_live_contact_id", "consumer")
    errors: list[Exception] = []

    def consuming():
        with factory() as session:
            _consume(session, duplicate)

    consumer = _run("consumer", errors, consuming)
    try:
        wait_until_paused(reached, consumer, errors, "the consumer never read where the chain ends")
        with factory() as merging:
            _merge(merging, survivor, final, group_id)
        with factory() as session:
            _consume(session, survivor)  # the later merge's consumer: nothing on the survivor yet
        release.set()
        consumer.join(timeout=LOCK_WAIT_SECONDS)
    finally:
        release.set()

    assert not consumer.is_alive()
    assert errors == []
    assert _rows(db_session) == [(final, "104482")]
