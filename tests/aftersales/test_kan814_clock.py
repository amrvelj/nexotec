"""KAN-814 (AS1-11) part 1: the technician's clock and «done» on a position —
build slice 1, sections 3.3 and 3.5; rulings 28, 46, 48; decisions 54, 56;
checks 25 to 29 and the clock parts of checks 6 to 9, end to end through the
real clock (no `work_guard` stub)."""

from __future__ import annotations

import datetime as dt
import threading
import typing
import uuid
from decimal import Decimal

import pytest
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.aftersales.models.service_clock import ClockStopCause, ServiceOrderClock
from app.aftersales.models.service_order import PositionState, ServiceOrder, ServiceOrderState
from app.aftersales.models.service_stay import ServiceOrderWorkshopStatus, WorkshopStatus
from app.aftersales.services import clocks
from app.core.auth import AccessRole
from app.core.base import utcnow
from app.planning.services import lists, resources
from app.platform.organisation.models.dealership import Location
from tests.aftersales.service_order_support import (
    add_job,
    add_position,
    headers,
    labour_by_time,
    make_betrieb,
    new_order,
)
from tests.identity_support import create_user
from tests.postgres_only import ROW_LOCKS
from tests.route_walk import api_routes


@pytest.fixture()
def betrieb(client, db_session):
    return make_betrieb(client, db_session)


def _technician(client, betrieb, first: str = "Marco", last: str = "Mechaniker") -> uuid.UUID:
    user = create_user(client, str(betrieb.id), firstName=first, lastName=last, role="technician",
                       accessRoles=["technician"], isDealerManager=False)
    return uuid.UUID(user["id"])


def _tech(betrieb, user_id: uuid.UUID, if_match: int | None = None) -> dict[str, str]:
    return headers(betrieb, AccessRole.TECHNICIAN, user_id=user_id, if_match=if_match)


def _reason(response) -> str:
    return response.json()["error"]["details"]["reason"]


def _ok(response, status: int = 200) -> dict:
    assert response.status_code == status, response.text
    return response.json()


def _order(client, db_session, betrieb, *, accept: bool = True, arrive: bool = True, positions: int = 1) -> dict:
    """An order with one job of `positions` labour positions by time and a text; accepted and
    with its car received unless said otherwise."""

    order = new_order(client, db_session, betrieb)
    order = add_job(client, betrieb, order)
    job_id = order["jobs"][0]["id"]
    for index in range(positions):
        order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "1.5", text=f"Arbeit {index}")),
                    201)
    order = _ok(add_position(client, betrieb, order, job_id, kind="text", text="Hinweis"), 201)
    if accept:
        order = _ok(client.post(f"/v1/service-orders/{order['id']}/answers",
                                json={"channel": "desk", "jobs": [{"jobId": job_id, "result": "accepted"}]},
                                headers=headers(betrieb, if_match=order["version"])), 201)
    if arrive:
        order = _ok(client.post(f"/v1/service-orders/{order['id']}/arrival", json={"mileage": 42_000},
                                headers=headers(betrieb, if_match=order["version"])), 201)
    return order


def _labour(order: dict) -> list[dict]:
    return [p for p in order["jobs"][0]["positions"] if p["kind"] == "labour_time"]


def _text(order: dict) -> dict:
    return next(p for p in order["jobs"][0]["positions"] if p["kind"] == "text")


def _start(client, betrieb, user_id, position_id):
    return client.post(f"/v1/technician/positions/{position_id}/clock", json={}, headers=_tech(betrieb, user_id))


def _read(client, betrieb, order: dict) -> dict:
    return _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))


def _status(db_session, order: dict) -> WorkshopStatus:
    db_session.expire_all()
    return db_session.scalar(
        select(ServiceOrderWorkshopStatus.status).where(ServiceOrderWorkshopStatus.service_order_id == uuid.UUID(order["id"]))
    )


def _set_state(db_session, order: dict, state: ServiceOrderState) -> None:
    db_session.execute(update(ServiceOrder).where(ServiceOrder.id == uuid.UUID(order["id"])).values(state=state))
    db_session.commit()


# --- check 26: a clock does not start before the car is here, on a job not accepted, … ------------


def test_check_26_no_clock_before_the_car_is_received(client, db_session, betrieb):
    tech = _technician(client, betrieb)
    order = _order(client, db_session, betrieb, arrive=False)
    response = _start(client, betrieb, tech, _labour(order)[0]["id"])
    assert response.status_code == 409
    assert _reason(response) == "service_order_clock_car_not_here"
    assert "has not been received" in response.json()["error"]["message"]


