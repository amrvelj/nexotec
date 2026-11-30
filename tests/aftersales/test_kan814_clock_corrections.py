"""KAN-814 part 3a: correcting a clock (section 3.5; decision 81; checks 30, 31, 42) —
the technician his own stopped clock of today, the desk any stopped clock with a
reason; the old value, the name and the time stay; two clocks of one person never
overlap.

«Now» is pinned at 16:00 Swiss time today (`clock_corrections.utcnow`); the car
arrived yesterday at 06:00, so every time of yesterday and today is after it."""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from sqlalchemy import select, update

from app.aftersales.models.service_clock import ClockStopCause, ServiceOrderClock, ServiceOrderClockCorrection
from app.aftersales.models.service_order import ServiceOrder, ServiceOrderState
from app.aftersales.models.service_stay import ServiceStay
from app.aftersales.services import clock_corrections
from app.core.auth import AccessRole
from app.core.relative_dates import session_zone
from tests.aftersales.service_order_support import (
    add_job,
    add_position,
    headers,
    labour_by_time,
    make_betrieb,
    new_order,
)
from tests.identity_support import create_user


@pytest.fixture()
def betrieb(client, db_session):
    return make_betrieb(client, db_session)


def at(hour: int, minute: int = 0, *, days: int = 0) -> dt.datetime:
    day = dt.datetime.now(session_zone()).date() + dt.timedelta(days=days)
    return dt.datetime.combine(day, dt.time(hour, minute), tzinfo=session_zone()).astimezone(dt.UTC)


@pytest.fixture(autouse=True)
def now(monkeypatch):
    monkeypatch.setattr(clock_corrections, "utcnow", lambda: at(16))


def _ok(response, status: int = 201) -> dict:
    assert response.status_code == status, response.text
    return response.json()


def _reason(response) -> str:
    return response.json()["error"]["details"]["reason"]


def _technician(client, betrieb, first: str = "Marco") -> uuid.UUID:
    user = create_user(client, str(betrieb.id), firstName=first, lastName="Mechaniker", role="technician",
                       accessRoles=["technician"], isDealerManager=False)
    return uuid.UUID(user["id"])


def _tech(betrieb, user_id: uuid.UUID) -> dict[str, str]:
    return headers(betrieb, AccessRole.TECHNICIAN, user_id=user_id)


@pytest.fixture()
def order(client, db_session, betrieb) -> dict:
    """An accepted order whose car arrived yesterday at 06:00, one labour position."""

    made = new_order(client, db_session, betrieb)
    made = add_job(client, betrieb, made)
    job_id = made["jobs"][0]["id"]
    made = _ok(add_position(client, betrieb, made, job_id, **labour_by_time(betrieb, "2", text="Arbeit")))
    made = _ok(client.post(f"/v1/service-orders/{made['id']}/answers",
                           json={"channel": "desk", "jobs": [{"jobId": job_id, "result": "accepted"}]},
                           headers=headers(betrieb, if_match=made["version"])))
    made = _ok(client.post(f"/v1/service-orders/{made['id']}/arrival", json={"mileage": 42_000},
                           headers=headers(betrieb, if_match=made["version"])))
    db_session.execute(update(ServiceStay).where(ServiceStay.tenant_id == betrieb.id).values(arrived_at=at(6, days=-1)))
    db_session.commit()
    return made


def _clock(db, order: dict, user_id: uuid.UUID, start: dt.datetime, stop: dt.datetime | None) -> uuid.UUID:
    position = next(p for p in order["jobs"][0]["positions"] if p["kind"] == "labour_time")
    clock = ServiceOrderClock(
        tenant_id=db.scalar(select(ServiceOrder.tenant_id).where(ServiceOrder.id == uuid.UUID(order["id"]))),
        service_order_id=uuid.UUID(order["id"]), job_id=uuid.UUID(order["jobs"][0]["id"]),
        position_id=uuid.UUID(position["id"]), user_id=user_id, user_label="Marco Mechaniker",
        user_label_refreshed_at=start, started_at=start, stopped_at=stop,
        stopped_by=user_id if stop else None, stop_cause=ClockStopCause.BY_PERSON if stop else None,
    )
    db.add(clock)
    db.commit()
    return clock.id


