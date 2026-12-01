"""KAN-876 (Anto's answer A, 2026-12-01): deleting the job's last open labour position,
the rest of its labour done, ends the job's work in the planner as a «done» does
(decision 85, KAN-814 part 2d): its booking running at that moment ends then
(rounded up to the 15-minute grid), its bookings not started are released.

Nothing changes in the planner when an open labour position is left, when the
deleted position was the job's only labour position, or when what is deleted is
not labour. Everything happens at 10:07 Swiss time today."""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from sqlalchemy import select

from app.aftersales.models.order_planning import ServiceOrderWorkEnd
from app.aftersales.models.service_order import ServiceOrderJob
from app.aftersales.services import clocks, positions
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


def at(hour: int, minute: int = 0) -> dt.datetime:
    day = dt.datetime.now(session_zone()).date()
    return dt.datetime.combine(day, dt.time(hour, minute), tzinfo=session_zone()).astimezone(dt.UTC)


@pytest.fixture(autouse=True)
def ten_past_ten(monkeypatch):
    monkeypatch.setattr(clocks, "utcnow", lambda: at(10, 7))
    monkeypatch.setattr(positions, "utcnow", lambda: at(10, 7))


def _ok(response, status: int = 200) -> dict:
    assert response.status_code == status, response.text
    return response.json()


def _order(client, db_session, betrieb, *, labour: int = 2) -> dict:
    """An accepted order whose car is here: one job of `labour` labour positions and a text."""

    order = new_order(client, db_session, betrieb)
    order = add_job(client, betrieb, order, "Service")
    job_id = order["jobs"][0]["id"]
    for index in range(labour):
        order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "1.5", text=f"Arbeit {index}")),
                    201)
    order = _ok(add_position(client, betrieb, order, job_id, kind="text", text="Hinweis"), 201)
    order = _ok(client.post(f"/v1/service-orders/{order['id']}/answers",
                            json={"channel": "desk", "jobs": [{"jobId": job_id, "result": "accepted"}]},
                            headers=headers(betrieb, if_match=order["version"])), 201)
    return _ok(client.post(f"/v1/service-orders/{order['id']}/arrival", json={"mileage": 42_000},
                           headers=headers(betrieb, if_match=order["version"])), 201)


def _book(client, betrieb, planner, order: dict) -> dict:
    """Lea's work on the job: one booking running at 10:07 (08:00–12:00), one later (14:00–15:00)."""

    for starts, ends in ((at(8), at(12)), (at(14), at(15))):
        order = _ok(client.post(
            f"/v1/service-orders/{order['id']}/jobs/{order['jobs'][0]['id']}/bookings",
            json={"workplaceId": str(planner.lift_1), "personIds": [str(planner.lea)],
                  "startsAt": starts.isoformat(), "endsAt": ends.isoformat(), "confirmedWarnings": []},
            headers=headers(betrieb, if_match=order["version"]),
        ), 201)
    return order


def _version(client, betrieb, order: dict) -> int:
    return _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))["version"]


def _lea(db, planner: Planner) -> uuid.UUID:
    user_id = db.get(Resource, planner.lea).user_id
    assert user_id is not None
    return user_id


def _done(client, betrieb, user_id: uuid.UUID, order: dict, position_id: str) -> None:
    _ok(client.post(
        f"/v1/technician/positions/{position_id}/done", json={},
        headers=headers(betrieb, AccessRole.TECHNICIAN, user_id=user_id, if_match=_version(client, betrieb, order)),
    ))


def _delete(client, betrieb, order: dict, position_id: str) -> dict:
    return _ok(client.delete(f"/v1/service-orders/{order['id']}/positions/{position_id}",
                             headers=headers(betrieb, if_match=_version(client, betrieb, order))))


def _positions(order: dict, kind: str) -> list[dict]:
    return [p for p in order["jobs"][0]["positions"] if p["kind"] == kind]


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


def _as_booked(db, order: dict) -> list[tuple[dt.datetime, dt.datetime]]:
    return [(w.starts_at, w.ends_at) for w in _work(db, order)]


def test_deleting_the_last_open_labour_position_ends_the_jobs_work_like_a_done(client, db_session, betrieb, planner):
    order = _book(client, betrieb, planner, _order(client, db_session, betrieb))
    done, still_open = _positions(order, "labour_time")
    _done(client, betrieb, _lea(db_session, planner), order, done["id"])
    assert _ends(db_session) == []

    _delete(client, betrieb, order, still_open["id"])

    (running,) = _work(db_session, order)
    assert (running.starts_at, running.ends_at) == (at(8), at(10, 15))  # ends then, rounded up to the grid
    later = next(w for w in _work(db_session, order, released=True) if w.starts_at == at(14))
    assert later.status is planning.BookingStatus.RELEASED
    (end,) = _ends(db_session)
    assert end.position_id == uuid.UUID(still_open["id"])
    assert (end.done_at, end.done_by) == (at(10, 7), betrieb.user_id)  # the desk's deletion, frozen
    assert (end.bookings_ended, end.bookings_released, end.attempts, end.last_error) == (1, 1, 1, None)


def test_an_open_labour_position_left_changes_nothing(client, db_session, betrieb, planner):
    order = _book(client, betrieb, planner, _order(client, db_session, betrieb, labour=3))
    first, _, third = _positions(order, "labour_time")
    _done(client, betrieb, _lea(db_session, planner), order, first["id"])

    _delete(client, betrieb, order, third["id"])

    assert _ends(db_session) == []
    assert _as_booked(db_session, order) == [(at(8), at(12)), (at(14), at(15))]


def test_the_jobs_only_labour_position_deleted_is_not_a_done(client, db_session, betrieb, planner):
    """The desk may be replacing it: the job has no work done, so the planner stays as it is."""

    order = _book(client, betrieb, planner, _order(client, db_session, betrieb, labour=1))

    _delete(client, betrieb, order, _positions(order, "labour_time")[0]["id"])

    assert _ends(db_session) == []
    assert _as_booked(db_session, order) == [(at(8), at(12)), (at(14), at(15))]


def test_deleting_a_text_after_the_last_done_decides_no_second_end(client, db_session, betrieb, planner):
    order = _book(client, betrieb, planner, _order(client, db_session, betrieb, labour=1))
    _done(client, betrieb, _lea(db_session, planner), order, _positions(order, "labour_time")[0]["id"])
    assert len(_ends(db_session)) == 1

    _delete(client, betrieb, order, _positions(order, "text")[0]["id"])

    assert len(_ends(db_session)) == 1
