"""KAN-1006 PR-2 (check 131; the review of 2026-12-13): two ways off the list «Teile ohne Auftrag»
at once — a write-off and «Für anderen Auftrag», or two calls for two orders — cannot take the
same pieces. The second waits on the purchase line's lock, reads the row again under it, and is
refused; no piece is created."""

import threading
import uuid
from decimal import Decimal

import pytest
from sqlalchemy.orm import sessionmaker

from app.core.errors import ConflictError
from app.parts import public as parts
from app.parts.services import without_order as without_order_service
from tests.contact.test_contact_vehicle_party_close_rule import _run
from tests.parts import purchase_support as b
from tests.postgres_only import ROW_LOCKS
from tests.race_support import (
    LOCK_WAIT_SECONDS,
    hold_until_released,
    wait_until_a_backend_waits_on_a_lock,
    wait_until_paused,
)

pytestmark = ROW_LOCKS


@pytest.fixture()
def g(client, db_session) -> b.Garage:
    return b.garage(client, db_session)


def _pause_after_the_quantity_check(monkeypatch, thread: str):
    """The call named `thread` stops once it has judged the quantity, holding the line's and the
    row's locks."""

    reached, release = threading.Event(), threading.Event()
    real = without_order_service._check_quantity

    def paused(*args, **kwargs):
        result = real(*args, **kwargs)
        if threading.current_thread().name == thread and not reached.is_set():
            reached.set()
            hold_until_released(release)
        return result

    monkeypatch.setattr(without_order_service, "_check_quantity", paused)
    return reached, release


def _two_on_the_list(db_session, g: b.Garage) -> uuid.UUID:
    reference = uuid.uuid4()
    placed = b.order(db_session, g, b.line(g.pads, "10", b.share(g.purpose(reference), "8")))
    b.arrive(db_session, g, reference, placed.shares[0].purchase_order_line_id, "10")
    [row] = parts.parts_without_order(db_session, dealership_id=g.dealership_id)
    return row.part_without_order_id


def _write_off(session, g: b.Garage, row_id: uuid.UUID):
    done = parts.write_off(
        session, dealership_id=g.dealership_id, actor_id=None, part_without_order_id=row_id,
        quantity=Decimal(2), reason_text="Beschädigt",
    )
    session.commit()
    return done


def _take(session, g: b.Garage, row_id: uuid.UUID):
    reference = uuid.uuid4()
    return parts.assign_to_purpose(
        session, dealership_id=g.dealership_id, actor_id=None, part_without_order_id=row_id,
        purpose=parts.Purpose(reference=reference, sequence=1, order_number="SA-2026-00077"),
        article_id=g.pads, location_id=g.location_id, quantity=Decimal(2), idempotency_key=b.key("from_list"),
    )


@pytest.mark.parametrize(
    ("first", "second"),
    [(_write_off, _take), (_take, _take), (_take, _write_off)],
    ids=["write-off then take", "two takes for two orders", "take then write-off"],
)
def test_check_131_two_ways_off_the_list_at_once_never_take_the_same_pieces(
    engine, db_session, g, monkeypatch, first, second
):
    row_id = _two_on_the_list(db_session, g)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    errors: list[Exception] = []
    seen_before: dict[str, Decimal] = {}

    def call(name: str, action):
        def body():
            with factory() as session:
                # The second call's session has read the row before it waits: a stale figure
                # must not decide (the review's reproduction).
                seen_before[name] = parts.parts_without_order(session, dealership_id=g.dealership_id)[0].quantity
                action(session, g, row_id)

        return body

    reached, release = _pause_after_the_quantity_check(monkeypatch, "first")
    one = _run("first", errors, call("first", first))
    try:
        wait_until_paused(reached, one, errors, "the first call never judged its quantity")
        two = _run("second", errors, call("second", second))
        wait_until_a_backend_waits_on_a_lock(engine)  # the second waits on the line's lock
        release.set()
        one.join(timeout=LOCK_WAIT_SECONDS)
        two.join(timeout=LOCK_WAIT_SECONDS)
    finally:
        release.set()

    assert seen_before == {"first": Decimal(2), "second": Decimal(2)}
    [refused] = errors
    assert isinstance(refused, ConflictError)
    assert refused.details["reason"] == "parts_without_order_quantity_above_list"
    db_session.expire_all()
    assert parts.parts_without_order(db_session, dealership_id=g.dealership_id) == []
    left = sum(
        (placed.quantity for placed in parts.purchase_places(db_session, dealership_id=g.dealership_id)
         if placed.place in ("without_order", "written_off") or placed.place == "order_shelf"),
        Decimal(0),
    )
    # 8 for the order's line, 2 off the list by one way only: 10, never 12.
    assert left == Decimal(10)