def _body(db, clock_id, start, stop, reason, expected) -> dict:
    """The new times, and the times the screen showed: by default the clock's own now."""

    if expected is None:
        db.expire_all()
        clock = db.get(ServiceOrderClock, clock_id)
        expected = (clock.started_at, clock.stopped_at or clock.started_at)
    body = {"expectedStartedAt": expected[0].isoformat(), "expectedStoppedAt": expected[1].isoformat(),
            "startedAt": start.isoformat(), "stoppedAt": stop.isoformat()}
    if reason is not None:
        body["reason"] = reason
    return body


def _own(client, betrieb, user_id, clock_id, start, stop, reason=None, *, expected=None, db=None, request_headers=None):
    return client.post(f"/v1/technician/clocks/{clock_id}/corrections",
                       json=_body(db or _DB[0], clock_id, start, stop, reason, expected),
                       headers=request_headers or _tech(betrieb, user_id))


def _desk(client, betrieb, order, clock_id, start, stop, reason=None, *, request_headers=None, expected=None):
    return client.post(f"/v1/service-orders/{order['id']}/clocks/{clock_id}/corrections",
                       json=_body(_DB[0], clock_id, start, stop, reason, expected),
                       headers=request_headers or headers(betrieb))


_DB: list = []


@pytest.fixture(autouse=True)
def _remember_db(db_session):
    _DB[:] = [db_session]
    yield
    _DB.clear()


# --- check 30: the technician corrects his own clock of today -------------------------------------


def test_check_30_he_shortens_his_own_clock_of_today_without_a_reason(client, db_session, betrieb, order):
    marco = _technician(client, betrieb)
    clock_id = _clock(db_session, order, marco, at(8), at(9))

    corrected = _ok(_own(client, betrieb, marco, clock_id, at(8), at(8, 45)))

    assert dt.datetime.fromisoformat(corrected["stoppedAt"]) == at(8, 45)
    db_session.expire_all()
    clock = db_session.get(ServiceOrderClock, clock_id)
    assert (clock.started_at, clock.stopped_at) == (at(8), at(8, 45))
    (row,) = db_session.scalars(select(ServiceOrderClockCorrection)).all()
    assert (row.old_started_at, row.old_stopped_at, row.new_started_at, row.new_stopped_at) == (at(8), at(9), at(8), at(8, 45))
    assert (row.by_desk, row.reason, row.corrected_by) == (False, None, marco)
    assert [c["byDesk"] for c in corrected["corrections"]] == [False]
    assert float(corrected["clockedMinutes"]) == 45


def test_check_30_a_longer_time_needs_a_reason(client, db_session, betrieb, order):
    marco = _technician(client, betrieb)
    clock_id = _clock(db_session, order, marco, at(8), at(9))

    refused = _own(client, betrieb, marco, clock_id, at(8), at(9, 30))
    assert refused.status_code == 422 and _reason(refused) == "service_order_clock_reason_required"
    blank = _own(client, betrieb, marco, clock_id, at(8), at(9, 30), reason="   ")
    assert _reason(blank) == "service_order_clock_reason_required"

    corrected = _ok(_own(client, betrieb, marco, clock_id, at(8), at(9, 30), reason="Vergessen zu stoppen"))
    assert corrected["corrections"][0]["reason"] == "Vergessen zu stoppen"


def test_check_30_yesterdays_clock_he_cannot_change(client, db_session, betrieb, order):
    marco = _technician(client, betrieb)
    yesterday = _clock(db_session, order, marco, at(8, days=-1), at(9, days=-1))
    today = _clock(db_session, order, marco, at(8), at(9))

    refused = _own(client, betrieb, marco, yesterday, at(8, days=-1), at(8, 30, days=-1))
    assert refused.status_code == 409 and _reason(refused) == "service_order_clock_another_day"
    moved = _own(client, betrieb, marco, today, at(8, days=-1), at(8, 30, days=-1))
    assert _reason(moved) == "service_order_clock_another_day"
    assert db_session.scalars(select(ServiceOrderClockCorrection)).all() == []


def test_check_42_a_technician_cannot_correct_another_persons_clock(client, db_session, betrieb, order):
    marco, lea = _technician(client, betrieb), _technician(client, betrieb, "Lea")
    clock_id = _clock(db_session, order, marco, at(8), at(9))

    assert _own(client, betrieb, lea, clock_id, at(8), at(8, 30)).status_code == 404
    desk = _desk(client, betrieb, order, clock_id, at(8), at(8, 30), "x", request_headers=_tech(betrieb, lea))
    assert desk.status_code == 403  # the desk's row: no technician-only user
    assert db_session.scalars(select(ServiceOrderClockCorrection)).all() == []


# --- check 31: the desk corrects any clock with a reason ---------------------------------------------


