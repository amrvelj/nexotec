"""KAN-814 part 2d: «done» on the job's last labour position ends its work in the
planner (decision 85; Anto's answer of 2026-11-29) — end to end through the
«done» route: the job's booking running then ends at that moment (rounded up to
the 15-minute grid), its bookings not started are released, an earlier
position done changes nothing; a failure leaves the «done» standing and is
repaired by `aftersales.work_ends`.

The «done» happens at 10:07 Swiss time today (the clock's `utcnow`)."""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.aftersales.models.order_planning import ServiceOrderBooking, ServiceOrderWorkEnd
from app.aftersales.models.service_order import ServiceOrderJob
from app.aftersales.services import clocks, work_ends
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
    def pin(instant: dt.datetime) -> None:
        monkeypatch.setattr(clocks, "utcnow", lambda: instant)

    pin(at(10, 7))
    return pin


def _ok(response, status: int = 200) -> dict:
    assert response.status_code == status, response.text
    return response.json()


def _user(db, resource_id: uuid.UUID) -> uuid.UUID:
    user_id = db.get(Resource, resource_id).user_id
    assert user_id is not None
    return user_id


def _order(client, db_session, betrieb, *, positions: int = 2) -> dict:
    """An accepted order whose car is here: one job of `positions` labour positions and a text."""

    order = new_order(client, db_session, betrieb)
    order = add_job(client, betrieb, order, "Service")
    job_id = order["jobs"][0]["id"]
    for index in range(positions):
        order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "1.5", text=f"Arbeit {index}")),
                    201)
    order = _ok(add_position(client, betrieb, order, job_id, kind="text", text="Hinweis"), 201)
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


def _version(client, betrieb, order: dict) -> int:
    return _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))["version"]


def _done(client, betrieb, user_id: uuid.UUID, order: dict, position_id: str):
    return client.post(
        f"/v1/technician/positions/{position_id}/done", json={},
        headers=headers(betrieb, AccessRole.TECHNICIAN, user_id=user_id, if_match=_version(client, betrieb, order)),
    )


def _work(db, order: dict, *, released: bool = False) -> list[planning.BookingRecord]:
    db.expire_all()
    tenant = db.scalar(select(ServiceOrderJob.tenant_id).where(ServiceOrderJob.service_order_id == uuid.UUID(order["id"])))
    return sorted(
        (
            record for record in planning.bookings_of_reference(
                db, dealership_id=tenant, reference_id=uuid.UUID(order["id"]), include_released=released
            )
            if record.kind is planning.BookingKind.WORK
        ),
        key=lambda record: record.starts_at,
    )


def _ends(db) -> list[ServiceOrderWorkEnd]:
    db.expire_all()
    return list(db.scalars(select(ServiceOrderWorkEnd).order_by(ServiceOrderWorkEnd.requested_at)))


def _booked(client, db_session, betrieb, planner) -> tuple[dict, uuid.UUID]:
    """Lea's work on the job: one booking running at 10:07 (08:00–12:00), one later (14:00–15:00)."""

    order = _order(client, db_session, betrieb)
    order = _book(client, betrieb, order, planner.lift_1, [planner.lea], at(8), at(12))
    order = _book(client, betrieb, order, planner.lift_1, [planner.lea], at(14), at(15))
    return order, _user(db_session, planner.lea)


def test_the_jobs_last_labour_position_done_ends_its_running_work_and_releases_the_rest(
    client, db_session, betrieb, planner, clock_at
):
    order, lea = _booked(client, db_session, betrieb, planner)
    first, second = _labour(order)

    _ok(_done(client, betrieb, lea, order, first["id"]))
    assert _ends(db_session) == []  # an earlier position done changes nothing in the planner
    assert [(w.starts_at, w.ends_at) for w in _work(db_session, order)] == [(at(8), at(12)), (at(14), at(15))]

    _ok(_done(client, betrieb, lea, order, second["id"]))

    (running,) = _work(db_session, order)
    assert (running.starts_at, running.ends_at) == (at(8), at(10, 15))  # ends then, rounded up to the grid
    later = next(w for w in _work(db_session, order, released=True) if w.starts_at == at(14))
    assert later.status is planning.BookingStatus.RELEASED
    (end,) = _ends(db_session)
    assert end.done_at == at(10, 7) and end.position_id == uuid.UUID(second["id"])
    assert (end.bookings_ended, end.bookings_released, end.attempts, end.last_error) == (1, 1, 1, None)
    # The order's projection took both.
    db_session.expire_all()
    rows = {r.booking_id: r for r in db_session.scalars(select(ServiceOrderBooking))}
    assert rows[running.id].ends_at == at(10, 15)
    assert rows[later.id].status.value == "released"


def test_a_job_with_one_labour_position_ends_on_its_done(client, db_session, betrieb, planner, clock_at):
    order = _order(client, db_session, betrieb, positions=1)
    order = _book(client, betrieb, order, planner.lift_1, [planner.lea], at(8), at(12))
    lea = _user(db_session, planner.lea)

    _ok(_done(client, betrieb, lea, order, _labour(order)[0]["id"]))

    (running,) = _work(db_session, order)
    assert running.ends_at == at(10, 15)


