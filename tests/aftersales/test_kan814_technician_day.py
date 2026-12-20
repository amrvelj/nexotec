"""KAN-814 part 4a: what the technician's phone reads — P1 «Meine Arbeiten» (`GET
/v1/technician/today`), the search over the cars in the house (`GET /v1/technician/jobs?q=`,
criterion 1) and the plate on P2 (`GET /v1/technician/jobs/{id}`).

Plates (ADR-361 superseding ADR-085; Anto, 2026-12-11; KAN-1129 PR-4c): every order's car shows its
current plate in the caller's group's register, in the house or not, whatever the order's state —
never another group's. Reading it is a plain read: no audit row, no per-user limit. The search
alone stays with the cars in the house."""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, update

from app.aftersales.models.order_planning import OrderBookingKind, OrderBookingStatus, ServiceOrderBooking
from app.aftersales.models.service_order import ServiceOrder, ServiceOrderState
from app.aftersales.services import booking_releases, clocks, workshop_read
from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole
from app.core.relative_dates import session_zone
from app.planning.models.resource import Resource
from app.planning.services import lists, resources
from tests.aftersales.planner_support import Planner, make_planner
from tests.aftersales.service_order_support import (
    Betrieb,
    add_job,
    add_position,
    create_order,
    headers,
    labour_by_time,
    make_betrieb,
    make_contact,
    new_order,
)
from tests.plate_support import seed_plate


@pytest.fixture()
def betrieb(client, db_session) -> Betrieb:
    return make_betrieb(client, db_session)


@pytest.fixture()
def planner(client, db_session, betrieb) -> Planner:
    return make_planner(client, db_session, betrieb)


def at(hour: int, minute: int = 0, *, days: int = 0) -> dt.datetime:
    day = dt.datetime.now(session_zone()).date() + dt.timedelta(days=days)
    return dt.datetime.combine(day, dt.time(hour, minute), tzinfo=session_zone()).astimezone(dt.UTC)


@pytest.fixture(autouse=True)
def clock_at(monkeypatch):
    """A start happens at 08:07 Swiss time today, whatever the hour the suite runs."""

    monkeypatch.setattr(clocks, "utcnow", lambda: at(8, 7))


def _ok(response, status: int = 200):
    assert response.status_code == status, response.text
    return response.json()


def _user(db, resource_id: uuid.UUID) -> uuid.UUID:
    user_id = db.get(Resource, resource_id).user_id
    assert user_id is not None
    return user_id


def _tech(betrieb, user_id: uuid.UUID) -> dict[str, str]:
    return headers(betrieb, AccessRole.TECHNICIAN, user_id=user_id)


def _order(client, db_session, betrieb, *, plate: str | None, arrive: bool = True, job: str = "Service") -> dict:
    """An accepted order of one job with a labour position; its car carries `plate` and is
    received unless said otherwise."""

    order = new_order(client, db_session, betrieb)
    if plate is not None:
        seed_plate(db_session, vehicle_id=uuid.UUID(order["vehicleId"]), group_id=betrieb.group_id, plate=plate,
                   recording_tenant_id=betrieb.id)
        db_session.commit()
    order = add_job(client, betrieb, order, job)
    job_id = order["jobs"][0]["id"]
    order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "1.5", text="Arbeit")), 201)
    order = _ok(client.post(f"/v1/service-orders/{order['id']}/answers",
                            json={"channel": "desk", "jobs": [{"jobId": job_id, "result": "accepted"}]},
                            headers=headers(betrieb, if_match=order["version"])), 201)
    if arrive:
        order = _ok(client.post(f"/v1/service-orders/{order['id']}/arrival", json={"mileage": 42_000},
                                headers=headers(betrieb, if_match=order["version"])), 201)
    return order


