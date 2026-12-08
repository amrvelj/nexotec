"""KAN-1005 criterion 8 (ruling 211; build slice 1, tables 3.3 and 3.5; checks 50 and 51):
the desk finishes for a technician who went home without tapping «Fertig» or never clocked.

- Check 50: everybody with the role aftersales marks a labour position «done for» a named
  technician, with a reason; the position shows his name, who recorded it, when and why; he is
  told; refused while the VIN is missing (ruling 185), on a frozen order, for a text.
- Check 51: the desk adds worked time for him as a stopped clock with start and end and a
  reason; it shows who recorded it; he is told; it never overlaps another clock of his, never
  lies in the future, never before the car was received; the choice of the time to bill opens
  again (decision 81).

«Now» is pinned at 16:00 Swiss time today (`clock_corrections.utcnow`); the car arrived
yesterday at 06:00."""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from sqlalchemy import select, update

from app.aftersales.models.service_clock import ClockStopCause, ServiceOrderClock
from app.aftersales.models.service_order import ServiceOrder, ServiceOrderPosition, ServiceOrderState
from app.aftersales.models.service_stay import ServiceStay
from app.aftersales.services import clock_corrections
from app.core.audit_model import AuditEvent as AuditLog
from app.core.auth import AccessRole
from app.core.outbox_model import OutboxMessage
from app.core.relative_dates import session_zone
from app.platform.consumers import handle_service_order_clock_added_message, handle_service_order_position_done_message
from app.platform.identity.models.notification import Notification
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


def _ok(response, status: int = 200) -> dict:
    assert response.status_code == status, response.text
    return response.json()


def _reason(response) -> str:
    return response.json()["error"]["details"]["reason"]


def _technician(client, betrieb, first: str = "Marco") -> uuid.UUID:
    user = create_user(client, str(betrieb.id), firstName=first, lastName="Mechaniker", role="technician",
                       accessRoles=["technician"], isDealerManager=False)
    return uuid.UUID(user["id"])


@pytest.fixture()
def order(client, db_session, betrieb) -> dict:
    """An accepted order whose car arrived yesterday at 06:00, one labour position by time."""

    made = new_order(client, db_session, betrieb)
    made = add_job(client, betrieb, made)
    job_id = made["jobs"][0]["id"]
    made = _ok(add_position(client, betrieb, made, job_id, **labour_by_time(betrieb, "2", text="Bremsen")), 201)
    made = _ok(client.post(f"/v1/service-orders/{made['id']}/answers",
                           json={"channel": "desk", "jobs": [{"jobId": job_id, "result": "accepted"}]},
                           headers=headers(betrieb, if_match=made["version"])), 201)
    made = _ok(client.post(f"/v1/service-orders/{made['id']}/arrival", json={"mileage": 42_000},
                           headers=headers(betrieb, if_match=made["version"])), 201)
    db_session.execute(update(ServiceStay).where(ServiceStay.tenant_id == betrieb.id).values(arrived_at=at(6, days=-1)))
    db_session.commit()
    return made


def _position(order: dict) -> dict:
    return next(p for p in order["jobs"][0]["positions"] if p["kind"] == "labour_time")


def _current(client, betrieb, order) -> dict:
    return _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))


def _done_for(client, betrieb, order, user_id, reason="Ist nach Hause gegangen, ohne «Fertig» zu tippen", *,
              confirm=False, request_headers=None):
    current = _current(client, betrieb, order)
    return client.post(
        f"/v1/service-orders/{order['id']}/positions/{_position(order)['id']}/done-for",
        json={"userId": str(user_id), "reason": reason, "confirmWhileClocked": confirm},
        headers=request_headers or headers(betrieb, if_match=current["version"]),
    )


def _add(client, betrieb, order, user_id, start, stop, reason="Hat vergessen zu stempeln", *, request_headers=None):
    body = {"positionId": _position(order)["id"], "userId": str(user_id), "startedAt": start.isoformat(),
            "stoppedAt": stop.isoformat()}
    if reason is not None:
        body["reason"] = reason
    return client.post(f"/v1/service-orders/{order['id']}/clocks", json=body,
                       headers=request_headers or headers(betrieb))


