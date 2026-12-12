"""KAN-1006 PR-1 (check 220; ADR-273 (3)): the order's call sent twice at once — the same key and
sequence, the second while the first holds the line's purpose lock — acts once; two first calls
for one new line cannot both create its purpose."""

import threading
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.parts import public as parts
from app.parts.models.purchase import PartsPurpose
from app.parts.services import purchases as purchases_service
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


def _pause_after_the_journal(monkeypatch, thread: str):
    """The call named `thread` stops once it has read its line and share, holding the purpose's lock."""

    reached, release = threading.Event(), threading.Event()
    real = purchases_service._share_of

    def paused(*args, **kwargs):
        result = real(*args, **kwargs)
        if threading.current_thread().name == thread and not reached.is_set():
            reached.set()
            hold_until_released(release)
        return result

    monkeypatch.setattr(purchases_service, "_share_of", paused)
    return reached, release


@pytest.fixture()
def g(client, db_session) -> b.Garage:
    return b.garage(client, db_session)


def test_check_220_the_same_arrival_sent_twice_at_once_acts_once(engine, db_session, g, monkeypatch):
    brakes = uuid.uuid4()
    ordered = b.order(db_session, g, b.line(g.pads, 4, b.share(g.purpose(brakes), 4)))
    line_id = ordered.shares[0].purchase_order_line_id
    sequence, key = g.next_sequence(brakes), b.key("arrived")
    reached, release = _pause_after_the_journal(monkeypatch, "first")
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    errors: list[Exception] = []
    answers: dict[str, parts.Arrived] = {}

    def call(name: str):
        def body():
            with factory() as session:
                answers[name] = b.arrive(session, g, brakes, line_id, 3, sequence=sequence, idempotency_key=key)

        return body

    one = _run("first", errors, call("first"))
    try:
        wait_until_paused(reached, one, errors, "the first call never read its share")
        two = _run("second", errors, call("second"))
        wait_until_a_backend_waits_on_a_lock(engine)  # the second waits on the purpose's lock
        release.set()
        one.join(timeout=LOCK_WAIT_SECONDS)
        two.join(timeout=LOCK_WAIT_SECONDS)
    finally:
        release.set()

    assert errors == []
    assert answers["first"].arrival_id == answers["second"].arrival_id
    (share,) = parts.shares_of(db_session, dealership_id=g.dealership_id, references=[brakes])[brakes]
    assert share.quantity_arrived == Decimal(3)
    assert len(share.arrivals) == 1


def test_two_first_orders_for_one_new_line_keep_one_purpose_and_the_late_one_does_nothing(
    engine, db_session, g, monkeypatch
):
    brakes = uuid.uuid4()
    reached, release = threading.Event(), threading.Event()
    real = purchases_service.allocate_number

    def paused(*args, **kwargs):
        result = real(*args, **kwargs)
        if threading.current_thread().name == "first" and not reached.is_set():
            reached.set()
            hold_until_released(release)
        return result

    monkeypatch.setattr(purchases_service, "allocate_number", paused)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    errors: list[Exception] = []
    answers: dict[str, object] = {}
    later = g.purpose(brakes)
    earlier = parts.Purpose(reference=brakes, sequence=later.sequence, order_number=later.order_number)

    def call(name: str, purpose: parts.Purpose):
        def body():
            with factory() as session:
                answers[name] = b.order(session, g, b.line(g.pads, 2, b.share(purpose, 2)))

        return body

    one = _run("first", errors, call("first", later))
    try:
        wait_until_paused(reached, one, errors, "the first order never took its number")
        two = _run("second", errors, call("second", earlier))
        wait_until_a_backend_waits_on_a_lock(engine)
        release.set()
        one.join(timeout=LOCK_WAIT_SECONDS)
        two.join(timeout=LOCK_WAIT_SECONDS)
    finally:
        release.set()

    assert errors == []
    assert isinstance(answers["first"], parts.Ordered)
    assert answers["second"] == parts.Superseded(purpose_reference=brakes, last_sequence=later.sequence)
    db_session.expire_all()
    assert db_session.scalar(select(func.count()).select_from(PartsPurpose)) == 1


def test_a_late_order_call_racing_an_arrival_on_the_same_line_waits_and_does_nothing(
    engine, db_session, g, monkeypatch
):
    """ADR-273 (3): the purpose's lock orders a «Bestellt» and an «arrived» on one line. The arrival
    with the higher sequence holds the lock; the order call carrying the lower one waits on it,
    then reads the arrival's sequence and does nothing."""

    brakes = uuid.uuid4()
    ordered = b.order(db_session, g, b.line(g.pads, 4, b.share(g.purpose(brakes), 4)))
    line_id = ordered.shares[0].purchase_order_line_id
    late = g.next_sequence(brakes)
    newer = g.next_sequence(brakes)
    reached, release = _pause_after_the_journal(monkeypatch, "arrival")
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    errors: list[Exception] = []
    answers: dict[str, object] = {}

    def arrival():
        with factory() as session:
            answers["arrival"] = b.arrive(session, g, brakes, line_id, 2, sequence=newer)

    def late_order():
        with factory() as session:
            purpose = parts.Purpose(reference=brakes, sequence=late, order_number="SA-2026-00042")
            answers["order"] = b.order(session, g, b.line(g.oil, 1, b.share(purpose, 1)))

    one = _run("arrival", errors, arrival)
    try:
        wait_until_paused(reached, one, errors, "the arrival never read its share")
        two = _run("order", errors, late_order)
        wait_until_a_backend_waits_on_a_lock(engine)  # the order waits on the purpose's lock
        release.set()
        one.join(timeout=LOCK_WAIT_SECONDS)
        two.join(timeout=LOCK_WAIT_SECONDS)
    finally:
        release.set()

    assert errors == []
    assert isinstance(answers["arrival"], parts.Arrived)
    assert answers["order"] == parts.Superseded(purpose_reference=brakes, last_sequence=newer)
    (share,) = parts.shares_of(db_session, dealership_id=g.dealership_id, references=[brakes])[brakes]
    assert share.quantity_arrived == Decimal(2)