def _book(client, betrieb, order: dict, workplace, people, starts: dt.datetime, ends: dt.datetime) -> dict:
    return _ok(client.post(
        f"/v1/service-orders/{order['id']}/jobs/{order['jobs'][0]['id']}/bookings",
        json={"workplaceId": str(workplace), "personIds": [str(p) for p in people],
              "startsAt": starts.isoformat(), "endsAt": ends.isoformat(), "confirmedWarnings": []},
        headers=headers(betrieb, if_match=order["version"]),
    ), 201)


def _labour_id(order: dict) -> str:
    return next(p["id"] for p in order["jobs"][0]["positions"] if p["kind"] == "labour_time")


# The entity type of the plate-read audit rows the removed guard wrote (KAN-1129: none since).
FORMER_PLATE_READ_ENTITY_TYPE = "vehicle_plate_history"


# Another dealer group's register holds a newer plate for the same car: were the read not scoped
# to the caller's group, this one would win as «the newest of two».
FOREIGN_PLATE = "GE 999001"


def _foreign_plate(db, order: dict) -> None:
    seed_plate(db, vehicle_id=uuid.UUID(order["vehicleId"]), group_id=uuid.uuid4(), plate=FOREIGN_PLATE,
               valid_from=dt.date(2024, 1, 1))


def _plate_reads(db, actor: uuid.UUID) -> list[AuditEvent]:
    db.expire_all()
    return list(db.scalars(select(AuditEvent).where(
        AuditEvent.entity_type == FORMER_PLATE_READ_ENTITY_TYPE, AuditEvent.actor_id == actor,
    )))


def _today(client, betrieb, user_id) -> dict:
    return _ok(client.get("/v1/technician/today", headers=_tech(betrieb, user_id)))


def _search(client, betrieb, user_id, q: str) -> list[dict]:
    return _ok(client.get("/v1/technician/jobs", params={"q": q}, headers=_tech(betrieb, user_id)))


# --- P1: his jobs of today -------------------------------------------------------------------


def test_my_day_lists_the_jobs_planned_for_him_today_with_time_workplace_and_plate(
    client, db_session, betrieb, planner
):
    lea = _user(db_session, planner.lea)
    mine = _order(client, db_session, betrieb, plate="VD 498605", job="Klimaservice")
    _book(client, betrieb, mine, planner.lift_2, [planner.lea], at(7, 30), at(9, 30))
    theirs = _order(client, db_session, betrieb, plate="VD 358352")
    _book(client, betrieb, theirs, planner.lift_1, [planner.max], at(7, 30), at(9, 30))
    tomorrow = _order(client, db_session, betrieb, plate="VD 111111")
    _book(client, betrieb, tomorrow, planner.lift_1, [planner.lea], at(7, 30, days=1), at(9, 30, days=1))

    day = _today(client, betrieb, lea)

    assert day["runningClock"] is None
    assert [card["jobId"] for card in day["jobs"]] == [mine["jobs"][0]["id"]]
    (card,) = day["jobs"]
    assert card["jobName"] == "Klimaservice"
    assert card["orderNumber"] == mine["orderNumber"]
    assert card["plate"] == "VD 498605"
    assert card["carHere"] is True
    assert card["answerState"] == "accepted"
    assert card["stopped"] is False
    assert card["labourOpen"] == 1 and card["labourDone"] == 0
    assert card["myClockRunningSince"] is None
    (slot,) = card["planned"]
    assert dt.datetime.fromisoformat(slot["startsAt"]) == at(7, 30)
    assert dt.datetime.fromisoformat(slot["endsAt"]) == at(9, 30)
    assert slot["workplaceLabel"] == "Bühne 2"


def test_a_plate_on_the_phone_is_shown_and_goes_into_no_audit_log(client, db_session, betrieb, planner):
    lea = _user(db_session, planner.lea)
    order = _order(client, db_session, betrieb, plate="VD 498605")
    _book(client, betrieb, order, planner.lift_2, [planner.lea], at(7, 30), at(9, 30))

    (card,) = _today(client, betrieb, lea)["jobs"]

    assert (card["serviceOrderId"], card["plate"]) == (order["id"], "VD 498605")
    assert _plate_reads(db_session, lea) == []


