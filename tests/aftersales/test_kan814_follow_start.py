"""KAN-814 part 2c: the planner follows a technician's start (decision 43; Anto's
answers of 2026-11-28 and 2026-11-29) — end to end through the clock's route:
the person's first clock of the job that day has `planning.public.follow_work_start`
move his booking or put him into the plan, after the answer, on a session of its
own; a later start that day changes nothing; a failure leaves the clock running
and is repaired by `aftersales.work_follows`.

The start is pinned at 08:07 Swiss time today (the clock's `utcnow`), the
planner's grid is 15 minutes (`planner_support`)."""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import sessionmaker

from app.aftersales.models.order_planning import ServiceOrderBooking, ServiceOrderWorkFollow, WorkFollowResult
from app.aftersales.models.service_clock import ServiceOrderClock
from app.aftersales.models.service_order import ServiceOrder, ServiceOrderJob
from app.aftersales.services import clocks, work_follows
from app.core.auth import AccessRole
from app.core.relative_dates import session_zone
from app.planning import public as planning
from app.planning.models.resource import Resource
from tests.aftersales.planner_support import Planner, make_planner
from tests.aftersales.service_order_support import (
    Betrieb,
    add_job,
    add_position,
    headers,
    labour_by_time,
    make_betrieb,
    new_order,
)


@pytest.fixture()
def betrieb(client, db_session) -> Betrieb:
    return make_betrieb(client, db_session)


@pytest.fixture()
def planner(client, db_session, betrieb) -> Planner:
    return make_planner(client, db_session, betrieb)


@pytest.fixture()
def session_factory(engine):
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def at(hour: int, minute: int = 0) -> dt.datetime:
    day = dt.datetime.now(session_zone()).date()
    return dt.datetime.combine(day, dt.time(hour, minute), tzinfo=session_zone()).astimezone(dt.UTC)


@pytest.fixture()
def clock_at(monkeypatch):
    """Pins the clock's «now»: the start happens at the instant set."""

    def pin(instant: dt.datetime) -> None:
        monkeypatch.setattr(clocks, "utcnow", lambda: instant)

    pin(at(8, 7))
    return pin


def _ok(response, status: int = 200) -> dict:
    assert response.status_code == status, response.text
    return response.json()


def _user(db, resource_id: uuid.UUID) -> uuid.UUID:
    user_id = db.get(Resource, resource_id).user_id
    assert user_id is not None
    return user_id


def _order(client, db_session, betrieb, *, positions: int = 1) -> dict:
    """An accepted order whose car is here: one job of `positions` labour positions of 1.5 h each."""

    order = new_order(client, db_session, betrieb)
    order = add_job(client, betrieb, order, "Service")
    job_id = order["jobs"][0]["id"]
    for index in range(positions):
        order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "1.5", text=f"Arbeit {index}")),
                    201)
    order = _ok(client.post(f"/v1/service-orders/{order['id']}/answers",
                            json={"channel": "desk", "jobs": [{"jobId": job_id, "result": "accepted"}]},
                            headers=headers(betrieb, if_match=order["version"])), 201)
    return _ok(client.post(f"/v1/service-orders/{order['id']}/arrival", json={"mileage": 42_000},
                           headers=headers(betrieb, if_match=order["version"])), 201)


def _labour(order: dict) -> list[dict]:
    return [p for p in order["jobs"][0]["positions"] if p["kind"] == "labour_time"]


def _book(client, betrieb, order: dict, workplace, people, starts: dt.datetime, ends: dt.datetime) -> dict:
    return _ok(client.post(
        f"/v1/service-orders/{order['id']}/jobs/{order['jobs'][0]['id']}/bookings",
        json={"workplaceId": str(workplace), "personIds": [str(p) for p in people],
              "startsAt": starts.isoformat(), "endsAt": ends.isoformat(), "confirmedWarnings": []},
        headers=headers(betrieb, if_match=order["version"]),
    ), 201)