def _clock(db, order: dict, user_id: uuid.UUID, start: dt.datetime, stop: dt.datetime | None) -> uuid.UUID:
    clock = ServiceOrderClock(
        tenant_id=db.scalar(select(ServiceOrder.tenant_id).where(ServiceOrder.id == uuid.UUID(order["id"]))),
        service_order_id=uuid.UUID(order["id"]), job_id=uuid.UUID(order["jobs"][0]["id"]),
        position_id=uuid.UUID(_position(order)["id"]), user_id=user_id, user_label="Someone",
        user_label_refreshed_at=start, started_at=start, stopped_at=stop,
        stopped_by=user_id if stop else None, stop_cause=ClockStopCause.BY_PERSON if stop else None,
    )
    db.add(clock)
    db.commit()
    return clock.id


def _ago(**delta) -> dt.datetime:
    """A running clock's start in real time: «done» ends it at the real now (`clocks.utcnow`)."""

    return dt.datetime.now(dt.UTC) - dt.timedelta(**delta)


def _facts(db, event_type: str) -> list[OutboxMessage]:
    return list(db.scalars(select(OutboxMessage).where(OutboxMessage.event_type == event_type)))


def _told(db, order_id: str) -> list[Notification]:
    return list(db.scalars(select(Notification).where(Notification.subject_id == uuid.UUID(order_id))))


# --- check 50: «done for» a technician ---------------------------------------------------------------


def test_check_50_the_desk_marks_a_position_done_for_him_and_the_position_says_who_when_why(
    client, db_session, betrieb, order
):
    marco = _technician(client, betrieb)

    read = _ok(_done_for(client, betrieb, order, marco))

    position = _position(read)
    assert position["state"] == "done"
    assert position["doneBy"] == str(marco) and position["doneByLabel"] == "Marco Mechaniker"
    assert position["doneRecordedByLabel"]  # the desk's name as it stood
    assert position["doneReason"] == "Ist nach Hause gegangen, ohne «Fertig» zu tippen"
    assert position["doneAt"] is not None
    history = db_session.scalars(
        select(AuditLog).where(AuditLog.entity_id == uuid.UUID(order["id"]), AuditLog.action == "service_order_position_done")
    ).one()
    assert history.after["doneFor"] == str(marco) and history.after["reason"] == position["doneReason"]


def test_check_50_he_is_told_and_nobody_else_is(client, db_session, betrieb, order):
    marco = _technician(client, betrieb)
    _ok(_done_for(client, betrieb, order, marco))
    (fact,) = _facts(db_session, "aftersales.service_order_position.done")
    assert fact.payload["doneBy"] == str(marco) and fact.payload["recordedBy"] is not None

    handle_service_order_position_done_message(db_session, fact)
    db_session.commit()

    (row,) = _told(db_session, order["id"])
    assert row.user_id == marco and row.event_code == "assignment.workshop_position_done_for"
    assert row.params["positionText"] == "Bremsen" and row.params["recordedBy"]
    assert row.link == f"/workshop/jobs/{order['jobs'][0]['id']}"


def test_check_50_his_own_tap_tells_nobody_as_before(client, db_session, betrieb, order):
    """The phone's «Fertig» carries no `recordedBy`: the consumer behaves as before KAN-1005."""

    marco = _technician(client, betrieb)
    current = _current(client, betrieb, order)
    _ok(client.post(f"/v1/technician/positions/{_position(order)['id']}/done", json={},
                    headers=headers(betrieb, AccessRole.TECHNICIAN, user_id=marco, if_match=current["version"])))
    (fact,) = _facts(db_session, "aftersales.service_order_position.done")
    assert fact.payload["recordedBy"] is None

    handle_service_order_position_done_message(db_session, fact)
    db_session.commit()
    assert _told(db_session, order["id"]) == []
    assert _position(_current(client, betrieb, order))["doneRecordedByLabel"] is None