def test_check_26_no_clock_on_a_job_the_customer_has_not_accepted(client, db_session, betrieb):
    tech = _technician(client, betrieb)
    order = _order(client, db_session, betrieb, accept=False)
    response = _start(client, betrieb, tech, _labour(order)[0]["id"])
    assert response.status_code == 409
    assert _reason(response) == "service_order_clock_job_not_accepted"


@pytest.mark.parametrize("state", [ServiceOrderState.READY_FOR_BILLING, ServiceOrderState.CANCELLED])
def test_check_26_no_clock_on_a_frozen_order(client, db_session, betrieb, state):
    tech = _technician(client, betrieb)
    order = _order(client, db_session, betrieb)
    _set_state(db_session, order, state)
    response = _start(client, betrieb, tech, _labour(order)[0]["id"])
    assert response.status_code == 409
    assert _reason(response) == "service_order_frozen"


def test_check_26_no_clock_on_a_done_position_nor_on_a_text(client, db_session, betrieb):
    tech = _technician(client, betrieb)
    order = _order(client, db_session, betrieb)
    labour = _labour(order)[0]
    _ok(client.post(f"/v1/technician/positions/{labour['id']}/done", json={},
                    headers=_tech(betrieb, tech, if_match=order["version"])))
    response = _start(client, betrieb, tech, labour["id"])
    assert response.status_code == 409
    assert _reason(response) == "service_order_clock_position_done"
    text = _start(client, betrieb, tech, _text(order)["id"])
    assert text.status_code == 422
    assert _reason(text) == "service_order_position_not_labour"


def test_check_26_a_clock_starts_once_the_car_is_here_on_an_accepted_job(client, db_session, betrieb):
    tech = _technician(client, betrieb)
    order = _order(client, db_session, betrieb)
    started = _ok(_start(client, betrieb, tech, _labour(order)[0]["id"]), 201)
    assert started["clock"]["userLabel"] == "Marco Mechaniker"
    assert started["clock"]["stoppedAt"] is None
    assert started["stoppedClock"] is None
    assert started["job"]["myRunningClock"]["id"] == started["clock"]["id"]
    assert started["job"]["positions"][0]["clockedNow"][0]["label"] == "Marco Mechaniker"
    # A clock is its own record: the desk's open order does not go stale (the version stays).
    assert _read(client, betrieb, order)["version"] == order["version"]
    assert _status(db_session, order) is WorkshopStatus.IN_WORK


def test_another_business_position_is_not_found(client, db_session, betrieb):
    other = make_betrieb(client, db_session)
    order = _order(client, db_session, other)
    tech = _technician(client, betrieb)
    response = _start(client, betrieb, tech, _labour(order)[0]["id"])
    assert response.status_code == 404


# --- check 27: one running clock per person; a second start stops the first and names it ----------


def test_check_27_a_second_start_stops_the_first_at_the_same_instant_and_names_it(client, db_session, betrieb):
    tech = _technician(client, betrieb)
    first_order = _order(client, db_session, betrieb)
    second_order = _order(client, db_session, betrieb)
    first = _ok(_start(client, betrieb, tech, _labour(first_order)[0]["id"]), 201)
    second = _ok(_start(client, betrieb, tech, _labour(second_order)[0]["id"]), 201)

    stopped = second["stoppedClock"]
    assert stopped["id"] == first["clock"]["id"]
    assert stopped["orderNumber"] == first_order["orderNumber"]
    assert stopped["jobName"] == first_order["jobs"][0]["name"]
    assert stopped["positionText"] == "Arbeit 0"
    assert stopped["stopCause"] == ClockStopCause.NEXT_START.value
    assert stopped["stoppedAt"] == second["clock"]["startedAt"]
    # The first order is no longer in work; the second is.
    assert _status(db_session, first_order) is WorkshopStatus.CAR_HERE
    assert _status(db_session, second_order) is WorkshopStatus.IN_WORK


def test_check_27_starting_again_on_the_same_position_changes_nothing(client, db_session, betrieb):
    tech = _technician(client, betrieb)
    order = _order(client, db_session, betrieb)
    first = _ok(_start(client, betrieb, tech, _labour(order)[0]["id"]), 201)
    again = _ok(_start(client, betrieb, tech, _labour(order)[0]["id"]), 201)
    assert again["clock"]["id"] == first["clock"]["id"]
    assert again["stoppedClock"] is None
    assert len(list(db_session.scalars(select(ServiceOrderClock).where(ServiceOrderClock.user_id == tech)))) == 1


