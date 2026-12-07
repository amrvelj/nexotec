"""KAN-1001 — a `contact.merged` consumer moves its records to the contact
the merge chain ends at when it commits, whatever the order of two deliveries.

The window, with contacts A, B, C (two deliveries in flight at once):

1. A is merged into B. Consumer 1 (the fact A→B) reads the end of B's chain: B.
2. B is merged into C, and that fact's consumer 2 runs: nothing of A's is on
   B yet, so it moves nothing of A's.
3. Consumer 1 moves A's records to B — a merged contact no later fact moves.

Before, each consumer read the end once, holding only the duplicate's lock,
so step 2 ran to its end and A's record stayed on B. Now each consumer reads
the end under its lock (`app/core/merge_chain.py::locked_end_of_chain`): in
step 2 consumer 2 waits on B's lock until consumer 1 commits, then moves A's
record on to C. One test per consumer (Sales, Stock, Aftersales, Valuation),
two sessions, Postgres only (advisory locks).

Consumer 1 is paused inside its move — after it has read the end of the chain
— while B is merged into C and consumer 2 starts. The test waits until
consumer 2 has either finished (the bug) or waits on a lock (the fix), then
lets consumer 1 commit.
"""

import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from types import ModuleType

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.merge_chain import locked_end_of_chain
from app.core.outbox_model import OutboxMessage
from tests.race_support import LOCK_WAIT_SECONDS, hold_until_released
from tests.sales.test_sales_contact_merged_consumer import _contact, _merge


@pytest.fixture
def _postgres(engine):
    if engine.dialect.name != "postgresql":
        pytest.skip("advisory locks are Postgres-only; the SQLite lane serialises writers itself")


@dataclass(frozen=True)
class Consumer:
    module: ModuleType  # where the handler looks its move function up
    move: str  # the move function's name, paused in consumer 1
    handler: Callable[[Session, OutboxMessage], object]
    record_on: Callable[[Session, uuid.UUID, uuid.UUID, uuid.UUID], Callable[[Session], uuid.UUID | None]]


def _sales_offer(db, tenant_id, group_id, contact_id):
    from app.sales.models.offer import SalesOffer
    from tests.sales.test_sales_contact_merged_consumer import _offer

    offer_id = _offer(db, tenant_id, group_id, contact_id).id
    return lambda s: s.get(SalesOffer, offer_id).contact_id


def _stock_item(db, tenant_id, group_id, contact_id):
    from app.inventory.models.stock_item import StockItem
    from app.inventory.schemas.stock_item import StockItemCreate
    from app.inventory.services.stock_item import create_stock_item

    item = create_stock_item(
        db, tenant_id=tenant_id, data=StockItemCreate(vehicle_label="VW Golf", condition="used"), actor_id=None
    )
    item.supplier_contact_id, item.supplier_label = contact_id, "Anna Keller"
    item_id = item.id
    return lambda s: s.get(StockItem, item_id).supplier_contact_id


def _workshop_order(db, tenant_id, group_id, contact_id):
    from app.aftersales.models.service_order import ServiceOrder
    from app.vehicle.services.vehicle_mdm import create_vehicle_mdm
    from tests.aftersales.service_order_support import insert_order

    car = create_vehicle_mdm(db, vin=f"WVWZZZ1KZAW{uuid.uuid4().int % 1_000_000:06d}", catalogue_variant_id=None)
    order_id = insert_order(db, tenant_id=tenant_id, contact_id=contact_id, vehicle_id=car.id)
    return lambda s: s.get(ServiceOrder, order_id).contact_id


def _valuation(db, tenant_id, group_id, contact_id):
    from decimal import Decimal

    from app.valuation.models.valuation import Valuation, ValuationSource
    from app.valuation.schemas.valuation import ValuationCreate
    from app.valuation.services.valuation import create_valuation

    valuation = create_valuation(
        db, tenant_id=tenant_id, group_id=group_id,
        data=ValuationCreate(
            vin="WVWZZZ1KZAW100101", vehicle_make="VW", vehicle_model="Golf", contact_id=contact_id,
            source=ValuationSource.MANUAL, final_offer=Decimal("9000.00"),
        ),
        actor_id=uuid.uuid4(),
    )
    valuation_id = valuation.id
    return lambda s: s.get(Valuation, valuation_id).contact_id


def _consumers() -> dict[str, Consumer]:
    from app.aftersales.consumers import handle_contact_merged_message as aftersales_handler
    from app.aftersales.services import order_references
    from app.inventory import consumers as inventory_consumers
    from app.sales import consumers as sales_consumers
    from app.valuation import consumers as valuation_consumers

    return {
        "sales.contact_merged": Consumer(
            sales_consumers, "repoint_merged_contact_records", sales_consumers.handle_contact_merged_message, _sales_offer
        ),
        "inventory.contact_merged": Consumer(
            inventory_consumers, "repoint_merged_supplier", inventory_consumers.handle_contact_merged_message, _stock_item
        ),
        "aftersales.contact_merged": Consumer(
            order_references, "repoint_orders_on_contact_merge", aftersales_handler, _workshop_order
        ),
        "valuation.contact_merged": Consumer(
            valuation_consumers, "repoint_merged_contact_valuations",
            valuation_consumers.handle_contact_merged_message, _valuation,
        ),
    }


def _a_backend_waits_on_a_lock(engine) -> bool:
    with engine.connect() as conn:
        return bool(conn.execute(text(
            "SELECT count(*) FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid "
            "WHERE NOT l.granted AND a.datname = current_database()"
        )).scalar())