def test_check_50_his_running_clock_ends_without_asking_anybody_elses_is_asked_first(
    client, db_session, betrieb, order
):
    marco, lea = _technician(client, betrieb), _technician(client, betrieb, "Lea")
    _clock(db_session, order, marco, _ago(hours=3), None)

    _ok(_done_for(client, betrieb, order, marco))
    db_session.expire_all()
    clock = db_session.scalars(select(ServiceOrderClock).where(ServiceOrderClock.user_id == marco)).one()
    assert clock.stopped_at is not None and clock.stop_cause is ClockStopCause.POSITION_DONE

    # Open again, and now Lea is clocked: the desk is asked first, naming her (check 28).
    current = _current(client, betrieb, order)
    _ok(client.post(f"/v1/technician/positions/{_position(order)['id']}/reopen",
                    headers=headers(betrieb, AccessRole.TECHNICIAN, user_id=marco, if_match=current["version"])))
    _clock(db_session, order, lea, _ago(minutes=30), None)
    refused = _done_for(client, betrieb, order, marco)
    assert refused.status_code == 409 and _reason(refused) == "service_order_position_colleague_clocked"
    assert [p["userId"] for p in refused.json()["error"]["details"]["people"]] == [str(lea)]
    _ok(_done_for(client, betrieb, order, marco, confirm=True))


def test_open_again_clears_who_recorded_it(client, db_session, betrieb, order):
    marco = _technician(client, betrieb)
    _ok(_done_for(client, betrieb, order, marco))
    current = _current(client, betrieb, order)
    _ok(client.post(f"/v1/technician/positions/{_position(order)['id']}/reopen",
                    headers=headers(betrieb, AccessRole.TECHNICIAN, user_id=marco, if_match=current["version"])))
    position = _position(_current(client, betrieb, order))
    assert position["state"] == "open"
    assert (position["doneRecordedByLabel"], position["doneReason"], position["doneBy"]) == (None, None, None)


def test_check_50_refused_while_the_vin_is_missing(client, db_session, betrieb):
    """Ruling 185 holds: nothing is marked done while the VIN is missing."""

    from tests.aftersales.test_kan862_order_without_vin import _accepted_and_here

    order = _accepted_and_here(client, db_session, betrieb)
    marco = _technician(client, betrieb)
    position_id = order["jobs"][0]["positions"][0]["id"]

    refused = client.post(f"/v1/service-orders/{order['id']}/positions/{position_id}/done-for",
                          json={"userId": str(marco), "reason": "Vergessen"},
                          headers=headers(betrieb, if_match=order["version"]))

    assert refused.status_code == 409 and _reason(refused) == "service_order_vin_missing"
    assert _current(client, betrieb, order)["jobs"][0]["positions"][0]["state"] == "open"


def test_check_50_needs_a_reason_and_a_person_of_the_betrieb(client, db_session, betrieb, order):
    marco = _technician(client, betrieb)
    assert _done_for(client, betrieb, order, marco, reason="").status_code == 422
    blank = _done_for(client, betrieb, order, marco, reason="   ")
    assert blank.status_code == 422 and _reason(blank) == "service_order_position_reason_required"
    stranger = _done_for(client, betrieb, order, uuid.uuid4())
    assert stranger.status_code == 422 and _reason(stranger) == "service_order_technician_not_acting"


def test_check_50_a_technician_cannot_do_it_and_a_frozen_order_refuses(client, db_session, betrieb, order):
    marco = _technician(client, betrieb)
    current = _current(client, betrieb, order)
    as_technician = _done_for(client, betrieb, order, marco,
                              request_headers=headers(betrieb, AccessRole.TECHNICIAN, user_id=marco,
                                                      if_match=current["version"]))
    assert as_technician.status_code == 403

    db_session.execute(update(ServiceOrder).where(ServiceOrder.id == uuid.UUID(order["id"]))
                       .values(state=ServiceOrderState.CANCELLED))
    db_session.commit()
    frozen = _done_for(client, betrieb, order, marco)
    assert frozen.status_code == 409 and _reason(frozen) == "service_order_frozen"


def test_the_database_keeps_who_recorded_it_with_the_reason():
    """`ck_service_order_position_done_for`: all three or none, and only on a done position."""

    constraint = next(
        c for c in ServiceOrderPosition.__table__.constraints if c.name == "ck_service_order_position_done_for"
    )
    sql = str(constraint.sqltext)
    assert "state = 'done'" in sql and "length(trim(done_reason)) > 0" in sql


# --- check 51: worked time added at the desk ---------------------------------------------------------


