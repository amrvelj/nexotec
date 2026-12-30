"""KAN-1874, the ticket's cases from end to end: entered and approved over worktime's API, delivered by the real
transport, planned over the planner's API."""

import datetime as dt
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.auth import AccessRole
from app.core.permissions import ModuleCode
from app.outbox_drain import drain_pending_events
from app.planning.models.booking import Booking
from app.planning.services import resources
from app.platform.organisation.models.module_entitlement import ModuleEntitlement
from app.worktime.services import absence_facts, absences
from tests import planning_support as p
from tests.worktime_absence_support import FRI, THU, TODAY, Garage
from tests.worktime_support import FULL, ZNUENI, headers_of


class Planned(Garage):
    """The garage with a lift, Stefan Huber and Nico Baumann on the planner, and its grid set."""

    def __init__(self, client, db, engine):
        super().__init__(client, db)
        db.add(ModuleEntitlement(dealership_id=self.id, module=ModuleCode.AFTERSALES))
        self.engine = engine
        place = {"dealership_id": self.id, "actor_id": self.boss_id, "location_id": self.seat}
        self.users = {name: self.employee(*name.split()) for name in ("Stefan Huber", "Nico Baumann")}
        people = {name: resources.create_person(db, user_id=user, **place).id for name, user in self.users.items()}
        self.stefan, self.nico = people["Stefan Huber"], people["Nico Baumann"]
        lifts = [resources.create_workplace(db, name=f"Bühne {n}", **place).id for n in (1, 2)]
        db.commit()
        p.set_setting(db, self.id, "planning.grid_minutes", 15)
        p.set_setting(db, self.id, "planning.slot_minutes", 30)
        self.shop = p.Workshop(self.id, self.seat, self.boss_id, "", *lifts, lea=self.stefan, max=self.nico)

    def ask(self, name, kind, user_id=None):
        """Thursday and Friday, entered by the person or by the user given; delivered."""

        body = {
            "categoryId": str(self.kinds[kind]), "firstDay": THU.isoformat(), "lastDay": FRI.isoformat(), "weekdays": None,
            "excludedDays": [], "part": "whole", "startsAt": None, "endsAt": None, "note": None,
        }
        row = self.call(
            "POST", f"people/{self.users[name]}/absences", body, status=201,
            **headers_of(self.id, roles={AccessRole.TECHNICIAN}, user_id=user_id or self.users[name]),
        )
        self.deliver()
        return row

    def approve(self, row):
        self.call("POST", f"absences/{row['id']}/approval", version=row["version"])
        self.deliver()

    def deliver(self):
        drain_pending_events(sessionmaker(bind=self.engine))
        self.db.expire_all()

    def book(self, *people, lift=None):
        return p.work(
            self.db, self.shop, starts_at=p.at(9, day=THU), ends_at=p.at(10, day=THU),
            resources=[lift or self.shop.lift_1, *people],
        ).booking

    def planner(self, method, path, body=None, version=None, **params):
        return self.client.request(
            method, f"/v1/dealerships/{self.id}/planning/{path}", json=body, params=params,
            headers=headers_of(self.id, roles={AccessRole.AFTERSALES}, version=version, user_id=self.boss_id),
        )

    def replan_on_the_day(self) -> dict[uuid.UUID, dict | None]:
        response = self.planner("GET", "day", locationId=str(self.seat), date=THU.isoformat())
        assert response.status_code == 200, response.text
        return {uuid.UUID(booking["id"]): booking["replan"] for booking in response.json()["bookings"]}


@pytest.fixture()
def garage(client, db_session, engine, monkeypatch):
    monkeypatch.setattr(absences, "today", lambda: TODAY)
    monkeypatch.setattr(absence_facts, "today_in_session_zone", lambda: (TODAY, None))
    return Planned(client, db_session, engine)