def test_a_car_not_in_the_house_shows_its_groups_plate_never_another_groups(client, db_session, betrieb, planner):
    """ADR-361 (KAN-1129 PR-4c): a car booked for today but not yet received shows its plate."""

    lea = _user(db_session, planner.lea)
    order = _order(client, db_session, betrieb, plate="VD 498605", arrive=False)
    _foreign_plate(db_session, order)
    _book(client, betrieb, order, planner.lift_2, [planner.lea], at(7, 30), at(9, 30))

    (card,) = _today(client, betrieb, lea)["jobs"]

    assert card["carHere"] is False
    assert card["plate"] == "VD 498605"
    assert FOREIGN_PLATE not in str(card)
    assert _plate_reads(db_session, lea) == []


def test_a_job_he_clocked_today_shows_without_a_plan_and_his_running_clock_is_named(
    client, db_session, betrieb, planner
):
    lea = _user(db_session, planner.lea)
    planned = _order(client, db_session, betrieb, plate="VD 498605", job="Klimaservice")
    _book(client, betrieb, planned, planner.lift_2, [planner.lea], at(10), at(11))
    unplanned = _order(client, db_session, betrieb, plate="VD 358352", job="Bremsen")
    clock = _ok(client.post(f"/v1/technician/positions/{_labour_id(unplanned)}/clock", json={},
                            headers=_tech(betrieb, lea)), 201)["clock"]

    day = _today(client, betrieb, lea)

    # Planned first, the unplanned after.
    assert [card["jobName"] for card in day["jobs"]] == ["Klimaservice", "Bremsen"]
    assert day["runningClock"]["id"] == clock["id"]
    assert day["runningClock"]["jobName"] == "Bremsen"
    running = day["jobs"][1]
    assert running["planned"] == []
    assert dt.datetime.fromisoformat(running["myClockRunningSince"]) == at(8, 7)
    assert running["plate"] == "VD 358352"
    assert day["jobs"][0]["myClockRunningSince"] is None


def test_a_cancelled_order_drops_out(client, db_session, betrieb, planner):
    lea = _user(db_session, planner.lea)
    order = _order(client, db_session, betrieb, plate="VD 498605")
    _book(client, betrieb, order, planner.lift_2, [planner.lea], at(7, 30), at(9, 30))
    db_session.execute(update(ServiceOrder).where(ServiceOrder.id == uuid.UUID(order["id"]))
                       .values(state=ServiceOrderState.CANCELLED))
    db_session.commit()

    assert _today(client, betrieb, lea)["jobs"] == []


def test_a_released_booking_drops_out(client, db_session, betrieb, planner, monkeypatch):
    """Declining the job releases its work not started (check 20; declined at 06:00): the
    projection's row stays, released, and is no longer his day."""

    monkeypatch.setattr(booking_releases, "utcnow", lambda: at(6))
    lea = _user(db_session, planner.lea)
    order = _order(client, db_session, betrieb, plate="VD 498605")
    order = _book(client, betrieb, order, planner.lift_2, [planner.lea], at(7, 30), at(9, 30))
    job_id = order["jobs"][0]["id"]
    _ok(client.post(f"/v1/service-orders/{order['id']}/answers",
                    json={"channel": "desk", "jobs": [{"jobId": job_id, "result": "declined", "note": "Kunde verzichtet"}]},
                    headers=headers(betrieb, if_match=order["version"])), 201)
    db_session.expire_all()
    (row,) = db_session.scalars(select(ServiceOrderBooking).where(
        ServiceOrderBooking.service_order_id == uuid.UUID(order["id"]), ServiceOrderBooking.kind == OrderBookingKind.WORK))
    assert row.status is OrderBookingStatus.RELEASED

    assert _today(client, betrieb, lea)["jobs"] == []


