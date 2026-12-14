"""KAN-965 PR-1 (check 202, the receipts' half; ADR-274 (1), ADR-363 (4)): two receipts for the
same article at the same moment both count — the second waits on the stock row the first holds —
and two first receipts cannot both create the row. Two real connections each. The holds' half of
check 202 («of two holds on the last piece one gets it») comes with the holds (KAN-965 PR-3)."""

import threading
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.parts.models.article import Article
from app.parts.models.stock import Stock, StockMovement
from app.parts.services import stock as shelf
from tests.contact.test_contact_vehicle_party_close_rule import _run
from tests.parts import article_support as a
from tests.parts import stock_support as k
from tests.postgres_only import ROW_LOCKS
from tests.race_support import (
    LOCK_WAIT_SECONDS,
    hold_until_released,
    wait_until_a_backend_waits_on_a_lock,
    wait_until_paused,
)

pytestmark = ROW_LOCKS


@pytest.fixture()
def s(client, db_session) -> k.Shelf:
    return k.make_shelf(client, db_session)


def _pause_after_the_lock(monkeypatch, thread: str):
    """The call made in the thread `thread` stops once it holds its stock row."""

    reached, release = threading.Event(), threading.Event()
    real = shelf.lock_stock

    def paused(*args, **kwargs):
        rows = real(*args, **kwargs)
        if threading.current_thread().name == thread and not reached.is_set():
            reached.set()
            hold_until_released(release)
        return rows

    monkeypatch.setattr(shelf, "lock_stock", paused)
    return reached, release


def _two_receipts_at_once(engine, db_session, s, monkeypatch, receipts: dict[str, tuple[str, str]]):
    lines = {name: k.stock_line(db_session, s, quantity, price) for name, (quantity, price) in receipts.items()}
    db_session.commit()
    reached, release = _pause_after_the_lock(monkeypatch, "first")
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    errors: list[Exception] = []

    def call(name: str):
        quantity, price = receipts[name]

        def body():
            with factory() as session:
                row = shelf.lock_stock(session, dealership_id=s.dealership_id, keys=[s.key])[s.key]
                shelf.receive(
                    session,
                    row,
                    quantity=Decimal(quantity),
                    unit_price=Decimal(price),
                    purchase_order_line_id=lines[name],
                    actor_id=None,
                )
                session.commit()

        return body

    one = _run("first", errors, call("first"))
    try:
        wait_until_paused(reached, one, errors, "the first receipt never took its stock row")
        two = _run("second", errors, call("second"))
        wait_until_a_backend_waits_on_a_lock(engine)  # the second waits on the row the first holds
        release.set()
        one.join(timeout=LOCK_WAIT_SECONDS)
        two.join(timeout=LOCK_WAIT_SECONDS)
    finally:
        release.set()
    assert errors == []


def test_check_202_two_receipts_at_the_same_moment_both_count(engine, db_session, s, monkeypatch):
    k.receive(db_session, s, 2, "5.00")  # the row exists: both wait on the same row lock

    _two_receipts_at_once(engine, db_session, s, monkeypatch, {"first": ("3", "6.00"), "second": ("5", "8.00")})

    stock = k.row(db_session, s)
    assert (stock.on_hand, stock.value, stock.last_sequence) == (Decimal(10), Decimal(68), 3)
    assert stock.average == Decimal("6.8")
    movements = db_session.scalars(select(StockMovement).order_by(StockMovement.sequence)).all()
    assert [m.sequence for m in movements] == [1, 2, 3]
    # The second blended on what the first left: its level after is the whole shelf.
    assert [m.on_hand_after for m in movements] == [Decimal(2), Decimal(5), Decimal(10)]


def test_two_first_receipts_at_the_same_moment_make_one_stock_row(engine, db_session, s, monkeypatch):
    _two_receipts_at_once(engine, db_session, s, monkeypatch, {"first": ("3", "6.00"), "second": ("1", "2.00")})

    (stock,) = db_session.scalars(select(Stock)).all()
    db_session.refresh(stock)
    assert (stock.on_hand, stock.value, stock.average, stock.last_sequence) == (
        Decimal(4),
        Decimal(20),
        Decimal(5),
        2,
    )


def test_two_shelves_are_locked_in_one_order_whoever_names_them_first(engine, db_session, client, monkeypatch):
    """Two changes naming the same two stock rows in opposite orders take them in one order,
    sorted by (article, location): the second waits behind the first and sees the same order."""

    s = k.make_shelf(client, db_session)
    # A second article of the same Betrieb, kept at the same location.
    second = a.create_stock(
        client,
        s.shop,
        "BB-V-1182",
        "Bremsbeläge",
        locations=[{"locationId": a.seat(db_session, s.shop), "storagePlace": "R1"}],
    )
    keys = [s.key, (uuid.UUID(second["id"]), s.parts_location_id)]
    order: list[tuple[str, list[uuid.UUID]]] = []
    reached, release = _pause_after_the_lock(monkeypatch, "first")
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    errors: list[Exception] = []

    def call(name: str, named):
        def body():
            with factory() as session:
                rows = shelf.lock_stock(session, dealership_id=s.dealership_id, keys=named)
                order.append((name, [row.article_id for row in rows.values()]))
                session.commit()

        return body

    one = _run("first", errors, call("first", keys))
    try:
        wait_until_paused(reached, one, errors, "the first change never took its stock rows")
        two = _run("second", errors, call("second", list(reversed(keys))))
        wait_until_a_backend_waits_on_a_lock(engine)
        release.set()
        one.join(timeout=LOCK_WAIT_SECONDS)
        two.join(timeout=LOCK_WAIT_SECONDS)
    finally:
        release.set()
    assert errors == []
    expected = sorted(article for article, _location in keys)
    assert order == [("first", expected), ("second", expected)]


def test_a_writer_holding_the_article_never_waits_on_a_change_of_its_shelf(engine, db_session, s, monkeypatch):
    """ADR-363 (4): `lock_stock` takes the article's row (shared) before any stock row. A writer
    that holds the article `FOR UPDATE` (a merge, which then moves the article's shelf) makes a
    change of that shelf wait **before** it holds a stock row — so the writer can still take the
    stock row at once, and the two cannot deadlock."""

    k.receive(db_session, s, 2, "5.00")
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    errors: list[Exception] = []
    with factory() as writer:
        writer.execute(select(Article.id).where(Article.id == s.article_id).with_for_update())

        def change():
            with factory() as session:
                shelf.lock_stock(session, dealership_id=s.dealership_id, keys=[s.key])
                session.commit()

        thread = _run("change", errors, change)
        try:
            wait_until_a_backend_waits_on_a_lock(engine)  # the change waits on the article
            # The writer takes the stock row without waiting: the change holds none.
            writer.execute(select(Stock.id).where(Stock.article_id == s.article_id).with_for_update(nowait=True)).one()
            writer.commit()
        finally:
            writer.rollback()
        thread.join(timeout=LOCK_WAIT_SECONDS)
    assert errors == []