def test_a_job_dragged_onto_a_person_on_holiday_warns(garage):
    garage.approve(garage.ask("Stefan Huber", "holidays"))
    job = garage.book(garage.nico)
    onto_stefan = {
        "startsAt": p.at(9, day=THU).isoformat(), "resourceIds": [str(garage.shop.lift_1), str(garage.stefan)],
    }

    warned = garage.planner("PATCH", f"bookings/{job.id}", onto_stefan, version=job.version)

    assert warned.status_code == 422, warned.text
    details = warned.json()["error"]["details"]
    shown = [{"code": "person_absent", "resourceId": str(garage.stefan), "againstBookingId": None}]
    assert (details["reason"], details["warnings"]) == ("planning_warnings_unconfirmed", shown)
    assert "Ferien" not in warned.text
    saved = garage.planner("PATCH", f"bookings/{job.id}", {**onto_stefan, "confirmedWarnings": shown}, version=job.version)
    assert saved.status_code == 200, saved.text
    assert saved.json()["booking"]["replan"] is None


def test_who_is_on_holiday_is_no_candidate_of_that_week(garage):
    """Thursday and Friday off: no hour of them offers Stefan, every other working day does."""

    def offered(day) -> set[str]:
        response = garage.planner(
            "GET", "candidates", locationId=str(garage.seat), startsAt=p.at(9, day=day).isoformat(),
            endsAt=p.at(10, day=day).isoformat(),
        )
        assert response.status_code == 200, response.text
        return {item["label"] for item in response.json()["items"] if not item["requestedAbsence"]}

    week = [THU + dt.timedelta(days=n) for n in range(-3, 2)]
    row = garage.ask("Stefan Huber", "holidays")
    asked = garage.planner(
        "GET", "candidates", locationId=str(garage.seat), startsAt=p.at(9, day=THU).isoformat(),
        endsAt=p.at(10, day=THU).isoformat(),
    ).json()["items"]
    assert {(item["label"], item["requestedAbsence"]) for item in asked} == {("Stefan Huber", True), ("Nico Baumann", False)}
    garage.approve(row)
    both = {"Stefan Huber", "Nico Baumann"}
    assert [offered(day) for day in week] == [both] * 3 + [{"Nico Baumann"}] * 2


def test_the_days_minutes_are_the_pattern_less_unpaid_breaks_less_absences(garage):
    garage.call(
        "POST", f"people/{garage.users['Stefan Huber']}/patterns",
        {"validFrom": "2026-01-05", "stamps": True, "twoWeeks": False, "templateId": None, "days": FULL["days"]},
        version=0, status=201,
    )
    garage.call("POST", "breaks", ZNUENI, status=201)
    garage.approve(garage.ask("Stefan Huber", "holidays"))

    def minutes(day) -> int | None:
        body = garage.planner("GET", "day", locationId=str(garage.seat), date=day.isoformat()).json()
        [his] = [person for person in body["people"] if person["resourceId"] == str(garage.stefan)]
        return his["plannableMinutes"]

    assert [minutes(day) for day in (THU - dt.timedelta(days=1), THU)] == [510 - 20, 0]


def test_sickness_marks_what_was_booked_and_says_nothing_of_it(garage):
    his, stefans = garage.book(garage.nico), garage.book(garage.stefan, lift=garage.shop.lift_2)
    garage.ask("Nico Baumann", "sickness")  # reported by himself: approved at once
    found = garage.replan_on_the_day()
    assert found[stefans.id] is None
    assert (found[his.id]["cause"], found[his.id]["causedByResourceId"]) == ("person_absent", str(garage.nico))
    day = garage.planner("GET", "day", locationId=str(garage.seat), date=THU.isoformat()).json()
    assert "Krank" not in str(day["bookings"]), "why he is away stands with his day, for who plans him"
    [nico] = [person for person in day["people"] if person["resourceId"] == str(garage.nico)]
    assert [away["label"]["name"] for away in nico["absences"]] == ["Krankheit"]


def test_a_request_marks_and_warns_nothing_until_it_is_approved(garage):
    booked = garage.book(garage.stefan)
    row = garage.ask("Stefan Huber", "holidays")
    assert garage.replan_on_the_day() == {booked.id: None}
    second = garage.book(garage.stefan, lift=garage.shop.lift_2)
    assert second.overruled_warnings == ()
    garage.approve(row)
    assert {replan["cause"] for replan in garage.replan_on_the_day().values()} == {"person_absent"}
    rows = garage.db.scalars(select(Booking)).all()
    assert {(row.starts_at, row.ends_at) for row in rows} == {
        (p.at(9, day=THU).astimezone(dt.UTC), p.at(10, day=THU).astimezone(dt.UTC))
    }, "nothing is moved"
