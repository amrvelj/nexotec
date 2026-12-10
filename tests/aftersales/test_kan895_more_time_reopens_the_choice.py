"""KAN-895 (Anto, 2026-12-10, ruling 233; table 3.3): more time clocked on a position whose time
to bill is chosen sets the choice aside — the clock is never refused — and the order's history
says so («Angerechnete Zeit wieder offen — es wurde weiter gestempelt»). A unit change of such a
position is refused like a quantity change."""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.aftersales.models.service_billing import ServiceOrderTimeToBill
from app.aftersales.models.service_clock import ServiceOrderClock
from app.aftersales.models.service_order import ServiceOrderPosition
from app.aftersales.services.bill_time_reopen import ACTION
from app.platform.organisation.services.labour_rate_settings import TIME_UNIT_KEY, WORK_UNITS_PER_HOUR_KEY
from tests.aftersales.service_order_support import (
    add_job,
    add_position,
    headers,
    labour_by_time,
    make_betrieb,
    new_order,
    set_setting,
    work_units,
)
from tests.aftersales.test_kan816_ready_for_billing import (
    _accept,
    _arrive,
    _billing,
    _choose,
    _clock,
    _done,
    _labour,
    _ok,
    _order_read,
    _reason,
    _tech,
    _worked,
)
from tests.identity_support import create_user


@pytest.fixture()
def betrieb(client, db_session):
    return make_betrieb(client, db_session)


@pytest.fixture()
def tech(client, betrieb) -> uuid.UUID:
    user = create_user(client, str(betrieb.id), firstName="Marco", lastName="Mechaniker", role="technician",
                       accessRoles=["technician"], isDealerManager=False)
    return uuid.UUID(user["id"])


def _reopened_by_clock(client, betrieb, order_id: str) -> list[dict]:
    history = _ok(client.get(f"/v1/service-orders/{order_id}/history", headers=headers(betrieb)))["items"]
    return [entry for entry in history if entry["action"] == ACTION]


def _chosen(client, betrieb, order_id: str) -> list:
    return [time["chosen"] for time in _billing(client, betrieb, order_id)["times"]]


def _running(client, db_session, betrieb, tech, *, positions: int = 1) -> tuple[dict, list[str]]:
    """An accepted order, its car here, `positions` labour positions by time; Marco's clock runs
    on the first."""

    order = new_order(client, db_session, betrieb)
    order = add_job(client, betrieb, order)
    job_id = order["jobs"][0]["id"]
    for n in range(positions):
        order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "1", text=f"Arbeit {n}")), 201)
    order = _arrive(client, betrieb, _accept(client, betrieb, order, job_id))
    ids = [p["id"] for p in _labour(order)]
    _clock(client, betrieb, tech, ids[0])
    return order, ids


def _running_clock_id(db_session, position_id: str) -> str:
    db_session.expire_all()
    return str(db_session.scalar(select(ServiceOrderClock.id).where(
        ServiceOrderClock.position_id == uuid.UUID(position_id), ServiceOrderClock.stopped_at.is_(None))))


def test_a_clock_started_on_a_position_with_a_chosen_time_runs_and_reopens_the_choice(client, db_session, betrieb, tech):
    order = _worked(client, db_session, betrieb, tech, minutes=37)
    position = _labour(order)[0]["id"]
    _ok(_choose(client, betrieb, order["id"], position, "counted"))
    # He goes back to it: «open again», then his clock.
    _ok(client.post(f"/v1/technician/positions/{position}/reopen", json={},
                    headers=_tech(betrieb, tech, if_match=_order_read(client, betrieb, order["id"])["version"])))
    version = _order_read(client, betrieb, order["id"])["version"]

    _clock(client, betrieb, tech, position)  # never refused

    assert _chosen(client, betrieb, order["id"]) == [None]
    assert db_session.scalar(select(ServiceOrderTimeToBill)) is None
    (entry,) = _reopened_by_clock(client, betrieb, order["id"])
    assert entry["before"] == {"positionId": position, "text": "Bremsen", "choice": "counted", "minutes": "37.00"}
    assert entry["after"] == {"positionId": position, "text": "Bremsen", "event": "clock_started"}
    # A clock never moves the order's version (KAN-814), this one neither.
    assert _order_read(client, betrieb, order["id"])["version"] == version
    # The desk chooses again at the close.
    _ok(_choose(client, betrieb, order["id"], position, "offered"))


def test_a_clock_stopped_after_a_choice_made_while_it_ran_reopens_it(client, db_session, betrieb, tech):
    order, (position,) = _running(client, db_session, betrieb, tech)
    _ok(_choose(client, betrieb, order["id"], position, "offered"))

    _ok(client.post(f"/v1/technician/clocks/{_running_clock_id(db_session, position)}/stop", json={},
                    headers=_tech(betrieb, tech)))

    assert _chosen(client, betrieb, order["id"]) == [None]
    (entry,) = _reopened_by_clock(client, betrieb, order["id"])
    assert entry["after"]["event"] == "clock_stopped"


def test_his_next_start_elsewhere_reopens_the_choice_of_the_position_his_clock_left(client, db_session, betrieb, tech):
    order, (first, second) = _running(client, db_session, betrieb, tech, positions=2)
    _ok(_choose(client, betrieb, order["id"], first, "offered"))

    _clock(client, betrieb, tech, second)

    assert _chosen(client, betrieb, order["id"]) == [None, None]
    (entry,) = _reopened_by_clock(client, betrieb, order["id"])
    assert entry["after"] == {"positionId": first, "text": "Arbeit 0", "event": "clock_stopped"}