def test_check_27_the_database_refuses_a_second_running_clock_of_one_person(client, db_session, betrieb):
    tech = _technician(client, betrieb)
    order = _order(client, db_session, betrieb, positions=2)
    started = _ok(_start(client, betrieb, tech, _labour(order)[0]["id"]), 201)
    clock = db_session.get(ServiceOrderClock, uuid.UUID(started["clock"]["id"]))
    db_session.add(ServiceOrderClock(
        tenant_id=betrieb.id, service_order_id=clock.service_order_id, job_id=clock.job_id,
        position_id=uuid.UUID(_labour(order)[1]["id"]), user_id=tech, user_label="Marco Mechaniker",
        user_label_refreshed_at=utcnow(), started_at=utcnow(),
    ))
    # The same partial unique index, worded by each database: Postgres names the index; SQLite
    # (the fast lane, never verification — ADR-011) names its columns (KAN-879).
    with pytest.raises(
        IntegrityError,
        match=r"uq_service_order_clock_running_person"
        r"|UNIQUE constraint failed: service_order_clock\.tenant_id, service_order_clock\.user_id",
    ):
        db_session.flush()
    db_session.rollback()


def test_two_people_work_on_one_position_and_each_stops_his_own(client, db_session, betrieb):
    marco = _technician(client, betrieb)
    lea = _technician(client, betrieb, "Lea", "Meier")
    order = _order(client, db_session, betrieb)
    position = _labour(order)[0]["id"]
    mine = _ok(_start(client, betrieb, marco, position), 201)["clock"]
    _ok(_start(client, betrieb, lea, position), 201)
    # Lea cannot stop Marco's clock: another person's clock is not found.
    assert client.post(f"/v1/technician/clocks/{mine['id']}/stop", json={}, headers=_tech(betrieb, lea)).status_code == 404
    stopped = _ok(client.post(f"/v1/technician/clocks/{mine['id']}/stop", json={}, headers=_tech(betrieb, marco)))
    assert stopped["clock"]["stopCause"] == ClockStopCause.BY_PERSON.value
    assert [p["label"] for p in stopped["job"]["positions"][0]["clockedNow"]] == ["Lea Meier"]
    again = client.post(f"/v1/technician/clocks/{mine['id']}/stop", json={}, headers=_tech(betrieb, marco))
    assert again.status_code == 409
    assert _reason(again) == "service_order_clock_not_running"
    assert _status(db_session, order) is WorkshopStatus.IN_WORK


# --- check 28: «done» ends every clock on the position; with a colleague clocked it asks first -----


def test_check_28_done_ends_his_own_clock_and_records_who_and_when(client, db_session, betrieb):
    tech = _technician(client, betrieb)
    order = _order(client, db_session, betrieb)
    position = _labour(order)[0]["id"]
    _ok(_start(client, betrieb, tech, position), 201)
    done = _ok(client.post(f"/v1/technician/positions/{position}/done", json={},
                           headers=_tech(betrieb, tech, if_match=order["version"])))
    assert done["colleaguesEnded"] == []
    row = done["job"]["positions"][0]
    assert row["state"] == PositionState.DONE.value
    assert row["doneByLabel"] == "Marco Mechaniker"
    assert row["clockedNow"] == []
    assert done["job"]["myClocks"][0]["stopCause"] == ClockStopCause.POSITION_DONE.value
    assert done["job"]["myRunningClock"] is None
    # «Done» changes a position: the order's version moves once and the history keeps it.
    assert done["job"]["orderVersion"] == order["version"] + 1
    history = _ok(client.get(f"/v1/service-orders/{order['id']}/history", headers=headers(betrieb)))
    assert any(entry["action"] == "service_order_position_done" for entry in history["items"])