def test_open_again_changes_nothing_and_the_next_last_done_ends_again(client, db_session, betrieb, planner, clock_at):
    order, lea = _booked(client, db_session, betrieb, planner)
    first, second = _labour(order)
    _ok(_done(client, betrieb, lea, order, first["id"]))
    _ok(_done(client, betrieb, lea, order, second["id"]))
    (ended,) = _work(db_session, order)

    _ok(client.post(f"/v1/technician/positions/{second['id']}/reopen", json={},
                    headers=headers(betrieb, AccessRole.TECHNICIAN, user_id=lea,
                                    if_match=_version(client, betrieb, order))))
    assert [(w.id, w.ends_at) for w in _work(db_session, order)] == [(ended.id, ended.ends_at)]

    clock_at(at(11, 2))
    _ok(_done(client, betrieb, lea, order, second["id"]))

    assert len(_ends(db_session)) == 2
    (still,) = _work(db_session, order)
    # The booking ended at 10:15 is over by 11:02: it is left as it is.
    assert (still.id, still.ends_at, still.version) == (ended.id, ended.ends_at, ended.version)


def test_a_failing_planner_leaves_the_done_standing_and_the_daily_repair_ends_the_work(
    client, db_session, betrieb, planner, clock_at, monkeypatch, session_factory
):
    order, lea = _booked(client, db_session, betrieb, planner)
    first, second = _labour(order)
    _ok(_done(client, betrieb, lea, order, first["id"]))
    real = work_ends.end_work_of_job

    def broken(*args, **kwargs):
        raise RuntimeError("planner down")

    monkeypatch.setattr(work_ends, "end_work_of_job", broken)
    done = _ok(_done(client, betrieb, lea, order, second["id"]))
    assert all(p["state"] == "done" for p in done["job"]["positions"] if p["kind"] == "labour_time")

    (end,) = _ends(db_session)
    assert end.ended_at is None and end.attempts == 1 and "planner down" in end.last_error
    assert [(w.starts_at, w.ends_at) for w in _work(db_session, order)] == [(at(8), at(12)), (at(14), at(15))]

    monkeypatch.setattr(work_ends, "end_work_of_job", real)
    monkeypatch.setattr(work_ends, "REPAIR_AFTER", dt.timedelta(0))
    assert work_ends.repair_pending(session_factory) == (1, 1)

    (end,) = _ends(db_session)
    assert (end.bookings_ended, end.bookings_released, end.attempts) == (1, 1, 2)
    (running,) = _work(db_session, order)
    assert running.ends_at == at(10, 15)  # the frozen done time, not the repair's
    monkeypatch.setattr(work_ends, "end_work_of_job", broken)
    assert work_ends.carry_out(session_factory, [end.id]) == 1
    assert _ends(db_session)[0].attempts == 2


def test_a_job_without_planner_work_records_an_end_of_nothing(client, db_session, betrieb, planner, clock_at):
    order = _order(client, db_session, betrieb, positions=1)

    _ok(_done(client, betrieb, _user(db_session, planner.lea), order, _labour(order)[0]["id"]))

    (end,) = _ends(db_session)
    assert (end.bookings_ended, end.bookings_released) == (0, 0) and end.ended_at is not None


def test_a_last_position_opened_again_may_still_be_deleted_and_its_end_stays(
    client, db_session, betrieb, planner, clock_at
):
    """The end keeps no foreign key to the position: deleting a position opened again (no time
    clocked) works as before part 2d, and the record of what the planner was told stays."""

    order = _order(client, db_session, betrieb, positions=1)
    lea = _user(db_session, planner.lea)
    position = _labour(order)[0]["id"]
    _ok(_done(client, betrieb, lea, order, position))
    _ok(client.post(f"/v1/technician/positions/{position}/reopen", json={},
                    headers=headers(betrieb, AccessRole.TECHNICIAN, user_id=lea,
                                    if_match=_version(client, betrieb, order))))

    _ok(client.delete(f"/v1/service-orders/{order['id']}/positions/{position}",
                      headers=headers(betrieb, if_match=_version(client, betrieb, order))))

    (end,) = _ends(db_session)
    assert end.position_id == uuid.UUID(position) and end.done_by == lea


def test_a_job_not_yet_accepted_with_an_end_may_still_be_deleted(client, db_session, betrieb, planner, clock_at):
    order = new_order(client, db_session, betrieb)
    order = add_job(client, betrieb, order, "Service")
    job_id = order["jobs"][0]["id"]
    order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "1", text="Arbeit")), 201)
    _ok(_done(client, betrieb, _user(db_session, planner.lea), order, _labour(order)[0]["id"]))
    assert len(_ends(db_session)) == 1

    _ok(client.delete(f"/v1/service-orders/{order['id']}/jobs/{job_id}",
                      headers=headers(betrieb, if_match=_version(client, betrieb, order))))

    assert _ends(db_session)[0].job_id == uuid.UUID(job_id)