def test_done_ending_a_clock_that_ran_after_the_choice_reopens_it(client, db_session, betrieb, tech):
    order, (position,) = _running(client, db_session, betrieb, tech)
    _ok(_choose(client, betrieb, order["id"], position, "offered"))

    _done(client, betrieb, tech, order["id"], position)

    assert _chosen(client, betrieb, order["id"]) == [None]
    assert [e["after"]["event"] for e in _reopened_by_clock(client, betrieb, order["id"])] == ["clock_stopped"]


def test_the_customers_stop_ending_a_clock_after_the_choice_reopens_it(client, db_session, betrieb, tech):
    order, (position,) = _running(client, db_session, betrieb, tech)
    job_id = order["jobs"][0]["id"]
    _ok(_choose(client, betrieb, order["id"], position, "offered"))

    _ok(client.post(f"/v1/service-orders/{order['id']}/answers",
                    json={"channel": "desk", "jobs": [{"jobId": job_id, "result": "declined", "note": "Abbruch",
                                                        "hoursBilled": True}]},
                    headers=headers(betrieb, if_match=_order_read(client, betrieb, order["id"])["version"])), 201)

    assert _chosen(client, betrieb, order["id"]) == [None]
    assert [e["after"]["event"] for e in _reopened_by_clock(client, betrieb, order["id"])] == ["clock_stopped"]


def test_a_choice_made_after_the_clock_stopped_stays(client, db_session, betrieb, tech):
    """Only clocking after the choice reopens it: a stopped clock and a later choice are the
    ordinary close."""

    order = _worked(client, db_session, betrieb, tech, minutes=37)
    position = _labour(order)[0]["id"]
    _ok(_choose(client, betrieb, order["id"], position, "counted"))

    assert _chosen(client, betrieb, order["id"])[0]["minutes"] == "37.00"
    assert _reopened_by_clock(client, betrieb, order["id"]) == []


def test_a_unit_change_of_a_position_with_a_chosen_time_is_refused_like_a_quantity_change(
    client, db_session, betrieb, tech
):
    order = _worked(client, db_session, betrieb, tech, minutes=37, hours="1.5")
    position = _labour(order)[0]["id"]
    _ok(_choose(client, betrieb, order["id"], position, "counted"))
    _ok(client.post(f"/v1/technician/positions/{position}/reopen", json={},
                    headers=_tech(betrieb, tech, if_match=_order_read(client, betrieb, order["id"])["version"])))
    # The location now shows labour time in work units (ruling 183).
    work_units(db_session, betrieb, 12)
    current = _order_read(client, betrieb, order["id"])

    # The same quantity sent again would be kept in work units.
    changed = client.patch(f"/v1/service-orders/{order['id']}/positions/{position}", json={"time": "1.5"},
                           headers=headers(betrieb, if_match=current["version"]))

    assert changed.status_code == 409 and _reason(changed) == "service_order_position_time_to_bill_chosen"
    db_session.expire_all()
    kept = db_session.scalar(select(ServiceOrderPosition).where(ServiceOrderPosition.id == uuid.UUID(position)))
    assert kept is not None and kept.time_unit.value == "hours"


def test_a_change_of_the_work_units_per_hour_alone_is_refused_too(client, db_session, betrieb, tech):
    work_units(db_session, betrieb, 12)
    order = _worked(client, db_session, betrieb, tech, minutes=37, hours="18")
    position = _labour(order)[0]["id"]
    _ok(_choose(client, betrieb, order["id"], position, "counted"))
    _ok(client.post(f"/v1/technician/positions/{position}/reopen", json={},
                    headers=_tech(betrieb, tech, if_match=_order_read(client, betrieb, order["id"])["version"])))
    set_setting(db_session, betrieb.id, WORK_UNITS_PER_HOUR_KEY, Decimal(10))
    current = _order_read(client, betrieb, order["id"])

    changed = client.patch(f"/v1/service-orders/{order['id']}/positions/{position}", json={"time": "18"},
                           headers=headers(betrieb, if_match=current["version"]))

    assert changed.status_code == 409 and _reason(changed) == "service_order_position_time_to_bill_chosen"


def test_without_a_choice_the_same_quantity_follows_the_unit_in_force(client, db_session, betrieb, tech):
    """The lock is the choice's: without one, nothing new is refused (check 48 unchanged)."""

    order = _worked(client, db_session, betrieb, tech, minutes=37, hours="1.5")
    position = _labour(order)[0]["id"]
    _ok(client.post(f"/v1/technician/positions/{position}/reopen", json={},
                    headers=_tech(betrieb, tech, if_match=_order_read(client, betrieb, order["id"])["version"])))
    set_setting(db_session, betrieb.id, WORK_UNITS_PER_HOUR_KEY, Decimal(12))
    set_setting(db_session, betrieb.id, TIME_UNIT_KEY, "work_units")
    current = _order_read(client, betrieb, order["id"])

    changed = client.patch(f"/v1/service-orders/{order['id']}/positions/{position}", json={"time": "1.5"},
                           headers=headers(betrieb, if_match=current["version"]))

    assert changed.status_code == 200, changed.text