def test_check_28_with_a_colleague_clocked_done_asks_first_and_names_him(client, db_session, betrieb):
    marco = _technician(client, betrieb)
    lea = _technician(client, betrieb, "Lea", "Meier")
    order = _order(client, db_session, betrieb)
    position = _labour(order)[0]["id"]
    _ok(_start(client, betrieb, lea, position), 201)
    asked = client.post(f"/v1/technician/positions/{position}/done", json={},
                        headers=_tech(betrieb, marco, if_match=order["version"]))
    assert asked.status_code == 409
    assert _reason(asked) == "service_order_position_colleague_clocked"
    assert asked.json()["error"]["details"]["people"] == [{"userId": str(lea), "label": "Lea Meier"}]
    assert "Lea Meier" in asked.json()["error"]["message"]

    done = _ok(client.post(f"/v1/technician/positions/{position}/done", json={"confirmWhileClocked": True},
                           headers=_tech(betrieb, marco, if_match=order["version"])))
    assert [c["label"] for c in done["colleaguesEnded"]] == ["Lea Meier"]
    db_session.expire_all()
    lea_clock = db_session.scalar(select(ServiceOrderClock).where(ServiceOrderClock.user_id == lea))
    assert lea_clock.stop_cause is ClockStopCause.POSITION_DONE
    assert lea_clock.stopped_by == marco


def test_done_takes_the_order_version_and_refuses_a_stale_one(client, db_session, betrieb):
    tech = _technician(client, betrieb)
    order = _order(client, db_session, betrieb)
    position = _labour(order)[0]["id"]
    stale = client.post(f"/v1/technician/positions/{position}/done", json={},
                        headers=_tech(betrieb, tech, if_match=order["version"] - 1))
    assert stale.status_code == 409
    missing = client.post(f"/v1/technician/positions/{position}/done", json={}, headers=_tech(betrieb, tech))
    assert missing.status_code == 400


def test_a_done_position_is_not_changed_or_deleted_at_the_desk(client, db_session, betrieb):
    tech = _technician(client, betrieb)
    order = _order(client, db_session, betrieb)
    position = _labour(order)[0]["id"]
    _ok(client.post(f"/v1/technician/positions/{position}/done", json={},
                    headers=_tech(betrieb, tech, if_match=order["version"])))
    order = _read(client, betrieb, order)
    change = client.patch(f"/v1/service-orders/{order['id']}/positions/{position}", json={"text": "Neu"},
                          headers=headers(betrieb, if_match=order["version"]))
    assert change.status_code == 409
    assert _reason(change) == "service_order_position_done"
    delete = client.delete(f"/v1/service-orders/{order['id']}/positions/{position}",
                           headers=headers(betrieb, if_match=order["version"]))
    assert delete.status_code == 409
    assert _reason(delete) == "service_order_position_done"


def test_all_labour_done_is_work_done(client, db_session, betrieb):
    tech = _technician(client, betrieb)
    order = _order(client, db_session, betrieb)
    position = _labour(order)[0]["id"]
    _ok(_start(client, betrieb, tech, position), 201)
    assert _status(db_session, order) is WorkshopStatus.IN_WORK
    done = _ok(client.post(f"/v1/technician/positions/{position}/done", json={},
                           headers=_tech(betrieb, tech, if_match=order["version"])))
    assert done["job"]["positions"][0]["state"] == "done"
    # No position needs the check (decision 50): all work done is «checked».
    assert _status(db_session, order) is WorkshopStatus.CHECKED


# --- check 29: a done position can be opened again until the order is ready for billing ----------


def test_check_29_open_again_until_ready_for_billing(client, db_session, betrieb):
    tech = _technician(client, betrieb)
    order = _order(client, db_session, betrieb)
    position = _labour(order)[0]["id"]
    done = _ok(client.post(f"/v1/technician/positions/{position}/done", json={},
                           headers=_tech(betrieb, tech, if_match=order["version"])))
    reopened = _ok(client.post(f"/v1/technician/positions/{position}/reopen", json={},
                               headers=_tech(betrieb, tech, if_match=done["job"]["orderVersion"])))
    assert reopened["positions"][0]["state"] == "open"
    assert reopened["positions"][0]["doneAt"] is None
    not_done = client.post(f"/v1/technician/positions/{position}/reopen", json={},
                           headers=_tech(betrieb, tech, if_match=reopened["orderVersion"]))
    assert not_done.status_code == 409
    assert _reason(not_done) == "service_order_position_not_done"

    done = _ok(client.post(f"/v1/technician/positions/{position}/done", json={},
                           headers=_tech(betrieb, tech, if_match=reopened["orderVersion"])))
    _set_state(db_session, order, ServiceOrderState.READY_FOR_BILLING)
    frozen = client.post(f"/v1/technician/positions/{position}/reopen", json={},
                         headers=_tech(betrieb, tech, if_match=done["job"]["orderVersion"]))
    assert frozen.status_code == 409
    assert _reason(frozen) == "service_order_frozen"