def _start(client, betrieb, user_id: uuid.UUID, position_id: str):
    return client.post(f"/v1/technician/positions/{position_id}/clock", json={},
                       headers=headers(betrieb, AccessRole.TECHNICIAN, user_id=user_id))


def _work(db, order: dict) -> list[planning.BookingRecord]:
    db.expire_all()
    tenant = db.scalar(select(ServiceOrderJob.tenant_id).where(ServiceOrderJob.service_order_id == uuid.UUID(order["id"])))
    return [
        record for record in planning.bookings_of_reference(db, dealership_id=tenant, reference_id=uuid.UUID(order["id"]))
        if record.kind is planning.BookingKind.WORK
    ]


def _follows(db) -> list[ServiceOrderWorkFollow]:
    db.expire_all()
    return list(db.scalars(select(ServiceOrderWorkFollow).order_by(ServiceOrderWorkFollow.requested_at)))


# --- his booking of today moves to the real start ------------------------------------------------


def test_his_first_start_moves_his_booking_of_today_to_the_start(client, db_session, betrieb, planner, clock_at):
    lea = _user(db_session, planner.lea)
    order = _order(client, db_session, betrieb)
    booked = _book(client, betrieb, order, planner.lift_1, [planner.lea], at(9), at(10))

    _ok(_start(client, betrieb, lea, _labour(booked)[0]["id"]), 201)

    (work,) = _work(db_session, order)
    assert (work.starts_at, work.ends_at) == (at(8), at(9))  # rounded down to the grid, its length kept
    (follow,) = _follows(db_session)
    assert follow.result is WorkFollowResult.MOVED and follow.booking_id == work.id
    assert follow.started_at == at(8, 7) and follow.attempts == 1 and follow.last_error is None
    # The order's projection took the move.
    projected = db_session.scalar(select(ServiceOrderBooking).where(ServiceOrderBooking.booking_id == work.id))
    assert projected.starts_at == at(8) and projected.booking_version == work.version


def test_a_later_start_of_the_same_job_that_day_changes_nothing_in_the_planner(
    client, db_session, betrieb, planner, clock_at
):
    """Anto, 2026-11-29: only the first start of a job that day moves the booking — another
    position of the job, or the same one after a stop."""

    lea = _user(db_session, planner.lea)
    order = _order(client, db_session, betrieb, positions=2)
    booked = _book(client, betrieb, order, planner.lift_1, [planner.lea], at(9), at(10))
    first, second = _labour(booked)
    _ok(_start(client, betrieb, lea, first["id"]), 201)
    (moved,) = _work(db_session, order)

    clock_at(at(11, 40))
    _ok(_start(client, betrieb, lea, second["id"]), 201)  # stops the first (ruling 28)
    clock_at(at(13, 5))
    _ok(_start(client, betrieb, lea, first["id"]), 201)

    assert len(_follows(db_session)) == 1
    (still,) = _work(db_session, order)
    assert (still.starts_at, still.ends_at, still.version) == (moved.starts_at, moved.ends_at, moved.version)


def test_a_colleagues_first_start_of_the_job_is_followed_on_its_own(client, db_session, betrieb, planner, clock_at):
    lea, max_ = _user(db_session, planner.lea), _user(db_session, planner.max)
    order = _order(client, db_session, betrieb)
    booked = _book(client, betrieb, order, planner.lift_1, [planner.lea, planner.max], at(9), at(10))
    position = _labour(booked)[0]["id"]

    _ok(_start(client, betrieb, lea, position), 201)
    clock_at(at(8, 20))
    _ok(_start(client, betrieb, max_, position), 201)

    follows = _follows(db_session)
    assert [f.user_id for f in follows] == [lea, max_]
    assert [f.result for f in follows] == [WorkFollowResult.SPLIT_OUT, WorkFollowResult.MOVED]


# --- put into the plan, or not -------------------------------------------------------------------


