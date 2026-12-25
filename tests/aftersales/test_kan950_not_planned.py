"""KAN-950 (Anto, 2026-12-25, answer C3): the first workshop status is «Nicht eingeplant».

An order whose car is not here and has not left is planned while a live booking plans it — its
drop-off, or work on a group; the pick-up alone does not. It falls back when the last such booking
is released, wherever that happens: a group declined, stopped or deleted, «Nicht erschienen», the
planner page, the work ended by a «done», the nightly repair. A cancelled order whose car never came
has no workshop status. Each through the API and the services, on Postgres."""

from __future__ import annotations

import ast
import datetime as dt
import pathlib
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.aftersales.models.service_order import ServiceOrderState
from app.aftersales.models.service_stay import ServiceOrderWorkshopStatus, WorkshopStatus
from app.aftersales.services import booking_releases, planner_follow, workshop_status
from app.aftersales.services.workshop_status import StatusInputs, work_out
from app.core.outbox_model import OutboxMessage
from app.planning import public as planning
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
from tests.aftersales.test_kan811_answers import _clocked
from tests.aftersales.test_kan812_order_in_planner import _book, _bookings, _get, _job, _ok, _set, at

ROOT = pathlib.Path(__file__).resolve().parents[2]


@pytest.fixture()
def betrieb(client, db_session) -> Betrieb:
    return make_betrieb(client, db_session)


@pytest.fixture()
def planner(client, db_session, betrieb) -> Planner:
    return make_planner(client, db_session, betrieb)


@pytest.fixture()
def session_factory(engine):
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def _listed(client, betrieb, **params) -> list[str]:
    response = client.get("/v1/service-orders", params=params, headers=headers(betrieb))
    return [item["id"] for item in _ok(response)["items"]]


def _shown(client, betrieb, order: dict) -> str | None:
    """The status as the order page and the list show it — always the same one."""

    on_page = _get(client, betrieb, order)["workshopStatus"]
    items = _ok(client.get("/v1/service-orders", headers=headers(betrieb)))["items"]
    in_list = next(item["workshopStatus"] for item in items if item["id"] == order["id"])
    assert on_page == in_list
    return on_page


def _booked_work(client, db_session, betrieb, planner) -> tuple[dict, dict]:
    order = add_job(client, betrieb, new_order(client, db_session, betrieb), "Service")
    job = _job(order)
    return _ok(_book(client, betrieb, order, job["id"], planner.lift_1, [], at(1, 8), at(1, 10)), 201), job


# --- the rule -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("state", "came", "planned", "status"),
    [
        (ServiceOrderState.DRAFT, None, False, WorkshopStatus.NOT_PLANNED),
        (ServiceOrderState.ACCEPTED, None, False, WorkshopStatus.NOT_PLANNED),
        (ServiceOrderState.ACCEPTED, None, True, WorkshopStatus.PLANNED),
        # A walk-in: from the arrival on nothing changes.
        (ServiceOrderState.ACCEPTED, "here", False, WorkshopStatus.CAR_HERE),
        (ServiceOrderState.ACCEPTED, "left", False, WorkshopStatus.HANDED_OVER),
        # Cancelled: only «Storniert» while the car never came, booked or not.
        (ServiceOrderState.CANCELLED, None, False, None),
        (ServiceOrderState.CANCELLED, None, True, None),
        (ServiceOrderState.CANCELLED, "here", False, WorkshopStatus.CAR_HERE),
        (ServiceOrderState.CANCELLED, "left", False, WorkshopStatus.HANDED_OVER),
    ],
)
def test_the_rule_before_and_after_the_arrival(state, came, planned, status):
    inputs = StatusInputs(
        order_state=state, car_here=came == "here", car_left=came == "left", clock_running=False,
        labour_count=1, labour_done=0, check_needed=False, check_passed=False,
    )
    assert work_out(inputs, planned=planned) is status


def test_a_new_order_is_not_planned_and_the_list_finds_it_by_its_filter(client, db_session, betrieb, planner):
    fresh = new_order(client, db_session, betrieb)
    booked = _ok(_set(client, betrieb, new_order(client, db_session, betrieb), "drop_off", at(1, 8), [planner.max]))

    assert fresh["workshopStatus"] == "not_planned"
    assert booked["workshopStatus"] == "planned"
    assert (_shown(client, betrieb, fresh), _shown(client, betrieb, booked)) == ("not_planned", "planned")
    assert _listed(client, betrieb, filter="workshopStatus:is:not_planned") == [fresh["id"]]
    assert _listed(client, betrieb, filter="workshopStatus:is:planned") == [booked["id"]]
    assert set(_listed(client, betrieb, filter="workshopStatus:in:not_planned,planned")) == {fresh["id"], booked["id"]}