# --- checks 6 to 9, the clock parts, end to end ----------------------------------------------------


def test_check_6_changing_an_accepted_job_while_a_clock_runs_asks_first_and_names_him(client, db_session, betrieb):
    tech = _technician(client, betrieb)
    order = _order(client, db_session, betrieb)
    _ok(_start(client, betrieb, tech, _labour(order)[0]["id"]), 201)
    job_id = order["jobs"][0]["id"]
    order = _read(client, betrieb, order)
    asked = add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "2.0"))
    assert asked.status_code == 409
    assert _reason(asked) == "service_order_job_clocked_confirm"
    assert asked.json()["error"]["details"]["people"] == [{"userId": str(tech), "label": "Marco Mechaniker"}]
    changed = _ok(add_position(client, betrieb, order, job_id, confirmWhileClocked=True,
                               **labour_by_time(betrieb, "2.0")), 201)
    # The amount moved: the job waits for the answer while work runs — «Arbeit ohne Antwort».
    assert changed["jobs"][0]["answerState"] == "waiting"
    assert changed["jobs"][0]["workWithoutAnswer"] is True


def test_check_7_a_job_with_clocked_time_cannot_be_deleted_but_can_be_declined(client, db_session, betrieb):
    tech = _technician(client, betrieb)
    order = _order(client, db_session, betrieb)
    started = _ok(_start(client, betrieb, tech, _labour(order)[0]["id"]), 201)
    _ok(client.post(f"/v1/technician/clocks/{started['clock']['id']}/stop", json={}, headers=_tech(betrieb, tech)))
    order = _read(client, betrieb, order)
    job_id = order["jobs"][0]["id"]
    assert order["jobs"][0]["timeClocked"] is True
    # An accepted job is never deleted; one that waits again (its amount moved) is — unless
    # time was clocked on it (decision 64).
    order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "2.0")), 201)
    assert order["jobs"][0]["answerState"] == "waiting"
    deleted = client.delete(f"/v1/service-orders/{order['id']}/jobs/{job_id}",
                            headers=headers(betrieb, if_match=order["version"]))
    assert deleted.status_code == 409
    assert _reason(deleted) == "service_order_job_time_clocked"
    position = client.delete(f"/v1/service-orders/{order['id']}/positions/{started['clock']['positionId']}",
                             headers=headers(betrieb, if_match=order["version"]))
    assert position.status_code == 409
    assert _reason(position) == "service_order_position_time_clocked"
    declined = _ok(client.post(f"/v1/service-orders/{order['id']}/answers",
                               json={"channel": "phone",
                                     "jobs": [{"jobId": job_id, "result": "declined", "note": "Nein",
                                               "hoursBilled": False}]},
                               headers=headers(betrieb, if_match=order["version"])), 201)
    assert declined["jobs"][0]["answerState"] == "declined"


def test_check_8_declining_a_job_with_clocked_time_stops_its_clocks_and_it_is_never_clocked_again(
    client, db_session, betrieb
):
    tech = _technician(client, betrieb)
    order = _order(client, db_session, betrieb)
    position = _labour(order)[0]["id"]
    _ok(_start(client, betrieb, tech, position), 201)
    order = _read(client, betrieb, order)
    job_id = order["jobs"][0]["id"]
    asked = client.post(f"/v1/service-orders/{order['id']}/answers",
                        json={"channel": "phone", "jobs": [{"jobId": job_id, "result": "declined", "note": "Stopp"}]},
                        headers=headers(betrieb, if_match=order["version"]))
    assert asked.status_code == 422
    assert _reason(asked) == "service_order_answer_hours_billed_required"
    _ok(client.post(f"/v1/service-orders/{order['id']}/answers",
                    json={"channel": "phone",
                          "jobs": [{"jobId": job_id, "result": "declined", "note": "Stopp", "hoursBilled": True}]},
                    headers=headers(betrieb, if_match=order["version"])), 201)
    db_session.expire_all()
    clock = db_session.scalar(select(ServiceOrderClock).where(ServiceOrderClock.user_id == tech))
    assert clock.stop_cause is ClockStopCause.JOB_STOPPED
    assert clock.stopped_by == betrieb.user_id
    # The fact names him, so platform tells him (KAN-861).
    from app.core.outbox_model import OutboxMessage

    fact = db_session.scalar(select(OutboxMessage).where(OutboxMessage.event_type == "aftersales.service_order_job.stopped"))
    assert fact.payload["people"] == [str(tech)]
    again = _start(client, betrieb, tech, position)
    assert again.status_code == 409
    assert _reason(again) == "service_order_job_stopped"