def test_check_51_the_desk_adds_worked_time_for_him_and_it_shows_who_recorded_it(client, db_session, betrieb, order):
    marco = _technician(client, betrieb)

    clock = _ok(_add(client, betrieb, order, marco, at(9), at(10, 30)), 201)

    assert clock["userId"] == str(marco) and clock["userLabel"] == "Marco Mechaniker"
    assert clock["stopCause"] == "added_at_desk" and clock["clockedMinutes"] in ("90", "90.0", "90.00")
    assert clock["recordedByLabel"] and clock["recordedReason"] == "Hat vergessen zu stempeln"
    assert clock["recordedAt"] is not None
    listed = _ok(client.get(f"/v1/service-orders/{order['id']}/clocks", headers=headers(betrieb)))
    assert [c["id"] for c in listed] == [clock["id"]]
    history = db_session.scalars(
        select(AuditLog).where(AuditLog.entity_id == uuid.UUID(order["id"]), AuditLog.action == "service_order_clock_added")
    ).one()
    assert history.after["reason"] == "Hat vergessen zu stempeln"


def test_check_51_he_is_told(client, db_session, betrieb, order):
    marco = _technician(client, betrieb)
    _ok(_add(client, betrieb, order, marco, at(9), at(10)), 201)
    (fact,) = _facts(db_session, "aftersales.service_order_clock.added")

    handle_service_order_clock_added_message(db_session, fact)
    db_session.commit()

    (row,) = _told(db_session, order["id"])
    assert row.user_id == marco and row.event_code == "assignment.workshop_clock_added"
    assert row.params["positionText"] == "Bremsen" and row.params["recordedBy"]


def test_check_51_it_never_overlaps_another_clock_of_his(client, db_session, betrieb, order):
    marco, lea = _technician(client, betrieb), _technician(client, betrieb, "Lea")
    _clock(db_session, order, marco, at(9), at(11))

    refused = _add(client, betrieb, order, marco, at(10), at(12))
    assert refused.status_code == 409 and _reason(refused) == "service_order_clock_overlap"
    # Another person's clock at the same time is no overlap.
    _ok(_add(client, betrieb, order, lea, at(10), at(12)), 201)
    # His running clock overlaps everything after its start.
    _clock(db_session, order, marco, at(14), None)
    running = _add(client, betrieb, order, marco, at(14, 30), at(15))
    assert running.status_code == 409 and _reason(running) == "service_order_clock_overlap"


def test_check_51_the_refusals_of_a_correction_hold(client, db_session, betrieb, order):
    marco = _technician(client, betrieb)
    future = _add(client, betrieb, order, marco, at(15), at(17))
    assert future.status_code == 422 and _reason(future) == "service_order_clock_in_future"
    backwards = _add(client, betrieb, order, marco, at(10), at(9))
    assert backwards.status_code == 422 and _reason(backwards) == "service_order_clock_end_before_start"
    before = _add(client, betrieb, order, marco, at(5, days=-1), at(7, days=-1))
    assert before.status_code == 409 and _reason(before) == "service_order_clock_outside_stay"
    assert _add(client, betrieb, order, marco, at(9), at(10), reason=None).status_code == 422  # required
    no_reason = _add(client, betrieb, order, marco, at(9), at(10), reason="   ")
    assert no_reason.status_code == 422 and _reason(no_reason) == "service_order_clock_added_reason_required"
    stranger = _add(client, betrieb, order, uuid.uuid4(), at(9), at(10))
    assert stranger.status_code == 422 and _reason(stranger) == "service_order_technician_not_acting"
    assert db_session.scalars(select(ServiceOrderClock)).all() == []


def test_check_51_a_technician_cannot_add_time_and_another_betriebs_order_is_404(client, db_session, betrieb, order):
    marco = _technician(client, betrieb)
    as_technician = _add(client, betrieb, order, marco, at(9), at(10),
                         request_headers=headers(betrieb, AccessRole.TECHNICIAN, user_id=marco))
    assert as_technician.status_code == 403
    other = make_betrieb(client, db_session)
    elsewhere = _add(client, betrieb, order, marco, at(9), at(10), request_headers=headers(other))
    assert elsewhere.status_code == 404