def test_without_his_booking_he_is_entered_at_the_cars_workplace_for_the_offered_time_left(
    client, db_session, betrieb, planner, clock_at
):
    lea = _user(db_session, planner.lea)
    order = _order(client, db_session, betrieb)
    # The car's work that day is on lift 2, with Max.
    booked = _book(client, betrieb, order, planner.lift_2, [planner.max], at(10), at(11))

    _ok(_start(client, betrieb, lea, _labour(booked)[0]["id"]), 201)

    (follow,) = _follows(db_session)
    assert follow.result is WorkFollowResult.ENTERED and follow.offered_minutes_left == 90
    entered = next(record for record in _work(db_session, order) if record.id == follow.booking_id)
    assert (entered.starts_at, entered.ends_at) == (at(8), at(9, 30))
    assert {r.resource_id for r in entered.resources} == {planner.lift_2, planner.lea}


def test_a_car_without_a_workplace_that_day_puts_nobody_into_the_plan(client, db_session, betrieb, planner, clock_at):
    lea = _user(db_session, planner.lea)
    order = _order(client, db_session, betrieb)

    _ok(_start(client, betrieb, lea, _labour(order)[0]["id"]), 201)

    (follow,) = _follows(db_session)
    assert follow.result is WorkFollowResult.NOT_PLANNED and follow.not_planned_because == "no_workplace_today"
    assert follow.followed_at is not None and follow.booking_id is None
    assert _work(db_session, order) == []


def test_the_offered_time_left_is_the_jobs_labour_less_what_was_clocked_on_it(client, db_session, betrieb, planner):
    order = _order(client, db_session, betrieb, positions=2)  # 2 × 1.5 h offered
    job = db_session.get(ServiceOrderJob, uuid.UUID(order["jobs"][0]["id"]))
    first = uuid.UUID(_labour(order)[0]["id"])
    for started, stopped in ((at(7), at(7, 40)), (at(7, 50), None)):
        db_session.add(ServiceOrderClock(
            tenant_id=job.tenant_id, service_order_id=job.service_order_id, job_id=job.id, position_id=first,
            user_id=betrieb.user_id, user_label="Demo", user_label_refreshed_at=started, started_at=started,
            stopped_at=stopped, stop_cause=clocks.ClockStopCause.BY_PERSON if stopped else None,
        ))
    db_session.commit()

    # 180 min offered; 40 min clocked and 17 min running at 08:07.
    assert work_follows.offered_minutes_left(db_session, job=job, at=at(8, 7)) == 123
    assert work_follows.offered_minutes_left(db_session, job=job, at=at(12)) == 0


# --- the phone never waits; the repair -----------------------------------------------------------


def test_a_failing_planner_leaves_the_clock_running_and_the_daily_repair_follows_it(
    client, db_session, betrieb, planner, clock_at, monkeypatch, session_factory
):
    lea = _user(db_session, planner.lea)
    order = _order(client, db_session, betrieb)
    booked = _book(client, betrieb, order, planner.lift_1, [planner.lea], at(9), at(10))
    real = work_follows.follow_work_start

    def broken(*args, **kwargs):
        raise RuntimeError("planner down")

    monkeypatch.setattr(work_follows, "follow_work_start", broken)
    started = _ok(_start(client, betrieb, lea, _labour(booked)[0]["id"]), 201)
    assert started["clock"]["stoppedAt"] is None

    (follow,) = _follows(db_session)
    assert follow.followed_at is None and follow.attempts == 1 and "planner down" in follow.last_error
    (work,) = _work(db_session, order)
    assert work.starts_at == at(9)

    monkeypatch.setattr(work_follows, "follow_work_start", real)
    monkeypatch.setattr(work_follows, "REPAIR_AFTER", dt.timedelta(0))
    assert work_follows.repair_pending(session_factory) == (1, 1)

    (follow,) = _follows(db_session)
    assert follow.result is WorkFollowResult.MOVED and follow.attempts == 2 and follow.last_error is None
    (work,) = _work(db_session, order)
    assert work.starts_at == at(8)
    # Done is done: carrying it out again calls nobody and changes nothing.
    monkeypatch.setattr(work_follows, "follow_work_start", broken)
    assert work_follows.carry_out(session_factory, [follow.id]) == 1
    assert _follows(db_session)[0].attempts == 2