def test_the_pick_up_alone_does_not_plan_the_order_work_does(client, db_session, betrieb, planner):
    order = add_job(client, betrieb, new_order(client, db_session, betrieb), "Service")

    order = _ok(_set(client, betrieb, order, "pick_up", at(1, 17), [planner.max]))
    assert order["planning"]["pickUp"]["reserved"] and order["workshopStatus"] == "not_planned"

    order = _ok(_book(client, betrieb, order, _job(order)["id"], planner.lift_1, [], at(1, 8), at(1, 10)), 201)
    assert order["workshopStatus"] == "planned"


def test_a_walk_in_is_here_without_ever_being_planned(client, db_session, betrieb):
    order = new_order(client, db_session, betrieb)
    order = _ok(client.post(f"/v1/service-orders/{order['id']}/arrival", json={"mileage": 50_000},
                            headers=headers(betrieb, if_match=order["version"])), 201)
    assert order["workshopStatus"] == "car_here"


# --- KAN-1266: the progress line's step «Eingeplant» (`planning.planned`) reads the same rule ------


def _arrive(client, betrieb, order: dict) -> dict:
    return _ok(client.post(f"/v1/service-orders/{order['id']}/arrival", json={"mileage": 50_000},
                           headers=headers(betrieb, if_match=order["version"])), 201)


def test_kan1266_the_step_eingeplant_says_what_the_status_says_before_the_car_came(client, db_session, betrieb, planner):
    fresh = new_order(client, db_session, betrieb)
    assert (fresh["workshopStatus"], fresh["planning"]["planned"]) == ("not_planned", False)
    picked_up = _ok(_set(client, betrieb, fresh, "pick_up", at(1, 17), [planner.max]))
    assert (picked_up["workshopStatus"], picked_up["planning"]["planned"]) == ("not_planned", False)
    booked = _ok(_set(client, betrieb, picked_up, "drop_off", at(1, 8), [planner.max]))
    assert (booked["workshopStatus"], booked["planning"]["planned"]) == ("planned", True)


def test_kan1266_a_walk_in_nobody_planned_is_not_eingeplant_a_planned_car_stays_so(client, db_session, betrieb, planner):
    walk_in = _arrive(client, betrieb, new_order(client, db_session, betrieb))
    assert (walk_in["workshopStatus"], walk_in["planning"]["planned"]) == ("car_here", False)

    order, job = _booked_work(client, db_session, betrieb, planner)
    order = _ok(add_position(client, betrieb, order, job["id"], **labour_by_time(betrieb, "1")), 201)
    order = _arrive(client, betrieb, order)
    assert order["planning"]["planned"]
    # Done before its time: the planner releases the work to come. The order was planned all the same.
    _ok(client.post(
        f"/v1/service-orders/{order['id']}/positions/{_job(order)['positions'][0]['id']}/done-for",
        json={"userId": str(_user_of(db_session, planner.lea)), "reason": "Am Platz erledigt"},
        headers=headers(betrieb, if_match=order["version"]),
    ))
    done = _get(client, betrieb, order)
    assert {b["status"] for b in done["planning"]["jobs"][0]["bookings"]} == {"released"}
    assert done["planning"]["planned"]


# --- it falls back when the last live booking is released -----------------------------------------


@pytest.mark.parametrize("how", ["declined", "stopped", "deleted"])
def test_a_group_that_ends_takes_the_plan_with_it(client, db_session, betrieb, planner, monkeypatch, how):
    order, job = _booked_work(client, db_session, betrieb, planner)
    assert order["workshopStatus"] == "planned"

    if how == "deleted":
        response = client.delete(f"/v1/service-orders/{order['id']}/jobs/{job['id']}",
                                 headers=headers(betrieb, if_match=order["version"]))
        order = _ok(response)
    else:
        if how == "stopped":
            _clocked(monkeypatch)
        answer = {"jobId": job["id"], "result": "declined", "note": "Macht es selbst"}
        if how == "stopped":
            answer["hoursBilled"] = False
        order = _ok(client.post(f"/v1/service-orders/{order['id']}/answers",
                                json={"channel": "phone", "jobs": [answer]},
                                headers=headers(betrieb, if_match=order["version"])), 201)
        assert _job(order)["stopped"] is (how == "stopped")

    assert order["workshopStatus"] == "not_planned", "the answer of the write itself"
    assert _shown(client, betrieb, order) == "not_planned"