def test_check_31_the_desk_corrects_any_clock_with_a_reason_and_the_old_value_stays(client, db_session, betrieb, order):
    marco = _technician(client, betrieb)
    yesterday = _clock(db_session, order, marco, at(8, days=-1), at(9, days=-1))

    refused = _desk(client, betrieb, order, yesterday, at(8, days=-1), at(8, 30, days=-1))
    assert refused.status_code == 422 and _reason(refused) == "service_order_clock_reason_required"
    first = _ok(_desk(client, betrieb, order, yesterday, at(8, days=-1), at(8, 30, days=-1), "Pause nicht gestoppt"))
    _ok(_desk(client, betrieb, order, yesterday, at(7, 45, days=-1), at(8, 30, days=-1), "Beginn korrigiert"))

    listed = _ok(client.get(f"/v1/service-orders/{order['id']}/clocks", headers=headers(betrieb)), 200)
    (clock,) = listed
    old = [(c["oldStartedAt"], c["oldStoppedAt"], c["reason"], c["byDesk"]) for c in clock["corrections"]]
    assert [o[2] for o in old] == ["Pause nicht gestoppt", "Beginn korrigiert"] and all(o[3] for o in old)
    assert first["corrections"][0]["correctedByLabel"]
    rows = db_session.scalars(select(ServiceOrderClockCorrection).order_by(ServiceOrderClockCorrection.corrected_at)).all()
    assert [(r.old_started_at, r.old_stopped_at) for r in rows] == [
        (at(8, days=-1), at(9, days=-1)), (at(8, days=-1), at(8, 30, days=-1))
    ]
    assert all(r.corrected_by == betrieb.user_id for r in rows)


def test_check_31_two_clocks_of_one_person_never_overlap(client, db_session, betrieb, order):
    marco = _technician(client, betrieb)
    first = _clock(db_session, order, marco, at(8), at(9))
    _clock(db_session, order, marco, at(9, 30), at(10))

    for correct in (
        lambda: _own(client, betrieb, marco, first, at(8), at(9, 45), reason="länger"),
        lambda: _desk(client, betrieb, order, first, at(8), at(9, 31), "länger"),
    ):
        refused = correct()
        assert refused.status_code == 409 and _reason(refused) == "service_order_clock_overlap"
        assert refused.json()["error"]["details"]["orderNumber"] == order["orderNumber"]
    # Touching is not overlapping.
    _ok(_own(client, betrieb, marco, first, at(8), at(9, 30), reason="bis zur nächsten"))


def test_a_correction_may_not_overlap_his_running_clock(client, db_session, betrieb, order):
    marco = _technician(client, betrieb)
    first = _clock(db_session, order, marco, at(8), at(9))
    _clock(db_session, order, marco, at(15), None)

    refused = _desk(client, betrieb, order, first, at(8), at(15, 30), "länger")
    assert _reason(refused) == "service_order_clock_overlap"


# --- the other refusals of table 3.5 ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("start", "stop", "status", "reason"),
    [
        ((9, 0), (8, 0), 422, "service_order_clock_end_before_start"),
        ((9, 0), (9, 0), 422, "service_order_clock_end_before_start"),
        ((8, 0), (16, 30), 422, "service_order_clock_in_future"),
        ((8, 0), (9, 0), 422, "service_order_clock_unchanged"),
    ],
)
def test_the_times_are_refused_when_they_cannot_be(client, db_session, betrieb, order, start, stop, status, reason):
    marco = _technician(client, betrieb)
    clock_id = _clock(db_session, order, marco, at(8), at(9))

    refused = _own(client, betrieb, marco, clock_id, at(*start), at(*stop), reason="x")
    assert refused.status_code == status and _reason(refused) == reason


def test_a_running_clock_is_not_corrected(client, db_session, betrieb, order):
    marco = _technician(client, betrieb)
    clock_id = _clock(db_session, order, marco, at(8), None)

    refused = _own(client, betrieb, marco, clock_id, at(8), at(9))
    assert refused.status_code == 409 and _reason(refused) == "service_order_clock_running"