def test_check_9_an_order_with_a_clock_that_has_run_cannot_be_cancelled(client, db_session, betrieb):
    tech = _technician(client, betrieb)
    order = _order(client, db_session, betrieb)
    started = _ok(_start(client, betrieb, tech, _labour(order)[0]["id"]), 201)
    _ok(client.post(f"/v1/technician/clocks/{started['clock']['id']}/stop", json={}, headers=_tech(betrieb, tech)))
    order = _read(client, betrieb, order)
    cancel = client.post(f"/v1/service-orders/{order['id']}/cancel", json={"reason": "Kunde will nicht"},
                         headers=headers(betrieb, if_match=order["version"]))
    assert cancel.status_code == 409
    assert _reason(cancel) == "service_order_clock_has_run"


# --- counted time (ruling 46) ----------------------------------------------------------------------


def _planner_person(db_session, betrieb, user_id: uuid.UUID, factor: str | None) -> uuid.UUID:
    technician_type = lists.create_entry(
        db_session, lists.TECHNICIAN_TYPES, dealership_id=betrieb.id, actor_id=None,
        name=f"Typ {uuid.uuid4().hex[:6]}", counted_time_factor=Decimal(factor) if factor else None,
    )
    location_id = db_session.scalar(select(Location.id).where(Location.tenant_id == betrieb.id))
    resources.create_person(db_session, dealership_id=betrieb.id, actor_id=None, user_id=user_id,
                            location_id=location_id, technician_type_id=technician_type.id)
    db_session.commit()
    return technician_type.id


def _clock_of(db_session, clock_id: str) -> ServiceOrderClock:
    db_session.expire_all()
    clock = db_session.get(ServiceOrderClock, uuid.UUID(clock_id))
    assert clock is not None
    return clock


def test_counted_time_is_clocked_time_times_his_technician_types_factor_as_it_stood(client, db_session, betrieb):
    tech = _technician(client, betrieb)
    type_id = _planner_person(db_session, betrieb, tech, "1.20")
    order = _order(client, db_session, betrieb)
    clock = _clock_of(db_session, _ok(_start(client, betrieb, tech, _labour(order)[0]["id"]), 201)["clock"]["id"])
    assert clock.counted_time_factor == Decimal("1.20")
    db_session.expunge(clock)  # worked out on a copy: the row itself is never edited here
    clock.stopped_at = clock.started_at + dt.timedelta(minutes=50)
    assert clocks.clocked_minutes(clock) == Decimal("50.00")
    assert clocks.counted_minutes(clock) == Decimal("60.00")
    # A later change of the type never rewrites a clock that ran.
    entry = lists.get_entry_or_404(db_session, lists.TECHNICIAN_TYPES, dealership_id=betrieb.id, entry_id=type_id)
    entry.counted_time_factor = Decimal("2.00")
    db_session.commit()
    assert _clock_of(db_session, str(clock.id)).counted_time_factor == Decimal("1.20")


@pytest.mark.parametrize("planner_person", [False, True])
def test_without_a_factor_counted_time_is_clocked_time(client, db_session, betrieb, planner_person):
    tech = _technician(client, betrieb)
    if planner_person:
        _planner_person(db_session, betrieb, tech, None)
    order = _order(client, db_session, betrieb)
    clock = _clock_of(db_session, _ok(_start(client, betrieb, tech, _labour(order)[0]["id"]), 201)["clock"]["id"])
    assert clock.counted_time_factor is None
    db_session.expunge(clock)
    clock.stopped_at = clock.started_at + dt.timedelta(minutes=37)
    assert clocks.counted_minutes(clock) == clocks.clocked_minutes(clock) == Decimal("37.00")


# --- who may: ruling 180; the module switch; check 25 ----------------------------------------------