def test_the_drop_off_still_plans_the_order_when_its_only_group_is_declined(client, db_session, betrieb, planner):
    order, job = _booked_work(client, db_session, betrieb, planner)
    order = _ok(_set(client, betrieb, order, "drop_off", at(1, 7), [planner.max]))

    order = _ok(client.post(
        f"/v1/service-orders/{order['id']}/answers",
        json={"channel": "phone", "jobs": [{"jobId": job["id"], "result": "declined", "note": "Nein"}]},
        headers=headers(betrieb, if_match=order["version"]),
    ), 201)

    assert order["workshopStatus"] == "planned"


def test_a_no_show_is_not_planned_although_the_missed_time_stays(client, db_session, betrieb, planner):
    order = _ok(_set(client, betrieb, new_order(client, db_session, betrieb), "drop_off", at(-1, 8), [planner.max]))
    assert order["workshopStatus"] == "planned", "late, but still booked"

    order = _ok(client.post(f"/v1/service-orders/{order['id']}/no-show",
                            headers=headers(betrieb, if_match=order["version"])), 201)
    assert order["dropOffAt"] is not None
    assert order["workshopStatus"] == "not_planned"

    order = _ok(_set(client, betrieb, order, "drop_off", at(2, 8), [planner.max]))
    assert order["workshopStatus"] == "planned", "a new date plans it again"


def _deliver(db_session, event_type: str, booking_id: str) -> bool:
    message = db_session.scalars(
        select(OutboxMessage).where(
            OutboxMessage.event_type == event_type, OutboxMessage.aggregate_id == uuid.UUID(booking_id)
        )
    ).one()
    changed = planner_follow.handle_fact(db_session, message)
    db_session.commit()
    return changed


def test_a_slot_released_on_the_planner_page_leaves_the_order_not_planned(client, db_session, betrieb, planner):
    order = _ok(_set(client, betrieb, new_order(client, db_session, betrieb), "drop_off", at(1, 8), [planner.max]))
    slot = order["planning"]["dropOff"]["bookingId"]
    (record,) = _bookings(db_session, order)
    released = client.post(f"/v1/dealerships/{betrieb.id}/planning/bookings/{slot}/release",
                           headers=headers(betrieb, if_match=record.version))
    assert released.status_code == 200, released.text
    assert _shown(client, betrieb, order) == "planned", "until the planner's fact is delivered"

    assert _deliver(db_session, planning.BOOKING_RELEASED_EVENT, slot) is True

    order = _get(client, betrieb, order)
    assert order["dropOffAt"] is not None, "the order keeps its time (KAN-812)"
    assert _shown(client, betrieb, order) == "not_planned"


def test_work_ended_by_a_done_before_the_car_came_leaves_the_order_not_planned(client, db_session, betrieb, planner):
    """The desk may mark labour done without a stay: the planner then releases the work to come."""

    order = add_job(client, betrieb, new_order(client, db_session, betrieb), "Service")
    job = _job(order)
    order = _ok(add_position(client, betrieb, order, job["id"], **labour_by_time(betrieb, "1")), 201)
    order = _ok(_book(client, betrieb, order, job["id"], planner.lift_1, [], at(1, 8), at(1, 10)), 201)
    technician = _user_of(db_session, planner.lea)

    _ok(client.post(
        f"/v1/service-orders/{order['id']}/positions/{_job(order)['positions'][0]['id']}/done-for",
        json={"userId": str(technician), "reason": "Am Platz erledigt"},
        headers=headers(betrieb, if_match=order["version"]),
    ))

    assert {b["status"] for b in _get(client, betrieb, order)["planning"]["jobs"][0]["bookings"]} == {"released"}
    assert _shown(client, betrieb, order) == "not_planned"


def _user_of(db_session, resource_id: uuid.UUID) -> uuid.UUID:
    from app.planning.models.resource import Resource

    user_id = db_session.get(Resource, resource_id).user_id
    assert user_id is not None
    return user_id


