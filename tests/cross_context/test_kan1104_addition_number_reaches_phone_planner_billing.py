"""KAN-1104 (ADR-332 follow-up): an addition job «Ergänzung n» keeps its plain name; every read that
names the job outside the desk's order read carries n beside it — the technician's phone (P1's card,
P2's job, the clock), the planner's booking, «Verrechnung»'s times and the package's lines — so each
screen composes «Ergänzung n: <name>» in the user's language. The composed text is never stored.

Cross-context: the work booking is written by Aftersales through `planning.public.book` and read back
from the planner page's API.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from sqlalchemy import select

from app.aftersales.services import clocks
from app.core.auth import AccessRole
from app.core.relative_dates import session_zone
from app.planning.models.booking import Booking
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


def at(hour: int, minute: int = 0) -> dt.datetime:
    day = dt.datetime.now(session_zone()).date()
    return dt.datetime.combine(day, dt.time(hour, minute), tzinfo=session_zone()).astimezone(dt.UTC)


@pytest.fixture(autouse=True)
def clock_at(monkeypatch):
    """A start happens at 08:07 Swiss time today, whatever the hour the suite runs."""

    monkeypatch.setattr(clocks, "utcnow", lambda: at(8, 7))


def _ok(response, status: int = 200) -> dict:
    assert response.status_code == status, response.text
    return response.json()


def _answer(client, betrieb, order: dict, job_id: str) -> dict:
    return _ok(client.post(f"/v1/service-orders/{order['id']}/answers",
                           json={"channel": "desk", "jobs": [{"jobId": job_id, "result": "accepted"}]},
                           headers=headers(betrieb, if_match=order["version"])), 201)


def _labour(job: dict) -> str:
    return next(p["id"] for p in job["positions"] if p["kind"] == "labour_time")


def _with_accepted_addition(client, db_session, betrieb) -> tuple[dict, dict, dict]:
    """An order, its car here: «Bremsen vorne» accepted with one labour line, and a new line added
    afterwards, which went onto «Ergänzung 1» (check 136), accepted too. Returns the order, the
    accepted job and its addition."""

    order = add_job(client, betrieb, new_order(client, db_session, betrieb), "Bremsen vorne")
    job_id = order["jobs"][0]["id"]
    order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "1", text="Arbeit")), 201)
    order = _answer(client, betrieb, order, job_id)
    order = _ok(client.post(f"/v1/service-orders/{order['id']}/arrival", json={"mileage": 42_000},
                            headers=headers(betrieb, if_match=order["version"])), 201)
    order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "0.5", text="Scheiben")), 201)
    (addition,) = [job for job in order["jobs"] if job["additionOfJobId"] == job_id]
    order = _answer(client, betrieb, order, addition["id"])
    job = next(j for j in order["jobs"] if j["id"] == job_id)
    addition = next(j for j in order["jobs"] if j["id"] == addition["id"])
    assert (addition["name"], addition["additionNumber"], addition["answerState"]) == ("Bremsen vorne", 1, "accepted")
    return order, job, addition


def _book(client, betrieb, order: dict, job_id: str, planner: Planner) -> dict:
    return _ok(client.post(
        f"/v1/service-orders/{order['id']}/jobs/{job_id}/bookings",
        json={"workplaceId": str(planner.lift_2), "personIds": [str(planner.lea)],
              "startsAt": at(7, 30).isoformat(), "endsAt": at(9, 30).isoformat(), "confirmedWarnings": []},
        headers=headers(betrieb, if_match=order["version"]),
    ), 201)


def _lea(db_session, planner: Planner) -> uuid.UUID:
    user_id = db_session.get(Resource, planner.lea).user_id
    assert user_id is not None
    return user_id


def test_the_planner_and_the_phone_carry_the_addition_number_beside_the_plain_name(
    client, db_session, betrieb, planner
):
    order, job, addition = _with_accepted_addition(client, db_session, betrieb)
    order = _book(client, betrieb, order, addition["id"], planner)
    _book(client, betrieb, order, job["id"], planner)

    # The planner: the booking keeps the plain label and the number; the planner composes the title.
    day = _ok(client.get(f"/v1/dealerships/{betrieb.id}/planning/day", headers=headers(betrieb),
                         params={"locationId": str(betrieb.location_id),
                                 "date": dt.datetime.now(session_zone()).date().isoformat()}))
    booked = {b["job"]["id"]: b["job"] for b in day["bookings"] if b["kind"] == "work"}
    assert booked[addition["id"]] == {"id": addition["id"], "label": "Bremsen vorne", "additionNumber": 1}
    assert booked[job["id"]] == {"id": job["id"], "label": "Bremsen vorne", "additionNumber": None}
    db_session.expire_all()
    stored = {row.job_id: (row.job_label, row.job_addition_number) for row in db_session.scalars(select(Booking))}
    assert stored[uuid.UUID(addition["id"])] == ("Bremsen vorne", 1)  # never «Ergänzung 1: …»

    # P1: his two cards, one for each job, told apart by the number.
    lea = _lea(db_session, planner)
    tech = headers(betrieb, AccessRole.TECHNICIAN, user_id=lea)
    cards = {c["jobId"]: c for c in _ok(client.get("/v1/technician/today", headers=tech))["jobs"]}
    assert (cards[addition["id"]]["jobName"], cards[addition["id"]]["jobAdditionNumber"]) == ("Bremsen vorne", 1)
    assert (cards[job["id"]]["jobName"], cards[job["id"]]["jobAdditionNumber"]) == ("Bremsen vorne", None)

    # P2 and the clock: started on the addition's line, the job and both clock reads carry the number.
    started = _ok(client.post(f"/v1/technician/positions/{_labour(addition)}/clock", json={}, headers=tech), 201)
    assert started["job"]["jobAdditionNumber"] == 1
    assert started["clock"]["jobAdditionNumber"] == 1
    read = _ok(client.get(f"/v1/technician/jobs/{addition['id']}", headers=tech))
    assert (read["jobName"], read["jobAdditionNumber"]) == ("Bremsen vorne", 1)
    assert read["myRunningClock"]["jobAdditionNumber"] == 1
    assert _ok(client.get(f"/v1/technician/jobs/{job['id']}", headers=tech))["jobAdditionNumber"] is None
    today = _ok(client.get("/v1/technician/today", headers=tech))
    assert today["runningClock"]["jobAdditionNumber"] == 1


def test_a_clock_start_on_the_addition_puts_him_into_the_plan_with_the_number(client, db_session, betrieb, planner):
    """KAN-814 part 2c: his first clock of the job that day follows into the planner. The car's work of
    the day (the accepted job, Max at Bühne 2) gives the workplace; Lea is entered there for the addition,
    and the booking written by the follow keeps n beside the plain label."""

    order, job, addition = _with_accepted_addition(client, db_session, betrieb)
    _ok(client.post(
        f"/v1/service-orders/{order['id']}/jobs/{job['id']}/bookings",
        json={"workplaceId": str(planner.lift_2), "personIds": [str(planner.max)],
              "startsAt": at(7, 30).isoformat(), "endsAt": at(9, 30).isoformat(), "confirmedWarnings": []},
        headers=headers(betrieb, if_match=order["version"]),
    ), 201)
    tech = headers(betrieb, AccessRole.TECHNICIAN, user_id=_lea(db_session, planner))

    _ok(client.post(f"/v1/technician/positions/{_labour(addition)}/clock", json={}, headers=tech), 201)

    day = _ok(client.get(f"/v1/dealerships/{betrieb.id}/planning/day", headers=headers(betrieb),
                         params={"locationId": str(betrieb.location_id),
                                 "date": dt.datetime.now(session_zone()).date().isoformat()}))
    (entered,) = [b for b in day["bookings"] if b["job"] and b["job"]["id"] == addition["id"]]
    assert entered["job"] == {"id": addition["id"], "label": "Bremsen vorne", "additionNumber": 1}
    assert {r["resourceId"] for r in entered["resources"]} == {str(planner.lift_2), str(planner.lea)}


def test_verrechnung_and_the_package_keep_the_number_beside_the_name(client, db_session, betrieb, planner):
    order, job, addition = _with_accepted_addition(client, db_session, betrieb)
    lea = _lea(db_session, planner)
    tech = headers(betrieb, AccessRole.TECHNICIAN, user_id=lea)
    for position_id in (_labour(job), _labour(addition)):
        _ok(client.post(f"/v1/technician/positions/{position_id}/clock", json={}, headers=tech), 201)
        version = _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))["version"]
        _ok(client.post(f"/v1/technician/positions/{position_id}/done", json={},
                        headers=headers(betrieb, AccessRole.TECHNICIAN, user_id=lea, if_match=version)))

    billing = _ok(client.get(f"/v1/service-orders/{order['id']}/billing", headers=headers(betrieb)))
    times = {t["positionId"]: t for t in billing["times"]}
    assert (times[_labour(addition)]["jobName"], times[_labour(addition)]["jobAdditionNumber"]) == ("Bremsen vorne", 1)
    assert times[_labour(job)]["jobAdditionNumber"] is None

    for position_id in (_labour(job), _labour(addition)):
        version = _ok(client.get(f"/v1/service-orders/{order['id']}/billing", headers=headers(betrieb)))["version"]
        _ok(client.put(f"/v1/service-orders/{order['id']}/positions/{position_id}/time-to-bill",
                       json={"choice": "offered"}, headers=headers(betrieb, if_match=version)))
    version = _ok(client.get(f"/v1/service-orders/{order['id']}/billing", headers=headers(betrieb)))["version"]
    _ok(client.post(f"/v1/service-orders/{order['id']}/ready-for-billing", json={},
                    headers=headers(betrieb, if_match=version)), 201)

    package = _ok(client.get(f"/v1/service-orders/{order['id']}/billing", headers=headers(betrieb)))["package"]
    lines = {line["positionId"]: line for line in package["lines"]}
    assert (lines[_labour(addition)]["jobName"], lines[_labour(addition)]["jobAdditionNumber"]) == ("Bremsen vorne", 1)
    assert lines[_labour(job)]["jobAdditionNumber"] is None
