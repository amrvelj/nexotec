"""KAN-1265 PR 9a-2: an order's «Bestellt bei» racing a merge of its contact never leaves the
order on the merged contact — the booking's race (`test_kan465_booking_racing_supplier_merge.py`),
for `PATCH …/stock-items/{id}/order`.

The order route takes Stock's advisory lock on the contact (`services/supplier_lock.py`) before
the item's row lock, and `record_order` again before it reads the contact; the
`inventory.contact_merged` consumer takes it before it reads any stock item. These tests call the
route function itself, in two Postgres sessions (advisory locks), with the pattern of the
booking's test.
"""

import datetime as dt
import threading
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.auth import AccessRole, Principal
from app.core.errors import UnprocessableEntityError
from app.core.outbox_model import OutboxMessage
from app.inventory import consumers as inventory_consumers
from app.inventory.api import stock_items as stock_items_api
from app.inventory.consumers import handle_contact_merged_message
from app.inventory.models.stock_item import StockItem, StockItemCondition
from app.inventory.schemas.stock_item import StockItemCreate, StockItemOrderUpdate
from app.inventory.services import stock_order
from app.inventory.services.stock_item import create_stock_item
from tests.contact.test_contact_vehicle_party_close_rule import _merge, _run, _wait_until_a_backend_waits_on_a_lock
from tests.inventory.test_inventory_purchase import _make_dealership
from tests.race_support import LOCK_WAIT_SECONDS, hold_until_released, wait_until_paused
from tests.stock_support import supplier_contact


@pytest.fixture
def _postgres(engine):
    if engine.dialect.name != "postgresql":
        pytest.skip("advisory locks are Postgres-only; the SQLite lane serialises writers itself")


def _setup(db_session):
    dealership = _make_dealership(db_session)
    duplicate = supplier_contact(db_session, tenant_id=dealership.id, name="AMAG Impot", business=True)
    survivor = supplier_contact(db_session, tenant_id=dealership.id, name="AMAG Import", business=True)
    item = create_stock_item(
        db_session,
        tenant_id=dealership.id,
        data=StockItemCreate(vehicle_label="VW ID.4", condition=StockItemCondition.NEW),
        actor_id=uuid.uuid4(),
    )
    db_session.commit()
    return dealership, duplicate, survivor, item.id, item.version


def _order(session, dealership, item_id, version, contact_id) -> None:
    """The order route itself: the supplier lock, the item's row lock, If-Match, the order."""

    principal = Principal(
        user_id=uuid.uuid4(), tenant_id=dealership.id, group_id=dealership.dealer_group_id,
        memberships=frozenset({dealership.id}), active_location_id=None,
        roles=frozenset({AccessRole.SALES}), is_dealer_manager=True,
    )
    stock_items_api.record_order(
        item_id,
        StockItemOrderUpdate(ordered_from_contact_id=contact_id, order_date=dt.date(2026, 12, 20)),
        if_match=version,
        principal=principal,
        db=session,
    )


def _consume(session, duplicate_id) -> None:
    message = session.scalars(
        select(OutboxMessage).where(OutboxMessage.event_type == "contact.merged", OutboxMessage.aggregate_id == duplicate_id)
    ).one()
    handle_contact_merged_message(session, message)
    session.commit()


def _pause(monkeypatch, module, name: str, thread: str):
    reached, release = threading.Event(), threading.Event()
    real = getattr(module, name)

    def paused(*args, **kwargs):
        result = real(*args, **kwargs)
        if threading.current_thread().name == thread and not reached.is_set():
            reached.set()
            hold_until_released(release)
        return result

    monkeypatch.setattr(module, name, paused)
    return reached, release


def test_an_order_in_flight_during_the_merge_is_moved_to_the_survivor(_postgres, engine, db_session, monkeypatch):
    dealership, duplicate, survivor, item_id, version = _setup(db_session)
    reached, release = _pause(monkeypatch, stock_order, "supplier_contact_or_422", "order")
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    errors: list[Exception] = []

    def ordering():
        with factory() as session:
            _order(session, dealership, item_id, version, duplicate)

    def consuming():
        with factory() as session:
            _consume(session, duplicate)

    orderer = _run("order", errors, ordering)
    try:
        wait_until_paused(reached, orderer, errors, "the order never read its supplier")
        with factory() as merging:
            _merge(merging, duplicate, survivor, dealership.dealer_group_id)  # commits; takes no Stock lock
        consumer = _run("consumer", errors, consuming)
        _wait_until_a_backend_waits_on_a_lock(engine)  # the consumer waits on the order's lock
        release.set()
        orderer.join(timeout=LOCK_WAIT_SECONDS)
        consumer.join(timeout=LOCK_WAIT_SECONDS)
    finally:
        release.set()

    assert not orderer.is_alive() and not consumer.is_alive()
    assert errors == []
    db_session.expire_all()
    stored = db_session.get(StockItem, item_id)
    assert (stored.ordered_from_contact_id, stored.ordered_from_label) == (survivor, "AMAG Import")


def test_an_order_while_the_consumer_moves_the_duplicates_items_waits_and_is_refused(
    _postgres, engine, db_session, monkeypatch
):
    dealership, duplicate, survivor, item_id, version = _setup(db_session)
    with sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)() as merging:
        _merge(merging, duplicate, survivor, dealership.dealer_group_id)
    reached, release = _pause(monkeypatch, inventory_consumers, "resolve_live_contact_id", "consumer")
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    errors: list[Exception] = []

    def consuming():
        with factory() as session:
            _consume(session, duplicate)

    def ordering():
        with factory() as session:
            _order(session, dealership, item_id, version, duplicate)

    consumer = _run("consumer", errors, consuming)
    try:
        wait_until_paused(reached, consumer, errors, "the consumer never took its lock")
        orderer = _run("order", errors, ordering)
        _wait_until_a_backend_waits_on_a_lock(engine)  # the order waits on the consumer's lock
        release.set()
        consumer.join(timeout=LOCK_WAIT_SECONDS)
        orderer.join(timeout=LOCK_WAIT_SECONDS)
    finally:
        release.set()

    assert not orderer.is_alive() and not consumer.is_alive()
    assert len(errors) == 1 and isinstance(errors[0], UnprocessableEntityError)
    assert errors[0].details == {"reason": "supplier_contact_merged", "field": "orderedFromContactId"}
    db_session.expire_all()
    stored = db_session.get(StockItem, item_id)
    assert (stored.ordered_from_contact_id, stored.order_date, stored.version) == (None, None, version)