def test_a_release_carried_out_by_the_nightly_repair_works_the_status_out_too(
    client, db_session, betrieb, planner, session_factory, monkeypatch
):
    order, job = _booked_work(client, db_session, betrieb, planner)
    real_release = booking_releases.release

    def planner_down(*_args, **_kwargs):
        raise ConnectionError("planner unreachable")

    monkeypatch.setattr(booking_releases, "release", planner_down)
    order = _ok(client.delete(f"/v1/service-orders/{order['id']}/jobs/{job['id']}",
                              headers=headers(betrieb, if_match=order["version"])))
    assert order["workshopStatus"] == "planned", "the booking still stands in the planner"

    monkeypatch.setattr(booking_releases, "release", real_release)
    monkeypatch.setattr(booking_releases, "REPAIR_AFTER", dt.timedelta(0))
    assert booking_releases.repair_pending(session_factory) == (1, 1)

    assert _shown(client, betrieb, order) == "not_planned"


# --- the cancelled order --------------------------------------------------------------------------


def _cancel(client, betrieb, order: dict) -> dict:
    return _ok(client.post(f"/v1/service-orders/{order['id']}/cancel", json={"reason": "Kommt nicht mehr"},
                           headers=headers(betrieb, if_match=order["version"])))


@pytest.mark.parametrize("booked", [False, True])
def test_a_cancelled_order_whose_car_never_came_has_no_workshop_status(client, db_session, betrieb, planner, booked):
    waiting = new_order(client, db_session, betrieb)
    order = new_order(client, db_session, betrieb)
    if booked:
        order = _ok(_set(client, betrieb, order, "drop_off", at(1, 8), [planner.max]))

    order = _cancel(client, betrieb, order)

    assert (order["workshopStatus"], order["carStillHere"]) == (None, False)
    assert _shown(client, betrieb, order) is None
    row = db_session.scalar(
        select(ServiceOrderWorkshopStatus).where(ServiceOrderWorkshopStatus.service_order_id == uuid.UUID(order["id"]))
    )
    assert row is not None and row.status is None
    assert _listed(client, betrieb, filter="workshopStatus:is:not_planned") == [waiting["id"]]
    assert _listed(client, betrieb, filter="workshopStatus:is:planned") == []
    # «ist nicht» keeps a record without a value (ADR-102); sorted, it comes last, page by page too.
    assert set(_listed(client, betrieb, filter="workshopStatus:isNot:planned")) == {waiting["id"], order["id"]}
    for direction in ("asc", "desc"):
        first = _ok(client.get("/v1/service-orders", headers=headers(betrieb),
                               params={"sort": f"workshopStatus:{direction}", "limit": 1}))
        second = _ok(client.get("/v1/service-orders", headers=headers(betrieb),
                                params={"sort": f"workshopStatus:{direction}", "limit": 1, "cursor": first["nextCursor"]}))
        assert [first["items"][0]["id"], second["items"][0]["id"]] == [waiting["id"], order["id"]]


def test_a_cancelled_order_whose_car_is_here_keeps_its_status_and_mark(client, db_session, betrieb):
    order = new_order(client, db_session, betrieb)
    order = _ok(client.post(f"/v1/service-orders/{order['id']}/arrival", json={"mileage": 50_000},
                            headers=headers(betrieb, if_match=order["version"])), 201)

    order = _cancel(client, betrieb, order)

    assert (order["workshopStatus"], order["carStillHere"]) == ("car_here", True)


# --- every place that changes a booking works the status out again --------------------------------


def test_a_booking_reaches_the_projection_only_where_the_status_is_worked_out_again():
    """`order_bookings.apply` is called by `workshop_status.apply_bookings` alone, which refreshes;
    `apply_records` only by the order's own writes, whose `record_order_change` refreshes. A new
    caller of either fails here."""

    callers: dict[str, set[str]] = {"apply": set(), "apply_records": set()}
    for path in (ROOT / "app").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in callers
                and isinstance(node.func.value, ast.Name) and node.func.value.id == "order_bookings"
            ):
                callers[node.func.attr].add(path.name)
    assert callers == {"apply": {"workshop_status.py"}, "apply_records": {"appointment.py", "order_work.py"}}
    assert workshop_status.apply_bookings.__module__ == "app.aftersales.services.workshop_status"