def test_yesterdays_booking_and_clock_are_not_his_day(client, db_session, betrieb, planner, monkeypatch):
    lea = _user(db_session, planner.lea)
    booked = _order(client, db_session, betrieb, plate="VD 498605")
    _book(client, betrieb, booked, planner.lift_2, [planner.lea], at(7, 30, days=-1), at(9, 30, days=-1))
    clocked = _order(client, db_session, betrieb, plate="VD 358352")
    monkeypatch.setattr(clocks, "utcnow", lambda: at(23, 0, days=-1))
    clock = _ok(client.post(f"/v1/technician/positions/{_labour_id(clocked)}/clock", json={},
                            headers=_tech(betrieb, lea)), 201)["clock"]
    monkeypatch.setattr(clocks, "utcnow", lambda: at(23, 50, days=-1))
    _ok(client.post(f"/v1/technician/clocks/{clock['id']}/stop", json={}, headers=_tech(betrieb, lea)))

    assert _today(client, betrieb, lea) == {"runningClock": None, "jobs": []}


def test_a_person_without_a_planner_person_sees_his_clocked_jobs(client, db_session, betrieb):
    tech = betrieb.user_id  # no planner person
    order = _order(client, db_session, betrieb, plate="VD 498605")
    assert _today(client, betrieb, tech) == {"runningClock": None, "jobs": []}
    _ok(client.post(f"/v1/technician/positions/{_labour_id(order)}/clock", json={}, headers=_tech(betrieb, tech)), 201)

    day = _today(client, betrieb, tech)
    assert [card["jobId"] for card in day["jobs"]] == [order["jobs"][0]["id"]]
    assert day["jobs"][0]["planned"] == []


def test_a_job_of_an_order_ready_for_billing_shows_with_its_groups_plate(client, db_session, betrieb, planner):
    """ADR-361 (KAN-1129 PR-4c): an order no longer open still shows its car's plate, on P1 and P2."""

    lea = _user(db_session, planner.lea)
    order = _order(client, db_session, betrieb, plate="VD 498605")
    _foreign_plate(db_session, order)
    _book(client, betrieb, order, planner.lift_2, [planner.lea], at(7, 30), at(9, 30))
    db_session.execute(update(ServiceOrder).where(ServiceOrder.id == uuid.UUID(order["id"]))
                       .values(state=ServiceOrderState.READY_FOR_BILLING))
    db_session.commit()

    (card,) = _today(client, betrieb, lea)["jobs"]
    assert card["carHere"] is True and card["plate"] == "VD 498605"
    job = _ok(client.get(f"/v1/technician/jobs/{order['jobs'][0]['id']}", headers=_tech(betrieb, lea)))
    assert job["orderState"] == ServiceOrderState.READY_FOR_BILLING.value
    assert job["plate"] == "VD 498605"
    assert FOREIGN_PLATE not in str(card) + str(job)
    assert _plate_reads(db_session, lea) == []


def test_another_betriebs_booking_is_not_his_day(client, db_session, betrieb, planner):
    lea = _user(db_session, planner.lea)
    order = _order(client, db_session, betrieb, plate="VD 498605")
    _book(client, betrieb, order, planner.lift_2, [planner.lea], at(7, 30), at(9, 30))
    other = make_betrieb(client, db_session)

    assert _ok(client.get("/v1/technician/today", headers=_tech(other, lea))) == {"runningClock": None, "jobs": []}


# --- the search: the cars in the house by plate or order number (criterion 1) ------------------


def test_the_search_finds_a_car_in_the_house_by_its_plate_spaces_and_case_ignored(client, db_session, betrieb):
    tech = betrieb.user_id
    found = _order(client, db_session, betrieb, plate="VD 498605")
    _order(client, db_session, betrieb, plate="VD 358352")

    (card,) = _search(client, betrieb, tech, "vd 4986")

    assert card["jobId"] == found["jobs"][0]["id"]
    assert card["plate"] == "VD 498605"
    assert card["planned"] == []