def test_only_the_technician_and_the_manager_clock_and_the_technician_reads_no_order(client, db_session, betrieb):
    tech = _technician(client, betrieb)
    order = _order(client, db_session, betrieb)
    position = _labour(order)[0]["id"]
    desk = client.post(f"/v1/technician/positions/{position}/clock", json={}, headers=headers(betrieb))
    assert desk.status_code == 403
    assert client.get(f"/v1/service-orders/{order['id']}", headers=_tech(betrieb, tech)).status_code == 403
    assert client.get("/v1/service-orders", headers=_tech(betrieb, tech)).status_code == 403
    manager = client.post(f"/v1/technician/positions/{position}/clock", json={},
                          headers=headers(betrieb, manager=True))
    assert manager.status_code == 201, manager.text


def test_a_business_without_the_module_gets_not_found(client, db_session):
    betrieb = make_betrieb(client, db_session, module=False)
    tech = _technician(client, betrieb)
    response = client.get(f"/v1/technician/jobs/{uuid.uuid4()}", headers=_tech(betrieb, tech))
    assert response.status_code == 404


_MONEY_WORDS = ("price", "amount", "net", "gross", "vat", "rate", "total", "cost", "rounding", "chf", "money")


def _models_in(annotation: typing.Any) -> typing.Iterator[type[BaseModel]]:
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        yield annotation
        return
    for argument in typing.get_args(annotation):
        yield from _models_in(argument)


def _money_fields(model: type[BaseModel], seen: set[type] | None = None, path: str = "") -> list[str]:
    seen = seen if seen is not None else set()
    if model in seen:
        return []
    seen.add(model)
    found = []
    for name, field in model.model_fields.items():
        words = name.lower()
        if any(word in words.split("_") or words.startswith(word) or words.endswith(word) for word in _MONEY_WORDS):
            found.append(f"{path}{model.__name__}.{name}")
        if field.annotation is not None and "Decimal" in repr(field.annotation) and name not in _TIME_FIELDS:
            found.append(f"{path}{model.__name__}.{name} (a Decimal that is not a time)")
        for nested in _models_in(field.annotation):
            found += _money_fields(nested, seen, f"{path}{model.__name__}.{name} → ")
    return found


# The Decimals a technician reads, each a time (never money).
_TIME_FIELDS = {"quantity", "work_units_per_hour", "hours", "clocked_minutes", "counted_minutes"}


def test_check_25_the_technicians_own_routes_carry_no_money():
    """Decision 7: no price on the technician's phone. Every route of the technician's own
    matrix row (`workshop_clock`, the phone's API) is walked, and its response model is
    searched field by field, nested ones too.

    What this does NOT prove: the rows the matrix gives to «Any role» (`read_roles=None` —
    stock items, offers, contracts, valuations, …) reach the technician too, and some carry
    money. Whether he keeps them is Anto's question in KAN-869; until it is answered, check
    25 holds for the phone's routes, not for every response the role can read."""

    from app.core.permissions import CAPABILITY_MATRIX
    from app.main import app

    # The rows that name the technician (the «Any role» rows are KAN-869's).
    named = {
        key
        for key, capability in CAPABILITY_MATRIX.items()
        if (capability.read_roles is not None and AccessRole.TECHNICIAN in capability.read_roles)
        or AccessRole.TECHNICIAN in capability.write_roles
    }
    assert named == {"workshop_clock"}
    walked = 0
    problems: list[str] = []
    for path, route in api_routes(app.routes):
        if not route.endpoint.__module__.startswith("app.aftersales.api.workshop"):
            continue
        walked += 1
        assert route.response_model is not None, path
        for model in _models_in(route.response_model):
            problems += [f"{path}: {field}" for field in _money_fields(model)]
    assert walked == 8  # KAN-814 part 3: «korrigieren» on the phone; part 4a: «my day» and the search
    assert not problems, problems


def test_check_25_the_money_search_finds_a_price_it_is_shown():
    """The search above proved red: it finds the desk's position, which carries prices."""

    from app.aftersales.schemas.service_order import ServiceOrderRead

    found = _money_fields(ServiceOrderRead)
    assert any("unit_price" in entry for entry in found)
    assert any("line_net" in entry for entry in found)


# --- concurrency (Postgres) --------------------------------------------------------------------------