def test_fixed_price_labour_without_a_time_offers_nothing(client, db_session, betrieb, planner):
    """Fixed-price labour may be typed with a price only (KAN-810): it offers no time, so a job of
    nothing else is offered nought and the planner's one-step minimum applies."""

    order = new_order(client, db_session, betrieb)
    order = add_job(client, betrieb, order, "Pauschale")
    job_id = order["jobs"][0]["id"]
    _ok(add_position(client, betrieb, order, job_id, kind="labour_fixed", text="Pauschale",
                     labourCategoryId=str(betrieb.category_id), unitPrice="100.00", priceEntered="net"), 201)
    job = db_session.get(ServiceOrderJob, uuid.UUID(job_id))

    assert work_follows.offered_minutes_left(db_session, job=job, at=at(8, 7)) == 0


def test_a_replayed_start_with_its_idempotency_key_decides_and_follows_nothing_again(
    client, db_session, betrieb, planner, clock_at
):
    lea = _user(db_session, planner.lea)
    order = _order(client, db_session, betrieb)
    booked = _book(client, betrieb, order, planner.lift_1, [planner.lea], at(9), at(10))
    request = {**headers(betrieb, AccessRole.TECHNICIAN, user_id=lea), "Idempotency-Key": uuid.uuid4().hex}
    path = f"/v1/technician/positions/{_labour(booked)[0]['id']}/clock"

    first = _ok(client.post(path, json={}, headers=request), 201)
    (moved,) = _work(db_session, order)
    replay = _ok(client.post(path, json={}, headers=request), 201)

    assert replay["clock"]["id"] == first["clock"]["id"]
    (follow,) = _follows(db_session)
    assert follow.attempts == 1
    (still,) = _work(db_session, order)
    assert still.version == moved.version


def test_a_retry_sends_the_car_it_decided_even_after_the_order_moved_to_another(
    client, db_session, betrieb, planner, clock_at, monkeypatch, session_factory
):
    """The planner's key body is frozen on the row: a vehicle merge (KAN-837) that moves the
    order to another record between the start and the repair changes nothing the retry sends."""

    lea = _user(db_session, planner.lea)
    order = _order(client, db_session, betrieb)
    booked = _book(client, betrieb, order, planner.lift_1, [planner.lea], at(9), at(10))
    decided_car = db_session.scalar(select(ServiceOrder.vehicle_id).where(ServiceOrder.id == uuid.UUID(order["id"])))
    real = work_follows.follow_work_start
    sent: list[uuid.UUID] = []

    def broken(*args, **kwargs):
        raise RuntimeError("planner down")

    monkeypatch.setattr(work_follows, "follow_work_start", broken)
    _ok(_start(client, betrieb, lea, _labour(booked)[0]["id"]), 201)
    db_session.execute(
        update(ServiceOrder).where(ServiceOrder.id == uuid.UUID(order["id"])).values(vehicle_id=uuid.uuid4())
    )
    db_session.commit()

    def spy(*args, **kwargs):
        sent.append(kwargs["vehicle"].id)
        return real(*args, **kwargs)

    monkeypatch.setattr(work_follows, "follow_work_start", spy)
    monkeypatch.setattr(work_follows, "REPAIR_AFTER", dt.timedelta(0))
    assert work_follows.repair_pending(session_factory) == (1, 1)

    assert sent == [decided_car]
    (follow,) = _follows(db_session)
    assert follow.vehicle_id == decided_car and follow.result is WorkFollowResult.MOVED

