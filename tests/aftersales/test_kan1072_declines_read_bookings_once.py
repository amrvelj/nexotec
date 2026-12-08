"""KAN-1072: declining several jobs at once reads the order's bookings in the planner once,
before the commit, however many of the declined jobs hold work — and still releases each job's
work not started and keeps what started (check 20, as `test_kan812_order_in_planner.py` pins
for one job). What is carried out after the commit (`carry_out`, each release on a session of
its own, KAN-812) reads the booking again on purpose and is not counted here."""

from __future__ import annotations

import collections

from sqlalchemy import event, select

from app.aftersales.models.order_planning import ReleaseCause, ServiceOrderBookingRelease
from app.aftersales.services import booking_releases
from app.planning import public as planning
from tests.aftersales.planner_support import make_planner
from tests.aftersales.service_order_support import add_job, headers, make_betrieb, new_order
from tests.aftersales.test_kan812_order_in_planner import _book, _history_actions, _ok, _planning_job, at


def test_three_declined_jobs_with_work_read_the_planner_once_and_each_releases_its_own(
    client, db_session, monkeypatch
):
    betrieb = make_betrieb(client, db_session)
    planner = make_planner(client, db_session, betrieb)
    order = new_order(client, db_session, betrieb)
    for index in range(3):
        order = add_job(client, betrieb, order, f"Arbeit {index}")
    booked: dict[str, tuple[str, str]] = {}
    for index, job in enumerate(order["jobs"]):
        # One day each, so no two bookings meet: work begun (yesterday and before) and work to come.
        begun, coming = at(-1 - index, 8), at(1 + index, 8)
        order = _ok(_book(client, betrieb, order, job["id"], planner.lift_1, [planner.lea], begun, at(-1 - index, 9)), 201)
        order = _ok(_book(client, betrieb, order, job["id"], planner.lift_1, [planner.lea], coming, at(1 + index, 9)), 201)
        started, coming = sorted(_planning_job(order, job["id"])["bookings"], key=lambda b: b["startsAt"])
        booked[job["id"]] = (started["bookingId"], coming["bookingId"])

    reads: list[str] = []
    real_read = booking_releases.bookings_of_reference

    def _read(*args, **kwargs):
        reads.append("read")
        return real_read(*args, **kwargs)

    monkeypatch.setattr(booking_releases, "bookings_of_reference", _read)
    before_commit: list[int] = []
    real_carry_out = booking_releases.carry_out

    def _carry_out(factory, row_ids):
        before_commit.append(len(reads))
        return real_carry_out(factory, row_ids)

    monkeypatch.setattr(booking_releases, "carry_out", _carry_out)

    order = _ok(client.post(
        f"/v1/service-orders/{order['id']}/answers",
        json={"channel": "phone",
              "jobs": [{"jobId": job["id"], "result": "declined", "note": "Macht es selbst"} for job in order["jobs"]]},
        headers=headers(betrieb, if_match=order["version"]),
    ), 201)

    assert before_commit == [1], "the order's bookings are read once for the three declines"
    for job_id, (started, coming) in booked.items():
        status = {b["bookingId"]: b["status"] for b in _planning_job(order, job_id)["bookings"]}
        assert status == {started: "booked", coming: "released"}, job_id
    decisions = db_session.scalars(select(ServiceOrderBookingRelease)).all()
    assert sorted(str(d.booking_id) for d in decisions) == sorted(coming for _started, coming in booked.values())
    assert {d.cause for d in decisions} == {ReleaseCause.JOB_DECLINED}
    answered = [e for e in _history_actions(client, betrieb, order) if e["action"] == "service_order_job_answered"]
    assert sorted((e["after"]["bookingsReleased"], e["after"]["bookingsKept"]) for e in answered) == sorted(
        ([coming], [started]) for started, coming in booked.values()
    )
    planned = planning.bookings_of_reference(
        db_session, dealership_id=decisions[0].tenant_id, reference_id=decisions[0].service_order_id, include_released=True
    )
    assert {str(r.id): r.status for r in planned} == {
        booking: status
        for started, coming in booked.values()
        for booking, status in ((started, planning.BookingStatus.BOOKED), (coming, planning.BookingStatus.RELEASED))
    }



def _selects_before_the_commit(client, db_session, engine, monkeypatch, jobs: int) -> list[str]:
    """The SELECTs `POST …/answers` sends before its commit when it declines `jobs` jobs, each
    holding work begun and work to come. What is carried out after the commit (`carry_out`, each
    release on a session of its own, KAN-812) reads the booking again on purpose and is not
    counted: the count stops where `carry_out` begins."""

    betrieb = make_betrieb(client, db_session)
    planner = make_planner(client, db_session, betrieb)
    order = new_order(client, db_session, betrieb)
    for index in range(jobs):
        order = add_job(client, betrieb, order, f"Arbeit {index}")
    for index, job in enumerate(order["jobs"]):
        begun, coming = at(-1 - index, 8), at(1 + index, 8)
        order = _ok(_book(client, betrieb, order, job["id"], planner.lift_1, [planner.lea], begun, at(-1 - index, 9)), 201)
        order = _ok(_book(client, betrieb, order, job["id"], planner.lift_1, [planner.lea], coming, at(1 + index, 9)), 201)

    recorded: list[str] = []
    committed_at: list[int] = []
    real_carry_out = booking_releases.carry_out

    def _carry_out(factory, row_ids):
        committed_at.append(len(recorded))
        return real_carry_out(factory, row_ids)

    def _record(_conn, _cursor, statement, *_args) -> None:
        recorded.append(" ".join(statement.split()))

    monkeypatch.setattr(booking_releases, "carry_out", _carry_out)
    event.listen(engine, "before_cursor_execute", _record)
    try:
        response = client.post(
            f"/v1/service-orders/{order['id']}/answers",
            json={"channel": "phone",
                  "jobs": [{"jobId": job["id"], "result": "declined", "note": "Macht es selbst"} for job in order["jobs"]]},
            headers=headers(betrieb, if_match=order["version"]),
        )
    finally:
        event.remove(engine, "before_cursor_execute", _record)
        monkeypatch.setattr(booking_releases, "carry_out", real_carry_out)
    assert response.status_code == 201, response.text
    assert len(committed_at) == 1, "the decided releases are carried out once, after the commit"
    return [statement for statement in recorded[: committed_at[0]] if statement.startswith("SELECT")]


def test_declines_with_work_read_each_table_once_before_the_commit_however_many_jobs(
    client, db_session, engine, monkeypatch
):
    """The decline road with bookings (KAN-1072; the review's point): the bookings, the pending
    releases and the clocked jobs are each read once, whether one job or three hold work."""

    few = _selects_before_the_commit(client, db_session, engine, monkeypatch, 1)
    many = _selects_before_the_commit(client, db_session, engine, monkeypatch, 3)

    assert len(many) == len(few), "\n".join(many)
    assert {text: n for text, n in collections.Counter(many).items() if n > 1} == {}