@ROW_LOCKS
def test_two_people_starting_on_each_others_orders_at_once_both_finish(client, db_session, betrieb, engine):
    """P runs on X and starts on Y while Q runs on Y and starts on X: each start locks both
    orders in id order, so neither waits on the other forever."""

    from sqlalchemy.orm import sessionmaker

    p = _technician(client, betrieb)
    q = _technician(client, betrieb, "Lea", "Meier")
    x = _order(client, db_session, betrieb)
    y = _order(client, db_session, betrieb)
    _ok(_start(client, betrieb, p, _labour(x)[0]["id"]), 201)
    _ok(_start(client, betrieb, q, _labour(y)[0]["id"]), 201)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    errors: list[BaseException] = []
    barrier = threading.Barrier(2)

    def run(user_id: uuid.UUID, order: dict) -> None:
        session = factory()
        try:
            barrier.wait()
            clocks.start(session, tenant_id=betrieb.id, position_id=uuid.UUID(_labour(order)[0]["id"]), user_id=user_id)
        except BaseException as exc:  # noqa: BLE001 — collected and asserted below
            errors.append(exc)
            session.rollback()
        finally:
            session.close()

    threads = [threading.Thread(target=run, args=(p, y)), threading.Thread(target=run, args=(q, x))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert not errors, errors
    db_session.expire_all()
    running = {c.user_id: c.service_order_id for c in db_session.scalars(
        select(ServiceOrderClock).where(ServiceOrderClock.stopped_at.is_(None)))}
    assert running == {p: uuid.UUID(y["id"]), q: uuid.UUID(x["id"])}
    assert _status(db_session, x) is WorkshopStatus.IN_WORK
    assert _status(db_session, y) is WorkshopStatus.IN_WORK


def test_the_clock_names_his_label_and_the_nightly_refresh_follows_a_rename(client, db_session, betrieb):
    from app.aftersales.services.order_references import refresh_order_labels
    from app.platform.identity.models.user import User

    tech = _technician(client, betrieb)
    order = _order(client, db_session, betrieb)
    clock_id = _ok(_start(client, betrieb, tech, _labour(order)[0]["id"]), 201)["clock"]["id"]
    db_session.execute(update(User).where(User.id == tech).values(last_name="Meister"))
    db_session.commit()
    refresh_order_labels(db_session)
    assert _clock_of(db_session, clock_id).user_label == "Marco Meister"


# --- KAN-870: a job the customer stopped no longer holds the car from «Arbeit erledigt» --------


def test_kan870_a_stopped_jobs_open_labour_does_not_hold_back_work_done(client, db_session, betrieb):
    """Anto, 2026-11-29 (option A): the work on a job ended when the customer stopped it, so
    its open labour no longer counts; the order reaches «checked» once the other jobs are done."""

    tech = _technician(client, betrieb)
    order = new_order(client, db_session, betrieb)
    order = add_job(client, betrieb, order, name="Service")
    order = add_job(client, betrieb, order, name="Bremsen")
    kept, stopped = order["jobs"][0]["id"], order["jobs"][1]["id"]
    for job_id in (kept, stopped):
        order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "1.0")), 201)
    order = _ok(client.post(f"/v1/service-orders/{order['id']}/answers",
                            json={"channel": "desk", "jobs": [{"jobId": kept, "result": "accepted"},
                                                              {"jobId": stopped, "result": "accepted"}]},
                            headers=headers(betrieb, if_match=order["version"])), 201)
    order = _ok(client.post(f"/v1/service-orders/{order['id']}/arrival", json={"mileage": 42_000},
                            headers=headers(betrieb, if_match=order["version"])), 201)
    by_job = {job["id"]: job for job in order["jobs"]}
    kept_position = next(p["id"] for p in by_job[kept]["positions"] if p["kind"] == "labour_time")
    stopped_position = next(p["id"] for p in by_job[stopped]["positions"] if p["kind"] == "labour_time")

    # Work started on the job the customer then stops, hours billed: it stays accepted.
    _ok(_start(client, betrieb, tech, stopped_position), 201)
    order = _read(client, betrieb, order)
    order = _ok(client.post(f"/v1/service-orders/{order['id']}/answers",
                            json={"channel": "phone", "jobs": [{"jobId": stopped, "result": "declined",
                                                                "note": "Stopp", "hoursBilled": True}]},
                            headers=headers(betrieb, if_match=order["version"])), 201)
    assert {job["id"]: job["answerState"] for job in order["jobs"]}[stopped] == "accepted"

    _ok(client.post(f"/v1/technician/positions/{kept_position}/done", json={},
                    headers=_tech(betrieb, tech, if_match=order["version"])))
    # Only the stopped job's labour is still open: the work is done (no check needed → «checked»).
    assert _status(db_session, order) is WorkshopStatus.CHECKED