def test_the_search_finds_only_the_cars_whose_plate_matches_and_audits_nothing(client, db_session, betrieb):
    tech = betrieb.user_id
    found = _order(client, db_session, betrieb, plate="VD 498605")
    _order(client, db_session, betrieb, plate="VD 358352")

    cards = _search(client, betrieb, tech, "498")

    assert [(card["serviceOrderId"], card["plate"]) for card in cards] == [(found["id"], "VD 498605")]
    assert _plate_reads(db_session, tech) == []


def test_the_search_finds_an_order_by_its_number_and_shows_its_plate(client, db_session, betrieb):
    tech = betrieb.user_id
    order = _order(client, db_session, betrieb, plate="VD 498605")
    _order(client, db_session, betrieb, plate="VD 358352")

    cards = _search(client, betrieb, tech, order["orderNumber"].lower())

    assert [card["serviceOrderId"] for card in cards] == [order["id"]]
    assert cards[0]["plate"] == "VD 498605"
    assert _plate_reads(db_session, tech) == []


def test_a_query_every_order_number_holds_shows_every_car_of_the_house(client, db_session, betrieb):
    """As P1 may: the cars in the house, each with its plate."""

    tech = betrieb.user_id
    first = _order(client, db_session, betrieb, plate="VD 498605")
    second = _order(client, db_session, betrieb, plate="VD 358352")
    prefix = first["orderNumber"][:2]
    assert second["orderNumber"].startswith(prefix)

    cards = _search(client, betrieb, tech, prefix)

    assert {card["plate"] for card in cards} == {"VD 498605", "VD 358352"}
    assert _plate_reads(db_session, tech) == []


def test_the_search_never_finds_a_car_not_in_the_house_nor_a_closed_order(client, db_session, betrieb):
    tech = betrieb.user_id
    _order(client, db_session, betrieb, plate="VD 498605", arrive=False)
    frozen = _order(client, db_session, betrieb, plate="VD 498606")
    db_session.execute(update(ServiceOrder).where(ServiceOrder.id == uuid.UUID(frozen["id"]))
                       .values(state=ServiceOrderState.READY_FOR_BILLING))
    db_session.commit()

    assert _search(client, betrieb, tech, "VD 4986") == []
    assert _plate_reads(db_session, tech) == []


def test_a_cars_other_order_is_not_found_by_its_sister_orders_number(client, db_session, betrieb):
    """A second order for a car in the house joins its stay: a query for one order's number
    finds that order alone; by the plate, both orders of the car are found."""

    tech = betrieb.user_id
    first = _order(client, db_session, betrieb, plate="VD 498605")
    second = _ok(create_order(client, betrieb, make_contact(db_session, betrieb).id, uuid.UUID(first["vehicleId"])), 201)
    second = add_job(client, betrieb, second, "Reifen")
    assert first["orderNumber"] != second["orderNumber"]

    cards = _search(client, betrieb, tech, first["orderNumber"])

    assert [card["serviceOrderId"] for card in cards] == [first["id"]]
    assert {card["serviceOrderId"] for card in _search(client, betrieb, tech, "498605")} == {first["id"], second["id"]}
    assert _plate_reads(db_session, tech) == []


@pytest.mark.parametrize("q", ["", " ", "V"])
def test_a_query_shorter_than_two_letters_answers_nothing(client, db_session, betrieb, q):
    _order(client, db_session, betrieb, plate="VD 498605")
    assert _search(client, betrieb, betrieb.user_id, q) == []
    assert _plate_reads(db_session, betrieb.user_id) == []


def test_the_search_never_crosses_the_betrieb(client, db_session, betrieb):
    _order(client, db_session, betrieb, plate="VD 498605")
    other = make_betrieb(client, db_session)
    assert _search(client, other, other.user_id, "498605") == []


# --- P2: the plate on the job -----------------------------------------------------------------