def test_check_51_the_choice_of_the_time_to_bill_opens_again(client, db_session, betrieb, order):
    marco = _technician(client, betrieb)
    _clock(db_session, order, marco, at(8), at(9))
    current = _current(client, betrieb, order)
    position_id = _position(order)["id"]
    _ok(client.put(f"/v1/service-orders/{order['id']}/positions/{position_id}/time-to-bill",
                   json={"choice": "counted"}, headers=headers(betrieb, if_match=current["version"])))
    assert _position(_current(client, betrieb, order))["timeToBillMinutes"] is not None

    _ok(_add(client, betrieb, order, marco, at(10), at(11)), 201)

    assert _position(_current(client, betrieb, order))["timeToBillMinutes"] is None


def test_the_database_holds_who_recorded_an_added_clock():
    """`ck_service_order_clock_recorded`: exactly the clocks stopped as `added_at_desk` carry it."""

    constraint = next(c for c in ServiceOrderClock.__table__.constraints if c.name == "ck_service_order_clock_recorded")
    assert "added_at_desk" in str(constraint.sqltext)


def test_check_51_an_added_clock_keeps_the_clocks_invariants(client, db_session, betrieb, order):
    """ADR-318: not on a job that is not accepted (as no clock starts there), not on a stopped job,
    not on a frozen order, and its end not after the car left."""

    from app.aftersales.models.service_order import JobAnswerState, ServiceOrderJob

    marco = _technician(client, betrieb)
    job_id = uuid.UUID(order["jobs"][0]["id"])
    db_session.execute(update(ServiceOrderJob).where(ServiceOrderJob.id == job_id)
                       .values(answer_state=JobAnswerState.WAITING))
    db_session.commit()
    waiting = _add(client, betrieb, order, marco, at(9), at(10))
    assert waiting.status_code == 409 and _reason(waiting) == "service_order_clock_job_not_accepted"

    db_session.execute(update(ServiceOrderJob).where(ServiceOrderJob.id == job_id)
                       .values(answer_state=JobAnswerState.ACCEPTED))
    db_session.execute(update(ServiceStay).where(ServiceStay.tenant_id == betrieb.id).values(departed_at=at(12), departure_kind="handover"))
    db_session.commit()
    after_leaving = _add(client, betrieb, order, marco, at(11), at(13))
    assert after_leaving.status_code == 409 and _reason(after_leaving) == "service_order_clock_outside_stay"
    _ok(_add(client, betrieb, order, marco, at(10), at(11, 30)), 201)  # within the stay

    db_session.execute(update(ServiceOrderJob).where(ServiceOrderJob.id == job_id)
                       .values(stopped_at=at(12), stopped_by=marco, hours_billed=True))
    db_session.commit()
    stopped = _add(client, betrieb, order, marco, at(8), at(9))
    assert stopped.status_code == 409 and _reason(stopped) == "service_order_job_stopped"

    db_session.execute(update(ServiceOrder).where(ServiceOrder.id == uuid.UUID(order["id"]))
                       .values(state=ServiceOrderState.CANCELLED))
    db_session.commit()
    frozen = _add(client, betrieb, order, marco, at(8), at(9))
    assert frozen.status_code == 409 and _reason(frozen) == "service_order_frozen"


def test_the_clocks_two_facts_share_one_payload_shape(client, db_session, betrieb, order):
    """ADR-202: `…service_order_clock.corrected` and `…added` carry the same keys."""

    marco = _technician(client, betrieb)
    added = _ok(_add(client, betrieb, order, marco, at(9), at(10)), 201)
    _ok(client.post(f"/v1/service-orders/{order['id']}/clocks/{added['id']}/corrections",
                    json={"expectedStartedAt": at(9).isoformat(), "expectedStoppedAt": at(10).isoformat(),
                          "startedAt": at(9).isoformat(), "stoppedAt": at(9, 45).isoformat(), "reason": "Pause"},
                    headers=headers(betrieb)), 201)
    (fact_added,) = _facts(db_session, "aftersales.service_order_clock.added")
    (fact_corrected,) = _facts(db_session, "aftersales.service_order_clock.corrected")
    assert set(fact_added.payload) == set(fact_corrected.payload)
    assert fact_added.payload["correctionId"] is None and fact_corrected.payload["recordedBy"] is None
    assert fact_corrected.payload["stoppedAt"] == fact_corrected.payload["newStoppedAt"]
