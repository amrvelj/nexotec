"""KAN-1873: who is away, as every colleague of the Betrieb reads it."""

import datetime as dt

from app.core.auth import AccessRole
from app.core.person_day import DayPart
from app.platform.identity.models.user import User, UserStatus
from app.platform.identity.models.user_location import UserLocation
from app.platform.organisation.models.dealership import Location
from tests.worktime.test_kan1873_absences_api import ask, reason
from tests.worktime_absence_support import FRI, THU
from tests.worktime_support import Betrieb

WITHHELD = {"name": None, "nameTranslations": None, "colour": None}
MAY = {"from": "2027-05-01", "to": "2027-05-31"}


def away(garage, who, *, status=200, role=AccessRole.SALES, **params):
    answer = ask(garage, who, "GET", "away", params={**MAY, **params}, status=status, role=role)
    return {person["userLabel"]: person["days"] for person in answer["items"]} if status == 200 else answer


def test_a_colleague_reads_that_somebody_is_away_and_what_is_open_to_all(garage):
    g = garage
    g.enter(g.marco, "sickness", THU, FRI)
    g.enter(g.sandra, "vocational_school", THU)
    g.enter(g.sandra, "holidays", FRI)
    seen = away(g, g.beat)
    assert [(day["day"], day["label"], day["state"]) for day in seen["Marco Rossi"]] == [
        ("2027-05-06", WITHHELD, "approved"), ("2027-05-07", WITHHELD, "approved")
    ]
    # Her holidays wait for a decision: nobody else's business yet.
    [school] = seen["Sandra Meier"]
    assert (school["label"]["name"], school["label"]["colour"]) == ("Berufsschule", "blue")
    assert set(school) == {"day", "part", "startsAt", "endsAt", "state", "label"}
    assert "Beat Keller" not in seen

    assert away(g, g.marco)["Marco Rossi"][0]["label"]["name"] == "Krankheit"
    assert away(g, g.sandra)["Marco Rossi"][0]["label"]["name"] == "Krankheit"
    assert [day["state"] for day in away(g, g.boss)["Sandra Meier"]] == ["approved", "requested"]


def test_parts_series_and_the_single_day_that_takes_its_place(garage):
    g = garage
    tuesday = dt.date(2027, 5, 4)
    g.enter(g.marco, "vocational_school", tuesday, dt.date(2027, 6, 29), weekdays=[2])
    g.enter(g.marco, "sickness", dt.date(2027, 5, 11))
    g.enter(g.marco, "sickness", THU, part=DayPart.HOURS, starts_at=dt.time(8), ends_at=dt.time(10))
    days = away(g, g.beat)["Marco Rossi"]
    assert [(day["day"][-2:], day["label"]["name"]) for day in days] == [
        ("04", "Berufsschule"), ("06", None), ("11", None), ("18", "Berufsschule"), ("25", "Berufsschule")
    ]
    assert (days[1]["part"], days[1]["startsAt"], days[1]["endsAt"]) == ("hours", "08:00:00", "10:00:00")


def test_a_request_does_not_hide_the_series_from_a_colleague(garage):
    g = garage
    g.enter(g.marco, "vocational_school", dt.date(2027, 5, 4), dt.date(2027, 5, 11), weekdays=[2])
    g.enter(g.marco, "holidays", dt.date(2027, 5, 4))
    assert [day["day"] for day in away(g, g.beat)["Marco Rossi"]] == ["2027-05-04", "2027-05-11"]


def test_only_the_people_of_one_location(client, db_session, garage):
    g = garage
    second = Location(tenant_id=g.id, code="WIN", name="Filiale", is_active=True)
    db_session.add(second)
    db_session.flush()
    for who, seat in ((g.marco, g.seat), (g.beat, second.id)):
        db_session.query(UserLocation).filter_by(user_id=who.user_id).delete()
        db_session.add(UserLocation(user_id=who.user_id, location_id=seat, is_primary=True))
        g.enter(who, "sickness")
    assert set(away(g, g.sandra)) == {"Marco Rossi", "Beat Keller"}
    assert set(away(g, g.sandra, locationId=str(second.id))) == {"Beat Keller"}
    foreign = Betrieb(client, db_session).seat
    assert reason(away(g, g.sandra, locationId=str(foreign), status=422)) == "unknown_location"


def test_at_most_two_months_at_once(garage):
    g = garage
    away(g, g.beat, to="2027-07-01")
    assert reason(away(g, g.beat, to="2027-07-02", status=422)) == "worktime_absence_period_invalid"
    away(g, g.beat, to="2027-04-30", status=422)


def test_somebody_who_left_is_not_listed(garage):
    g = garage
    g.enter(g.marco, "sickness")
    g.db.get(User, g.marco.user_id).status = UserStatus.DEACTIVATED
    g.db.commit()
    assert away(g, g.beat) == {}
    # Their manager still reads what was.
    assert len(ask(g, g.boss, "GET", f"people/{g.marco.user_id}/absences")["items"]) == 1