def test_the_job_shows_its_groups_plate_and_its_actions_do_not(client, db_session, betrieb):
    tech = betrieb.user_id
    order = _order(client, db_session, betrieb, plate="VD 498605")
    _foreign_plate(db_session, order)
    job_id = order["jobs"][0]["id"]

    job = _ok(client.get(f"/v1/technician/jobs/{job_id}", headers=_tech(betrieb, tech)))
    assert job["plate"] == "VD 498605"
    started = _ok(client.post(f"/v1/technician/positions/{_labour_id(order)}/clock", json={},
                              headers=_tech(betrieb, tech)), 201)
    assert started["job"]["plate"] is None
    assert FOREIGN_PLATE not in str(job) + str(started)
    assert _plate_reads(db_session, tech) == []


def test_the_job_of_a_car_not_here_shows_its_groups_plate_never_another_groups(client, db_session, betrieb):
    """ADR-361 (KAN-1129 PR-4c): P2 heads with the plate before the car is received."""

    tech = betrieb.user_id
    order = _order(client, db_session, betrieb, plate="VD 498605", arrive=False)
    _foreign_plate(db_session, order)
    job = _ok(client.get(f"/v1/technician/jobs/{order['jobs'][0]['id']}", headers=_tech(betrieb, tech)))
    assert job["carHere"] is False
    assert job["plate"] == "VD 498605"
    assert FOREIGN_PLATE not in str(job)
    assert _plate_reads(db_session, tech) == []


def test_the_phones_reads_are_the_technicians_and_the_managers(client, db_session, betrieb):
    for path in ("/v1/technician/today", "/v1/technician/jobs?q=VD"):
        assert client.get(path, headers=headers(betrieb)).status_code == 403  # the desk's role
        assert client.get(path, headers=headers(betrieb, manager=True)).status_code == 200


def test_the_job_shows_everybodys_clocked_and_counted_minutes_per_position(client, db_session, betrieb, planner, monkeypatch):
    """KAN-814 part 4b: P2's «gestempelt» and «angerechnet» — every person's clocks on the position, a
    running one up to now; the counted time with each clock's own factor (ruling 46). Never a price."""

    lea = _user(db_session, planner.lea)
    boss = betrieb.user_id
    half = lists.create_entry(db_session, lists.TECHNICIAN_TYPES, dealership_id=betrieb.id, actor_id=None,
                              name=f"Typ {uuid.uuid4().hex[:6]}", counted_time_factor=Decimal("0.5"))
    resources.create_person(db_session, dealership_id=betrieb.id, actor_id=None, user_id=boss,
                            location_id=betrieb.location_id, technician_type_id=half.id)
    db_session.commit()
    order = _order(client, db_session, betrieb, plate="VD 498605")
    position_id = _labour_id(order)
    monkeypatch.setattr(clocks, "utcnow", lambda: at(8, 0))
    lea_clock = _ok(client.post(f"/v1/technician/positions/{position_id}/clock", json={}, headers=_tech(betrieb, lea)), 201)
    _ok(client.post(f"/v1/technician/positions/{position_id}/clock", json={}, headers=_tech(betrieb, boss)), 201)
    monkeypatch.setattr(clocks, "utcnow", lambda: at(8, 30))
    _ok(client.post(f"/v1/technician/clocks/{lea_clock['clock']['id']}/stop", json={}, headers=_tech(betrieb, lea)))
    monkeypatch.setattr(workshop_read, "utcnow", lambda: at(9, 0))

    job = _ok(client.get(f"/v1/technician/jobs/{order['jobs'][0]['id']}", headers=_tech(betrieb, lea)))

    (labour,) = [p for p in job["positions"] if p["kind"] == "labour_time"]
    # Lea 08:00–08:30 without a factor; the other 08:00–now (09:00) at a factor of 0.5.
    assert Decimal(labour["clockedMinutes"]) == Decimal(30 + 60)
    assert Decimal(labour["countedMinutes"]) == Decimal(30 + 30)

    # KAN-814 part 4c: the desk's «Arbeit & Zeit» shows each clock's own factor («zählt 50 %»).
    desk = _ok(client.get(f"/v1/service-orders/{order['id']}/clocks", headers=headers(betrieb)))
    assert sorted((c["countedTimeFactor"] or "none") for c in desk) == ["0.50", "none"]
