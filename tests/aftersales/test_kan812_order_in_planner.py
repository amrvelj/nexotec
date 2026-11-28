"""KAN-812 (AS1-09): the order in the planner — build slice 1, sections 3.8 and
3.9; decisions 12, 17, 18, 20, 323; ADR-047. Checks 10 (bookings), 19, 20,
21; drop-off and pick-up as one fact with their slots; work booked from the
order with its car; the releases; «Nicht erschienen»; the marks worked out,
never stored; the chips of D1; planning's facts reaching the order.

Times are Swiss wall-clock times on the planner's grid (O6 15 min, O7 30 min);
the planner books in the past too (Anto, 2026-11-25), which the no-show and
«started» cases use.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass

import pytest
from sqlalchemy import inspect, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.aftersales.models.order_planning import (
    ReleaseCause,
    ServiceOrderBooking,
    ServiceOrderBookingRelease,
    ServiceOrderNoShow,
)
from app.aftersales.models.service_order import ServiceOrder
from app.aftersales.services import appointment, booking_releases, planner_follow
from app.core.outbox_model import OutboxMessage
from app.core.relative_dates import session_zone
from app.planning import public as planning
from app.planning.services import resources as resource_service
from tests import planning_support
from tests import setup_checklist_support as s
from tests.aftersales.service_order_support import (
    Betrieb,
    add_job,
    add_position,
    headers,
    labour_by_time,
    make_betrieb,
    new_order,
)


@dataclass
class Planner:
    lift_1: uuid.UUID
    lift_2: uuid.UUID
    lea: uuid.UUID
    max: uuid.UUID


@pytest.fixture()
def betrieb(client, db_session) -> Betrieb:
    return make_betrieb(client, db_session)


@pytest.fixture()
def planner(client, db_session, betrieb) -> Planner:
    """Two lifts and two people without working hours (so nothing warns of them) at the
    order's location; the planner's grid and slot length set."""

    lea = s.manager(client, db_session, betrieb.id, isDealerManager=False, firstName="Lea", lastName="Meier")
    max_ = s.manager(client, db_session, betrieb.id, isDealerManager=False, firstName="Max", lastName="Muster")
    made = Planner(
        lift_1=resource_service.create_workplace(
            db_session, dealership_id=betrieb.id, actor_id=betrieb.user_id, name="Bühne 1", location_id=betrieb.location_id
        ).id,
        lift_2=resource_service.create_workplace(
            db_session, dealership_id=betrieb.id, actor_id=betrieb.user_id, name="Bühne 2", location_id=betrieb.location_id
        ).id,
        lea=resource_service.create_person(
            db_session, dealership_id=betrieb.id, actor_id=betrieb.user_id, user_id=uuid.UUID(lea["id"]),
            location_id=betrieb.location_id,
        ).id,
        max=resource_service.create_person(
            db_session, dealership_id=betrieb.id, actor_id=betrieb.user_id, user_id=uuid.UUID(max_["id"]),
            location_id=betrieb.location_id,
        ).id,
    )
    db_session.commit()
    planning_support.set_setting(db_session, betrieb.id, "planning.grid_minutes", 15)
    planning_support.set_setting(db_session, betrieb.id, "planning.slot_minutes", 30)
    return made


@pytest.fixture()
def session_factory(engine):
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def at(days: int, hour: int, minute: int = 0) -> str:
    """Swiss wall-clock time `days` from today, as the instant the API takes."""

    day = dt.datetime.now(session_zone()).date() + dt.timedelta(days=days)
    return dt.datetime.combine(day, dt.time(hour, minute), tzinfo=session_zone()).isoformat()


def _instant(value: str) -> dt.datetime:
    return dt.datetime.fromisoformat(value).astimezone(dt.UTC)


def _reason(response) -> str:
    return response.json()["error"]["details"]["reason"]


def _get(client, betrieb, order: dict) -> dict:
    return client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)).json()


def _set(client, betrieb, order: dict, kind: str, when: str, resources: list[uuid.UUID], confirmed=()):
    return client.put(
        f"/v1/service-orders/{order['id']}/appointment/{kind}",
        json={"at": when, "resourceIds": [str(r) for r in resources], "confirmedWarnings": list(confirmed)},
        headers=headers(betrieb, if_match=order["version"]),
    )


def _book(client, betrieb, order: dict, job_id: str, workplace, people, starts: str, ends: str, confirmed=()):
    return client.post(
        f"/v1/service-orders/{order['id']}/jobs/{job_id}/bookings",
        json={"workplaceId": str(workplace), "personIds": [str(p) for p in people], "startsAt": starts,
              "endsAt": ends, "confirmedWarnings": list(confirmed)},
        headers=headers(betrieb, if_match=order["version"]),
    )


def _ok(response, status: int = 200) -> dict:
    assert response.status_code == status, response.text
    return response.json()


def _job(order: dict, name: str | None = None) -> dict:
    return next(job for job in order["jobs"] if name is None or job["name"] == name)


def _planning_job(order: dict, job_id: str) -> dict:
    return next(job for job in order["planning"]["jobs"] if job["jobId"] == job_id)


def _bookings(db: Session, order: dict) -> list[planning.BookingRecord]:
    return planning.bookings_of_reference(
        db, dealership_id=_tenant(db, order), reference_id=uuid.UUID(order["id"]), include_released=True
    )


def _tenant(db: Session, order: dict) -> uuid.UUID:
    return db.scalar(select(ServiceOrder.tenant_id).where(ServiceOrder.id == uuid.UUID(order["id"])))


def _history_actions(client, betrieb, order: dict) -> list[dict]:
    return client.get(f"/v1/service-orders/{order['id']}/history", headers=headers(betrieb)).json()["items"]


def _with_job(client, db_session, betrieb) -> tuple[dict, dict]:
    order = new_order(client, db_session, betrieb)
    order = add_job(client, betrieb, order, "Service")
    return order, _job(order)


# --- criterion 2: drop-off and pick-up are one fact with their slots --------------------------------


def test_setting_drop_off_and_pick_up_reserves_slots_carrying_the_same_time(client, db_session, betrieb, planner):
    order = new_order(client, db_session, betrieb)
    order = _ok(_set(client, betrieb, order, "drop_off", at(1, 7, 30), [planner.max]))
    order = _ok(_set(client, betrieb, order, "pick_up", at(1, 17), [planner.max]))

    assert _instant(order["dropOffAt"]) == _instant(at(1, 7, 30))
    assert _instant(order["pickUpAt"]) == _instant(at(1, 17))
    drop, pick = order["planning"]["dropOff"], order["planning"]["pickUp"]
    assert drop["reserved"] and pick["reserved"]
    assert [r["label"] for r in drop["resources"]] == ["Max Muster"]
    slots = {r.id: r for r in _bookings(db_session, order)}
    assert slots[uuid.UUID(drop["bookingId"])].kind is planning.BookingKind.DROP_OFF
    assert slots[uuid.UUID(drop["bookingId"])].starts_at == _instant(at(1, 7, 30))
    assert slots[uuid.UUID(pick["bookingId"])].starts_at == _instant(at(1, 17))
    assert [e["action"] for e in _history_actions(client, betrieb, order)][-2:] == [
        "service_order_appointment_set",
        "service_order_appointment_set",
    ]


def test_check_19_moving_the_pick_up_moves_its_slot_and_marks_the_work_left_behind_it(
    client, db_session, betrieb, planner
):
    order, job = _with_job(client, db_session, betrieb)
    order = _ok(_set(client, betrieb, order, "pick_up", at(1, 17), [planner.max]))
    slot_id = order["planning"]["pickUp"]["bookingId"]
    order = _ok(_book(client, betrieb, order, job["id"], planner.lift_1, [planner.lea], at(1, 14), at(1, 16)), 201)
    assert _planning_job(order, job["id"])["bookings"][0]["replanCause"] is None

    order = _ok(_set(client, betrieb, order, "pick_up", at(1, 15), [planner.max]))

    assert order["planning"]["pickUp"]["bookingId"] == slot_id, "the same slot moved, no second one"
    assert _instant(order["pickUpAt"]) == _instant(at(1, 15))
    (slot,) = [r for r in _bookings(db_session, order) if str(r.id) == slot_id]
    assert slot.starts_at == _instant(at(1, 15))
    (work,) = _planning_job(order, job["id"])["bookings"]
    assert work["replanCause"] == "outside_drop_off_pick_up"
    assert order["planning"]["replanCount"] == 1
    assert order["planning"]["pickUpAtRisk"] is True


def test_work_outside_the_two_times_warns_when_booked_and_is_booked_once_confirmed(
    client, db_session, betrieb, planner
):
    order, job = _with_job(client, db_session, betrieb)
    order = _ok(_set(client, betrieb, order, "pick_up", at(1, 12), [planner.max]))

    refused = _book(client, betrieb, order, job["id"], planner.lift_1, [], at(1, 11), at(1, 13))

    assert refused.status_code == 422 and _reason(refused) == "planning_warnings_unconfirmed"
    warnings = refused.json()["error"]["details"]["warnings"]
    assert [w["code"] for w in warnings] == ["after_pick_up"]
    assert _get(client, betrieb, order)["version"] == order["version"], "a refusal leaves the order untouched"
    booked = _ok(_book(client, betrieb, order, job["id"], planner.lift_1, [], at(1, 11), at(1, 13), warnings), 201)
    assert len(_planning_job(booked, job["id"])["bookings"]) == 1


def test_the_drop_off_lies_before_the_pick_up(client, db_session, betrieb, planner):
    order = new_order(client, db_session, betrieb)
    order = _ok(_set(client, betrieb, order, "pick_up", at(1, 9), [planner.max]))

    refused = _set(client, betrieb, order, "drop_off", at(1, 10), [planner.max])

    assert refused.status_code == 422 and _reason(refused) == "service_order_appointment_order"
    assert not [r for r in _bookings(db_session, order) if r.kind is planning.BookingKind.DROP_OFF]


# --- criterion 1: work booked from the order, with its car ---------------------------------------


def test_work_is_booked_with_the_orders_car_and_shows_hours_sold_planned_and_people(
    client, db_session, betrieb, planner
):
    order, job = _with_job(client, db_session, betrieb)
    order = _ok(add_position(client, betrieb, order, job["id"], **labour_by_time(betrieb, "3.00")), 201)

    order = _ok(
        _book(client, betrieb, order, job["id"], planner.lift_1, [planner.lea, planner.max], at(1, 8), at(1, 10)), 201
    )

    row = _planning_job(order, job["id"])
    assert (row["hoursSold"], row["hoursPlanned"], row["people"]) == ("3.0000", "4.0000", 2)
    (booking,) = row["bookings"]
    assert {r["label"] for r in booking["resources"]} == {"Bühne 1", "Lea Meier", "Max Muster"}
    (record,) = _bookings(db_session, order)
    stored = db_session.get(ServiceOrder, uuid.UUID(order["id"]))
    assert record.vehicle is not None and record.vehicle.id == stored.vehicle_id, "decision 17: the order's car"
    assert record.job is not None and record.job.id == uuid.UUID(job["id"])
    assert record.reference is not None and record.reference.type == "aftersales.order"


def test_check_16_the_car_of_the_order_cannot_stand_at_two_workplaces_and_the_refusal_leaves_the_order(
    client, db_session, betrieb, planner
):
    order, job = _with_job(client, db_session, betrieb)
    order = _ok(_book(client, betrieb, order, job["id"], planner.lift_1, [], at(1, 8), at(1, 10)), 201)

    refused = _book(client, betrieb, order, job["id"], planner.lift_2, [], at(1, 9), at(1, 11))

    assert refused.status_code == 409 and _reason(refused) == "planning_car_at_another_workplace"
    assert _get(client, betrieb, order)["version"] == order["version"]
    assert len(db_session.scalars(select(ServiceOrderBooking)).all()) == 1


def test_a_declined_job_takes_no_new_work(client, db_session, betrieb, planner):
    order, job = _with_job(client, db_session, betrieb)
    order = _ok(client.post(
        f"/v1/service-orders/{order['id']}/answers",
        json={"channel": "desk", "jobs": [{"jobId": job["id"], "result": "declined", "note": "Zu teuer"}]},
        headers=headers(betrieb, if_match=order["version"]),
    ), 201)

    refused = _book(client, betrieb, order, job["id"], planner.lift_1, [], at(1, 8), at(1, 10))

    assert refused.status_code == 409 and _reason(refused) == "service_order_job_not_bookable"
    assert _planning_job(order, job["id"])["bookable"] is False


# --- ADR-047: planning first, then the order; the compensation ---------------------------------


def test_a_failed_order_write_releases_the_slot_it_had_booked(db_session, client, betrieb, planner, session_factory,
                                                              monkeypatch):
    order_dict = new_order(client, db_session, betrieb)
    order = db_session.get(ServiceOrder, uuid.UUID(order_dict["id"]))

    def broken(*args, **kwargs):
        raise RuntimeError("the order's write failed")

    monkeypatch.setattr(appointment, "record_order_change", broken)
    with pytest.raises(RuntimeError):
        appointment.set_time(
            db_session, order=order, kind=appointment.SlotKind.DROP_OFF, at=_instant(at(1, 8)),
            resource_ids=[planner.max], confirmed_warnings=[], actor_id=betrieb.user_id,
            session_factory=session_factory,
        )

    db_session.expire_all()
    (slot,) = _bookings(db_session, order_dict)
    assert slot.status is planning.BookingStatus.RELEASED, "the compensating release"
    assert db_session.get(ServiceOrder, order.id).drop_off_at is None


def test_a_failed_order_write_moves_a_moved_slot_back(db_session, client, betrieb, planner, session_factory,
                                                      monkeypatch):
    order_dict = new_order(client, db_session, betrieb)
    order_dict = _ok(_set(client, betrieb, order_dict, "drop_off", at(1, 8), [planner.max]))
    order = db_session.get(ServiceOrder, uuid.UUID(order_dict["id"]))

    monkeypatch.setattr(appointment, "record_order_change", lambda *a, **k: (_ for _ in ()).throw(RuntimeError()))
    with pytest.raises(RuntimeError):
        appointment.set_time(
            db_session, order=order, kind=appointment.SlotKind.DROP_OFF, at=_instant(at(1, 9)),
            resource_ids=[planner.max], confirmed_warnings=[], actor_id=betrieb.user_id,
            session_factory=session_factory,
        )

    db_session.expire_all()
    (slot,) = [r for r in _bookings(db_session, order_dict) if r.status is planning.BookingStatus.BOOKED]
    assert slot.starts_at == _instant(at(1, 8)), "moved back where it stood"
    assert db_session.get(ServiceOrder, order.id).drop_off_at == _instant(at(1, 8))


def _fail_once(monkeypatch, module, name: str) -> None:
    """The order's write fails on the first attempt only: the request is then retried as it was."""

    real = getattr(module, name)
    calls = {"n": 0}

    def flaky(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("the order's write failed")
        return real(*args, **kwargs)

    monkeypatch.setattr(module, name, flaky)


def test_a_retry_after_a_compensated_failure_books_the_slot_again(client, db_session, betrieb, planner, monkeypatch):
    order = new_order(client, db_session, betrieb)
    _fail_once(monkeypatch, appointment, "record_order_change")
    client_raising = type(client)(client.app, raise_server_exceptions=False)

    failed = client_raising.put(
        f"/v1/service-orders/{order['id']}/appointment/drop_off",
        json={"at": at(1, 8), "resourceIds": [str(planner.max)], "confirmedWarnings": []},
        headers=headers(betrieb, if_match=order["version"]),
    )
    assert failed.status_code == 500
    retried = _ok(_set(client, betrieb, order, "drop_off", at(1, 8), [planner.max]))

    assert retried["planning"]["dropOff"]["reserved"] is True, "the retry holds a slot, never a replayed release"
    booked = [r for r in _bookings(db_session, retried) if r.status is planning.BookingStatus.BOOKED]
    assert [str(r.id) for r in booked] == [retried["planning"]["dropOff"]["bookingId"]]
    assert booked[0].starts_at == _instant(at(1, 8))


def test_a_retry_after_a_compensated_move_moves_the_slot_again(client, db_session, betrieb, planner, monkeypatch):
    order = new_order(client, db_session, betrieb)
    order = _ok(_set(client, betrieb, order, "drop_off", at(1, 8), [planner.max]))
    _fail_once(monkeypatch, appointment, "record_order_change")
    client_raising = type(client)(client.app, raise_server_exceptions=False)

    failed = client_raising.put(
        f"/v1/service-orders/{order['id']}/appointment/drop_off",
        json={"at": at(1, 9), "resourceIds": [str(planner.max)], "confirmedWarnings": []},
        headers=headers(betrieb, if_match=order["version"]),
    )
    assert failed.status_code == 500
    retried = _ok(_set(client, betrieb, order, "drop_off", at(1, 9), [planner.max]))

    assert _instant(retried["dropOffAt"]) == _instant(at(1, 9)), "the new time, never the old one replayed"
    (slot,) = [r for r in _bookings(db_session, retried) if r.status is planning.BookingStatus.BOOKED]
    assert slot.starts_at == _instant(at(1, 9))


def test_a_retry_after_a_compensated_work_booking_books_the_work_again(
    client, db_session, betrieb, planner, monkeypatch
):
    from app.aftersales.services import order_work

    order, job = _with_job(client, db_session, betrieb)
    _fail_once(monkeypatch, order_work, "record_order_change")
    client_raising = type(client)(client.app, raise_server_exceptions=False)
    body = {"workplaceId": str(planner.lift_1), "personIds": [], "startsAt": at(1, 8), "endsAt": at(1, 10),
            "confirmedWarnings": []}

    failed = client_raising.post(f"/v1/service-orders/{order['id']}/jobs/{job['id']}/bookings", json=body,
                                 headers=headers(betrieb, if_match=order["version"]))
    assert failed.status_code == 500
    retried = _ok(_book(client, betrieb, order, job["id"], planner.lift_1, [], at(1, 8), at(1, 10)), 201)

    statuses = {b["bookingId"]: b["status"] for b in _planning_job(retried, job["id"])["bookings"]}
    assert "booked" in statuses.values(), "the retry books the work, never a replayed release"
    assert [r.status for r in _bookings(db_session, retried)].count(planning.BookingStatus.BOOKED) == 1


# --- criterion 3: release on decline, delete and cancel (checks 10 and 20) ----------------------


def _book_started_and_coming(client, db_session, betrieb, planner) -> tuple[dict, dict, str, str]:
    order, job = _with_job(client, db_session, betrieb)
    order = _ok(_book(client, betrieb, order, job["id"], planner.lift_1, [planner.lea], at(-1, 8), at(-1, 10)), 201)
    order = _ok(_book(client, betrieb, order, job["id"], planner.lift_1, [planner.lea], at(1, 8), at(1, 10)), 201)
    started, coming = sorted(_planning_job(order, job["id"])["bookings"], key=lambda b: b["startsAt"])
    assert started["started"] and not coming["started"]
    return order, job, started["bookingId"], coming["bookingId"]


def test_check_20_declining_a_job_releases_its_work_not_started_and_keeps_what_started(
    client, db_session, betrieb, planner
):
    order, job, started, coming = _book_started_and_coming(client, db_session, betrieb, planner)

    order = _ok(client.post(
        f"/v1/service-orders/{order['id']}/answers",
        json={"channel": "phone", "jobs": [{"jobId": job["id"], "result": "declined", "note": "Macht es selbst"}]},
        headers=headers(betrieb, if_match=order["version"]),
    ), 201)

    status = {b["bookingId"]: b["status"] for b in _planning_job(order, job["id"])["bookings"]}
    assert status == {started: "booked", coming: "released"}
    planned = {str(r.id): r.status for r in _bookings(db_session, order)}
    assert planned == {started: planning.BookingStatus.BOOKED, coming: planning.BookingStatus.RELEASED}
    (decision,) = db_session.scalars(select(ServiceOrderBookingRelease)).all()
    assert (decision.cause, str(decision.booking_id), decision.released_at is not None) == (
        ReleaseCause.JOB_DECLINED, coming, True,
    )
    answered = next(e for e in _history_actions(client, betrieb, order) if e["action"] == "service_order_job_answered")
    assert (answered["after"]["bookingsReleased"], answered["after"]["bookingsKept"]) == ([coming], [started])


def test_check_20_deleting_a_job_releases_its_work_not_started(client, db_session, betrieb, planner):
    order, job, started, coming = _book_started_and_coming(client, db_session, betrieb, planner)

    order = _ok(client.delete(
        f"/v1/service-orders/{order['id']}/jobs/{job['id']}", headers=headers(betrieb, if_match=order["version"])
    ))

    planned = {str(r.id): r.status for r in _bookings(db_session, order)}
    assert planned == {started: planning.BookingStatus.BOOKED, coming: planning.BookingStatus.RELEASED}
    detached = {b["bookingId"]: b["status"] for b in order["planning"]["detachedBookings"]}
    assert detached == {started: "booked", coming: "released"}, "the deleted job's work stays visible"
    deleted = next(e for e in _history_actions(client, betrieb, order) if e["action"] == "service_order_job_deleted")
    assert (deleted["after"]["bookingsReleased"], deleted["after"]["bookingsKept"]) == ([coming], [started])


def test_check_10_a_cancelled_order_releases_all_its_bookings_and_shows_who_when_why(
    client, db_session, betrieb, planner
):
    order, _job_row, _started, _coming = _book_started_and_coming(client, db_session, betrieb, planner)
    order = _ok(_set(client, betrieb, order, "drop_off", at(1, 7), [planner.max]))
    order = _ok(_set(client, betrieb, order, "pick_up", at(1, 17), [planner.max]))

    order = _ok(client.post(
        f"/v1/service-orders/{order['id']}/cancel", json={"reason": "Kunde verkauft das Auto"},
        headers=headers(betrieb, if_match=order["version"]),
    ))

    assert {r.status for r in _bookings(db_session, order)} == {planning.BookingStatus.RELEASED}
    assert len(_bookings(db_session, order)) == 4
    assert not order["planning"]["dropOff"]["reserved"] and not order["planning"]["pickUp"]["reserved"]
    assert order["cancellation"]["reason"] == "Kunde verkauft das Auto"
    assert order["cancellation"]["cancelledByLabel"] == "Sandra Kundendienst"
    assert order["cancellation"]["cancelledAt"]


def test_a_release_that_fails_is_kept_and_the_daily_repair_carries_it_out(
    client, db_session, betrieb, planner, session_factory, monkeypatch
):
    order, job = _with_job(client, db_session, betrieb)
    order = _ok(_book(client, betrieb, order, job["id"], planner.lift_1, [], at(1, 8), at(1, 10)), 201)
    real_release = booking_releases.release

    def planner_down(*args, **kwargs):
        raise ConnectionError("planner unreachable")

    monkeypatch.setattr(booking_releases, "release", planner_down)
    order = _ok(client.post(
        f"/v1/service-orders/{order['id']}/answers",
        json={"channel": "desk", "jobs": [{"jobId": job["id"], "result": "declined", "note": "Nein"}]},
        headers=headers(betrieb, if_match=order["version"]),
    ), 201)

    (decision,) = db_session.scalars(select(ServiceOrderBookingRelease)).all()
    assert decision.released_at is None and decision.attempts == 1
    assert decision.last_error and "planner unreachable" in decision.last_error
    assert {r.status for r in _bookings(db_session, order)} == {planning.BookingStatus.BOOKED}

    monkeypatch.setattr(booking_releases, "release", real_release)
    monkeypatch.setattr(booking_releases, "REPAIR_AFTER", dt.timedelta(0))
    assert booking_releases.repair_pending(session_factory) == (1, 1)

    db_session.expire_all()
    assert {r.status for r in _bookings(db_session, order)} == {planning.BookingStatus.RELEASED}
    assert db_session.get(ServiceOrderBookingRelease, decision.id).released_at is not None


# --- criterion 4: «Nicht erschienen» (decision 323, check 21) ---------------------------------


def test_check_21_no_show_is_not_offered_before_the_drop_off_time(client, db_session, betrieb, planner):
    order = new_order(client, db_session, betrieb)
    assert order["planning"]["noShowPossible"] is False
    assert order["planning"]["noShowRefusal"] == "service_order_no_show_no_appointment"
    order = _ok(_set(client, betrieb, order, "drop_off", at(1, 8), [planner.max]))
    assert order["planning"]["noShowRefusal"] == "service_order_no_show_too_early"

    refused = client.post(f"/v1/service-orders/{order['id']}/no-show",
                          headers=headers(betrieb, if_match=order["version"]))

    assert refused.status_code == 409 and _reason(refused) == "service_order_no_show_too_early"
    assert db_session.scalars(select(ServiceOrderNoShow)).all() == []


def _missed(client, db_session, betrieb, planner) -> dict:
    order, job = _with_job(client, db_session, betrieb)
    order = _ok(_set(client, betrieb, order, "drop_off", at(-1, 8), [planner.max]))
    order = _ok(_book(client, betrieb, order, job["id"], planner.lift_1, [], at(1, 8), at(1, 10)), 201)
    assert order["planning"]["late"] is True and order["planning"]["noShowPossible"] is True
    return _ok(client.post(f"/v1/service-orders/{order['id']}/no-show",
                           headers=headers(betrieb, if_match=order["version"])), 201)


def test_check_21_no_show_after_the_drop_off_releases_the_bookings_and_ends_with_a_new_date(
    client, db_session, betrieb, planner
):
    order = _missed(client, db_session, betrieb, planner)

    no_show = order["planning"]["noShow"]
    assert no_show["markedByLabel"] == "Sandra Kundendienst"
    assert _instant(no_show["missedDropOffAt"]) == _instant(at(-1, 8))
    assert order["planning"]["late"] is False, "a no-show is no longer «verspätet»"
    assert {r.status for r in _bookings(db_session, order)} == {planning.BookingStatus.RELEASED}
    assert not order["planning"]["dropOff"]["reserved"]

    order = _ok(_set(client, betrieb, order, "drop_off", at(2, 8), [planner.max]))

    assert order["planning"]["noShow"] is None
    (kept,) = order["planning"]["noShowHistory"]
    assert kept["endedReason"] == "new_date" and kept["endedAt"]
    assert order["planning"]["dropOff"]["reserved"], "a new slot for the new date"
    actions = [e["action"] for e in _history_actions(client, betrieb, order)]
    assert {"service_order_no_show_marked", "service_order_no_show_ended"} <= set(actions)


def test_a_no_show_ends_with_the_reception(client, db_session, betrieb, planner):
    order = _missed(client, db_session, betrieb, planner)

    order = _ok(client.post(f"/v1/service-orders/{order['id']}/arrival", json={"mileage": 50_000},
                            headers=headers(betrieb, if_match=order["version"])), 201)

    assert order["planning"]["noShow"] is None
    assert order["planning"]["noShowHistory"][0]["endedReason"] == "reception"


def test_a_no_show_ends_with_the_cancellation(client, db_session, betrieb, planner):
    order = _missed(client, db_session, betrieb, planner)

    order = _ok(client.post(f"/v1/service-orders/{order['id']}/cancel", json={"reason": "Kommt nicht mehr"},
                            headers=headers(betrieb, if_match=order["version"])))

    assert order["planning"]["noShowHistory"][0]["endedReason"] == "cancellation"


def test_no_show_is_refused_once_the_car_is_here(client, db_session, betrieb, planner):
    order = new_order(client, db_session, betrieb)
    order = _ok(_set(client, betrieb, order, "drop_off", at(-1, 8), [planner.max]))
    order = _ok(client.post(f"/v1/service-orders/{order['id']}/arrival", json={"mileage": 50_000},
                            headers=headers(betrieb, if_match=order["version"])), 201)

    refused = client.post(f"/v1/service-orders/{order['id']}/no-show",
                          headers=headers(betrieb, if_match=order["version"]))

    assert refused.status_code == 409 and _reason(refused) == "service_order_no_show_car_here"


# --- criterion 5: worked out from the bookings, the times and the stay; nothing stores them ----


def test_the_marks_are_worked_out_and_no_column_holds_them(client, db_session, betrieb, planner):
    order = new_order(client, db_session, betrieb)
    order = _ok(_set(client, betrieb, order, "drop_off", at(-1, 8), [planner.max]))
    order = _ok(_set(client, betrieb, order, "pick_up", at(-1, 17), [planner.max]))
    assert (order["planning"]["late"], order["planning"]["pickUpOverdue"]) == (True, False)

    order = _ok(client.post(f"/v1/service-orders/{order['id']}/arrival", json={"mileage": 50_000},
                            headers=headers(betrieb, if_match=order["version"])), 201)

    assert (order["planning"]["late"], order["planning"]["pickUpOverdue"]) == (False, True)
    columns = {c.key for c in inspect(ServiceOrder).columns} | {c.key for c in inspect(ServiceOrderBooking).columns}
    assert not columns & {"late", "pick_up_at_risk", "pick_up_overdue", "verspaetet"}


def test_a_pick_up_is_at_risk_while_the_plan_ends_after_it(client, db_session, betrieb, planner):
    order, job = _with_job(client, db_session, betrieb)
    order = _ok(_set(client, betrieb, order, "pick_up", at(1, 12), [planner.max]))
    assert order["planning"]["pickUpAtRisk"] is False
    warned = _book(client, betrieb, order, job["id"], planner.lift_1, [], at(1, 11), at(1, 13))
    order = _ok(_book(client, betrieb, order, job["id"], planner.lift_1, [], at(1, 11), at(1, 13),
                      warned.json()["error"]["details"]["warnings"]), 201)

    assert order["planning"]["pickUpAtRisk"] is True
    assert _instant(order["planning"]["plannedFinishAt"]) == _instant(at(1, 13))


# --- D1: «arriving today» and «pick-up today» ask the appointment ----------------------------


def test_the_chips_arriving_today_and_pick_up_today_read_the_times(client, db_session, betrieb, planner):
    today = new_order(client, db_session, betrieb)
    today = _ok(_set(client, betrieb, today, "drop_off", at(0, 6), [planner.max]))
    today = _ok(_set(client, betrieb, today, "pick_up", at(0, 22), [planner.max]))
    tomorrow = new_order(client, db_session, betrieb)
    _ok(_set(client, betrieb, tomorrow, "drop_off", at(1, 6), [planner.max]))
    received = new_order(client, db_session, betrieb)
    received = _ok(_set(client, betrieb, received, "drop_off", at(0, 6, 30), [planner.max]))
    _ok(client.post(f"/v1/service-orders/{received['id']}/arrival", json={"mileage": 1},
                    headers=headers(betrieb, if_match=received["version"])), 201)

    def chip(name: str) -> set[str]:
        page = client.get(f"/v1/service-orders?chip={name}", headers=headers(betrieb)).json()
        return {item["id"] for item in page["items"]}

    assert chip("arriving_today") == {today["id"]}
    assert chip("pick_up_today") == {today["id"]}


# --- criterion 6: planning's facts reach the order; planning never calls Aftersales ----------


def test_a_slot_moved_on_the_planner_page_moves_the_orders_time(client, db_session, betrieb, planner):
    order = new_order(client, db_session, betrieb)
    order = _ok(_set(client, betrieb, order, "drop_off", at(1, 8), [planner.max]))
    slot_id = order["planning"]["dropOff"]["bookingId"]
    (slot,) = _bookings(db_session, order)

    moved = client.patch(
        f"/v1/dealerships/{betrieb.id}/planning/bookings/{slot_id}",
        json={"startsAt": at(1, 9), "resourceIds": [str(planner.max)], "confirmedWarnings": []},
        headers=headers(betrieb, if_match=slot.version),
    )
    assert moved.status_code == 200, moved.text
    message = db_session.scalars(
        select(OutboxMessage).where(
            OutboxMessage.event_type == planning.BOOKING_MOVED_EVENT, OutboxMessage.aggregate_id == uuid.UUID(slot_id)
        )
    ).one()
    assert planner_follow.handle_fact(db_session, message) is True
    db_session.commit()

    order = _get(client, betrieb, order)
    assert _instant(order["dropOffAt"]) == _instant(at(1, 9))
    followed = _history_actions(client, betrieb, order)[-1]
    assert (followed["action"], followed["actorId"]) == ("service_order_slot_followed", None)
    assert planner_follow.handle_fact(db_session, message) is False, "an old fact changes nothing"


def test_a_fact_marking_work_for_replanning_reaches_the_planning_tab(client, db_session, betrieb, planner):
    order, job = _with_job(client, db_session, betrieb)
    order = _ok(_book(client, betrieb, order, job["id"], planner.lift_1, [planner.lea], at(1, 8), at(1, 10)), 201)
    blocked = planning.block(
        db_session, dealership_id=betrieb.id, actor_id=betrieb.user_id, resource_ids=[planner.lea],
        starts_at=_instant(at(1, 9)), ends_at=_instant(at(1, 11)), idempotency_key=uuid.uuid4().hex,
    )
    (marked,) = blocked.marked_for_replanning
    message = db_session.scalars(
        select(OutboxMessage).where(
            OutboxMessage.event_type == planning.BOOKING_MARKED_FOR_REPLANNING_EVENT,
            OutboxMessage.aggregate_id == marked.id,
        )
    ).one()

    assert planner_follow.handle_fact(db_session, message) is True
    db_session.commit()

    (booking,) = _planning_job(_get(client, betrieb, order), job["id"])["bookings"]
    assert booking["replanCause"] == "blocked"


def test_planning_never_imports_aftersales():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "app" / "planning"
    offenders = [str(path) for path in root.rglob("*.py") if "app.aftersales" in path.read_text(encoding="utf-8")]
    assert offenders == []


# --- rule 10: the nightly reconciliation watches the order's planner references -----------------


def _reconciliation_findings(db: Session) -> set[str]:
    from app.aftersales import reconciliation
    from app.core.reconciliation import ReferenceCheck, StateCheck, find_orphans, find_rows_in_state

    found = set()
    for check in reconciliation.CHECKS:
        if isinstance(check, ReferenceCheck) and find_orphans(db, check):
            found.add(check.label)
        if isinstance(check, StateCheck) and find_rows_in_state(db, check):
            found.add(check.label)
    return found


def test_a_planned_order_has_no_reconciliation_finding(client, db_session, betrieb, planner):
    order, job = _with_job(client, db_session, betrieb)
    order = _ok(_set(client, betrieb, order, "drop_off", at(1, 8), [planner.max]))
    _ok(_book(client, betrieb, order, job["id"], planner.lift_1, [], at(1, 9), at(1, 10)), 201)

    assert _reconciliation_findings(db_session) == set()


def test_an_order_time_that_differs_from_its_slot_is_reported(client, db_session, betrieb, planner):
    order = new_order(client, db_session, betrieb)
    order = _ok(_set(client, betrieb, order, "drop_off", at(1, 8), [planner.max]))
    db_session.execute(
        update(ServiceOrder).where(ServiceOrder.id == uuid.UUID(order["id"])).values(drop_off_at=_instant(at(1, 9)))
    )
    db_session.commit()

    assert _reconciliation_findings(db_session) == {"service_order.drop_off_at differs from its slot in the planner"}


def test_a_slot_id_naming_no_booking_is_reported(client, db_session, betrieb, planner):
    order = new_order(client, db_session, betrieb)
    order = _ok(_set(client, betrieb, order, "pick_up", at(1, 17), [planner.max]))
    db_session.execute(
        update(ServiceOrder).where(ServiceOrder.id == uuid.UUID(order["id"])).values(pick_up_booking_id=uuid.uuid4())
    )
    db_session.commit()

    assert _reconciliation_findings(db_session) == {"service_order.pick_up_booking_id -> planning_booking.id"}


def test_a_release_pending_for_more_than_a_day_is_reported(client, db_session, betrieb, planner, monkeypatch):
    order, job = _with_job(client, db_session, betrieb)
    order = _ok(_book(client, betrieb, order, job["id"], planner.lift_1, [], at(1, 8), at(1, 10)), 201)
    monkeypatch.setattr(booking_releases, "release", lambda *a, **k: (_ for _ in ()).throw(ConnectionError()))
    _ok(client.post(
        f"/v1/service-orders/{order['id']}/answers",
        json={"channel": "desk", "jobs": [{"jobId": job["id"], "result": "declined", "note": "Nein"}]},
        headers=headers(betrieb, if_match=order["version"]),
    ), 201)
    assert _reconciliation_findings(db_session) == set(), "a fresh decision is no finding"

    from app.core.base import utcnow

    db_session.execute(update(ServiceOrderBookingRelease).values(requested_at=utcnow() - dt.timedelta(days=2)))
    db_session.commit()

    assert _reconciliation_findings(db_session) == {"service_order_booking_release still pending after a day"}


def test_the_worker_registers_the_release_repair_after_reconciliation():
    from app.core import daily_scheduler
    from app.worker import register_daily_jobs

    saved = dict(daily_scheduler._REGISTRY)
    daily_scheduler._REGISTRY.clear()
    try:
        register_daily_jobs()
        names = list(daily_scheduler._REGISTRY)
    finally:
        daily_scheduler._REGISTRY.clear()
        daily_scheduler._REGISTRY.update(saved)
    assert names.index("aftersales.booking_releases") > names.index("reconciliation.run_all")


def test_pick_up_today_leaves_out_an_order_whose_car_has_left(client, db_session, betrieb, planner):
    from app.aftersales.models.service_stay import ServiceStay

    order = new_order(client, db_session, betrieb)
    order = _ok(_set(client, betrieb, order, "pick_up", at(0, 22), [planner.max]))
    order = _ok(client.post(f"/v1/service-orders/{order['id']}/arrival", json={"mileage": 1},
                            headers=headers(betrieb, if_match=order["version"])), 201)

    def chip() -> set[str]:
        page = client.get("/v1/service-orders?chip=pick_up_today", headers=headers(betrieb)).json()
        return {item["id"] for item in page["items"]}

    assert chip() == {order["id"]}
    # The departure is KAN-817's one gate; its fact is what the chip reads.
    db_session.execute(update(ServiceStay).values(departed_at=_instant(at(0, 0))))
    db_session.commit()
    assert chip() == set()