def test_a_start_before_the_car_was_received_is_refused(client, db_session, betrieb, order):
    marco = _technician(client, betrieb)
    clock_id = _clock(db_session, order, marco, at(8, days=-1), at(9, days=-1))

    refused = _desk(client, betrieb, order, clock_id, at(5, 30, days=-1), at(9, days=-1), "früher")
    assert refused.status_code == 409 and _reason(refused) == "service_order_clock_before_arrival"
    # The phone too (ADR-243 point 14): the car arrived today at 07:00 in this case.
    db_session.execute(update(ServiceStay).where(ServiceStay.tenant_id == betrieb.id).values(arrived_at=at(7)))
    db_session.commit()
    today = _clock(db_session, order, marco, at(8), at(9))
    phone = _own(client, betrieb, marco, today, at(6, 30), at(9), reason="früher")
    assert phone.status_code == 409 and _reason(phone) == "service_order_clock_before_arrival"


def test_a_frozen_order_is_not_corrected(client, db_session, betrieb, order):
    marco = _technician(client, betrieb)
    clock_id = _clock(db_session, order, marco, at(8), at(9))
    db_session.execute(update(ServiceOrder).where(ServiceOrder.id == uuid.UUID(order["id"]))
                       .values(state=ServiceOrderState.READY_FOR_BILLING))
    db_session.commit()

    for refused in (
        _desk(client, betrieb, order, clock_id, at(8), at(8, 30), "x"),
        _own(client, betrieb, marco, clock_id, at(8), at(8, 30)),
    ):
        assert refused.status_code == 409 and _reason(refused) == "service_order_frozen"
    assert db_session.scalars(select(ServiceOrderClockCorrection)).all() == []


def test_a_correction_does_not_move_the_orders_version(client, db_session, betrieb, order):
    marco = _technician(client, betrieb)
    clock_id = _clock(db_session, order, marco, at(8), at(9))
    before = _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)), 200)["version"]

    _ok(_desk(client, betrieb, order, clock_id, at(8), at(8, 30), "x"))

    assert _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)), 200)["version"] == before


def test_another_betriebs_order_and_clock_are_not_found(client, db_session, betrieb, order):
    marco = _technician(client, betrieb)
    clock_id = _clock(db_session, order, marco, at(8), at(9))
    other = make_betrieb(client, db_session)
    stranger = _technician(client, other, "Fremd")

    assert client.get(f"/v1/service-orders/{order['id']}/clocks", headers=headers(other)).status_code == 404
    assert _desk(client, betrieb, order, clock_id, at(8), at(8, 30), "x", request_headers=headers(other)).status_code == 404
    assert _own(client, other, stranger, clock_id, at(8), at(8, 30)).status_code == 404
    assert db_session.scalars(select(ServiceOrderClockCorrection)).all() == []


def test_a_clock_corrected_meanwhile_is_refused(client, db_session, betrieb, order):
    """Two people at the desk: the second one's screen showed the times before the first one's
    correction — refused, never a silent overwrite."""

    marco = _technician(client, betrieb)
    clock_id = _clock(db_session, order, marco, at(8), at(9))
    _ok(_desk(client, betrieb, order, clock_id, at(8), at(8, 30), "first", expected=(at(8), at(9))))

    refused = _desk(client, betrieb, order, clock_id, at(8), at(8, 45), "second", expected=(at(8), at(9)))

    assert refused.status_code == 409 and _reason(refused) == "service_order_clock_changed"
    assert len(db_session.scalars(select(ServiceOrderClockCorrection)).all()) == 1


def test_a_time_without_its_zone_is_refused(client, db_session, betrieb, order):
    marco = _technician(client, betrieb)
    clock_id = _clock(db_session, order, marco, at(8), at(9))
    body = {"expectedStartedAt": at(8).isoformat(), "expectedStoppedAt": at(9).isoformat(),
            "startedAt": "2026-11-30T08:00:00", "stoppedAt": "2026-11-30T08:30:00"}

    refused = client.post(f"/v1/technician/clocks/{clock_id}/corrections", json=body, headers=_tech(betrieb, marco))

    assert refused.status_code == 422
    assert db_session.scalars(select(ServiceOrderClockCorrection)).all() == []


def test_today_is_the_swiss_day_not_the_utc_day(client, db_session, betrieb, order, monkeypatch):
    """At 00:45 Swiss time the UTC date is still yesterday's: a clock from 00:10 to 00:30 is of
    today and may be corrected on the phone; one from 23:30 the evening before may not."""

    monkeypatch.setattr(clock_corrections, "utcnow", lambda: at(0, 45))
    marco = _technician(client, betrieb)
    today = _clock(db_session, order, marco, at(0, 10), at(0, 30))
    last_night = _clock(db_session, order, marco, at(23, 30, days=-1), at(23, 50, days=-1))

    _ok(_own(client, betrieb, marco, today, at(0, 10), at(0, 20)))
    refused = _own(client, betrieb, marco, last_night, at(23, 30, days=-1), at(23, 40, days=-1))
    assert refused.status_code == 409 and _reason(refused) == "service_order_clock_another_day"