def _run(name: str, errors: list[Exception], target) -> threading.Thread:
    def _body():
        try:
            target()
        except Exception as exc:  # noqa: BLE001 — collected and asserted empty, never swallowed
            errors.append(exc)

    thread = threading.Thread(target=_body, name=name)
    thread.start()
    return thread


@pytest.mark.parametrize("consumer_name", sorted(_consumers()))
def test_a_later_merge_consumed_meanwhile_still_moves_the_record_to_the_end_of_the_chain(
    consumer_name, _postgres, engine, db_session, monkeypatch
):
    consumer = _consumers()[consumer_name]
    tenant_id, group_id = uuid.uuid4(), uuid.uuid4()
    a = _contact(db_session, group_id, tenant_id, "Anna")
    b = _contact(db_session, group_id, tenant_id, "Berta")
    c = _contact(db_session, group_id, tenant_id, "Carla")
    contact_of_record = consumer.record_on(db_session, tenant_id, group_id, a.id)
    db_session.commit()
    first_fact = _merge(db_session, duplicate_id=a.id, survivor_id=b.id, group_id=group_id)
    db_session.commit()

    reached, release = threading.Event(), threading.Event()
    real_move = getattr(consumer.module, consumer.move)

    def _pause_first(db, **kwargs):
        if threading.current_thread().name == "first" and not reached.is_set():
            reached.set()
            hold_until_released(release)
        return real_move(db, **kwargs)

    monkeypatch.setattr(consumer.module, consumer.move, _pause_first)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    errors: list[Exception] = []

    def _consume(message_id: uuid.UUID) -> Callable[[], None]:
        def _body():
            with factory() as session:
                consumer.handler(session, session.get(OutboxMessage, message_id))
                session.commit()

        return _body

    first = _run("first", errors, _consume(first_fact.id))
    second = None
    try:
        assert reached.wait(timeout=LOCK_WAIT_SECONDS), "consumer 1 never reached its move"
        with factory() as merging:
            second_fact = _merge(merging, duplicate_id=b.id, survivor_id=c.id, group_id=group_id)
            merging.commit()
            second_fact_id = second_fact.id
        second = _run("second", errors, _consume(second_fact_id))
        deadline = time.monotonic() + LOCK_WAIT_SECONDS
        while second.is_alive() and not _a_backend_waits_on_a_lock(engine):
            assert time.monotonic() < deadline, "consumer 2 neither finished nor waited on a lock"
            time.sleep(0.02)
        release.set()
        first.join(timeout=LOCK_WAIT_SECONDS)
        second.join(timeout=LOCK_WAIT_SECONDS)
    finally:
        release.set()

    assert not first.is_alive() and second is not None and not second.is_alive()
    assert errors == []
    db_session.expire_all()
    assert contact_of_record(db_session) == c.id, "the record stayed on a merged contact"


def test_the_walk_follows_a_chain_that_moves_while_it_locks():
    """The helper itself: an end that moves between the read and the lock is
    read again, and every lock is taken down the chain, never back up."""

    a, b, c, d = (uuid.uuid4() for _ in range(4))
    ends = iter([b, c, d, d])  # B read first; under B's lock C; under C's lock D; under D's lock D
    locked: list[uuid.UUID] = []

    end = locked_end_of_chain(a, resolve_end=lambda _start: next(ends), lock=locked.append)

    assert end == d
    assert locked == [b, c, d]


def test_a_chain_that_does_not_move_is_locked_once():
    a, b = uuid.uuid4(), uuid.uuid4()
    locked: list[uuid.UUID] = []

    assert locked_end_of_chain(a, resolve_end=lambda _start: b, lock=locked.append) == b
    assert locked == [b]


def test_merges_that_share_a_chain_take_its_locks_in_one_order(_postgres, engine, db_session):
    """No consumer waits on another for good: A→B and B→C consumed at once
    each take their locks down the chain (A, B, C / B, C), so both finish."""

    from app.sales.consumers import handle_contact_merged_message
    from tests.sales.test_sales_contact_merged_consumer import _offer

    tenant_id, group_id = uuid.uuid4(), uuid.uuid4()
    a = _contact(db_session, group_id, tenant_id, "Anna")
    b = _contact(db_session, group_id, tenant_id, "Berta")
    c = _contact(db_session, group_id, tenant_id, "Carla")
    offers = [_offer(db_session, tenant_id, group_id, contact.id).id for contact in (a, b)]
    db_session.commit()
    first_fact = _merge(db_session, duplicate_id=a.id, survivor_id=b.id, group_id=group_id)
    db_session.commit()
    second_fact = _merge(db_session, duplicate_id=b.id, survivor_id=c.id, group_id=group_id)
    db_session.commit()

    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    errors: list[Exception] = []

    def _consume(message_id):
        def _body():
            with factory() as session:
                handle_contact_merged_message(session, session.get(OutboxMessage, message_id))
                session.commit()

        return _body

    threads = [_run(f"c{i}", errors, _consume(m.id)) for i, m in enumerate((first_fact, second_fact))]
    for thread in threads:
        thread.join(timeout=LOCK_WAIT_SECONDS)

    assert all(not t.is_alive() for t in threads) and errors == []
    from app.sales.models.offer import SalesOffer

    db_session.expire_all()
    assert [db_session.get(SalesOffer, offer_id).contact_id for offer_id in offers] == [c.id, c.id]
    assert db_session.scalars(select(SalesOffer.contact_id).where(SalesOffer.contact_id == b.id)).all() == []