def test_a_correction_is_in_the_orders_history(client, db_session, betrieb, order):
    marco = _technician(client, betrieb)
    clock_id = _clock(db_session, order, marco, at(8), at(9))

    _ok(_desk(client, betrieb, order, clock_id, at(8), at(8, 30), "Pause"))

    history = _ok(client.get(f"/v1/service-orders/{order['id']}/history", headers=headers(betrieb)), 200)["items"]
    (row,) = [item for item in history if item["action"] == "service_order_clock_corrected"]
    assert row["after"]["reason"] == "Pause" and row["after"]["byDesk"] is True


def test_the_shown_times_are_compared_to_the_millisecond(client, db_session, betrieb, order):
    """A stored clock keeps microseconds; a browser's `Date` sends back milliseconds only."""

    marco = _technician(client, betrieb)
    start, stop = at(8).replace(microsecond=622_325), at(9).replace(microsecond=101_999)
    clock_id = _clock(db_session, order, marco, start, stop)
    shown = (start.replace(microsecond=622_000), stop.replace(microsecond=101_000))

    _ok(_own(client, betrieb, marco, clock_id, at(8), at(8, 45), expected=shown))


def test_part_3b_the_desks_correction_tells_the_person_his_own_tells_nobody(client, db_session, betrieb, order):
    """Decision 81, «the person is told»: every correction states its fact in its own
    transaction; platform's consumer tells the person only of somebody else's."""

    from app.core.outbox_model import OutboxMessage
    from app.platform.consumers import handle_service_order_clock_corrected_message
    from app.platform.identity.models.notification import Notification

    marco = _technician(client, betrieb)
    clock_id = _clock(db_session, order, marco, at(8), at(9))
    _ok(_own(client, betrieb, marco, clock_id, at(8), at(8, 50)))
    _ok(_desk(client, betrieb, order, clock_id, at(8), at(8, 40), "Pause"))

    db_session.expire_all()
    facts = db_session.scalars(
        select(OutboxMessage).where(OutboxMessage.event_type == "aftersales.service_order_clock.corrected")
        .order_by(OutboxMessage.created_at)
    ).all()
    assert [(f.payload["byDesk"], f.payload["person"]) for f in facts] == [(False, str(marco)), (True, str(marco))]
    for fact in facts:
        handle_service_order_clock_corrected_message(db_session, fact)
    db_session.commit()

    told = db_session.scalars(select(Notification).where(Notification.user_id == marco)).all()
    assert [n.event_code for n in told] == ["assignment.workshop_clock_corrected"]


def test_part_3b_unchanged_and_longer_are_judged_to_the_millisecond(client, db_session, betrieb, order):
    """A browser sends the stored times back with milliseconds only: that is «unchanged», and a
    sub-millisecond difference never makes the time «longer»."""

    marco = _technician(client, betrieb)
    start, stop = at(8).replace(microsecond=622_325), at(9).replace(microsecond=101_999)
    clock_id = _clock(db_session, order, marco, start, stop)
    shown = (start.replace(microsecond=622_000), stop.replace(microsecond=101_000))

    unchanged = _own(client, betrieb, marco, clock_id, shown[0], shown[1], expected=shown)
    assert unchanged.status_code == 422 and _reason(unchanged) == "service_order_clock_unchanged"
    # The start a millisecond later: shorter at the millisecond, so no reason is asked.
    _ok(_own(client, betrieb, marco, clock_id, start.replace(microsecond=623_000), shown[1], expected=shown))


def test_part_3b_a_sub_millisecond_difference_never_makes_the_time_longer(client, db_session, betrieb, order):
    """Stored 08:00:00.622999–09:00:00.101000; the phone sends 08:00:00.621–09:00:00.100 without a
    reason: a millisecond shorter at either end, so not longer at the millisecond — though 0.999 ms
    longer in raw microseconds."""

    marco = _technician(client, betrieb)
    start, stop = at(8).replace(microsecond=622_999), at(9).replace(microsecond=101_000)
    clock_id = _clock(db_session, order, marco, start, stop)
    shown = (start.replace(microsecond=622_000), stop)

    _ok(_own(client, betrieb, marco, clock_id, start.replace(microsecond=621_000), stop.replace(microsecond=100_000),
             expected=shown))

