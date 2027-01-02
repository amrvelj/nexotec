"""KAN-1882 (FR-Z-27): Betriebsferien, entered in Verwaltung, propose the people's holidays; a manager enters
them, again after the days were moved, and withdraws them. The closure is platform's, the absences
worktime's, each in its own transaction (ADR-047)."""

import datetime as dt
import uuid

import pytest
from sqlalchemy import event, select
from sqlalchemy.exc import IntegrityError

from app.core.auth import AccessRole, Principal, get_current_principal
from app.main import app
from app.platform.identity.models.user import User, UserStatus
from app.platform.organisation.models.dealership import Location
from app.platform.organisation.models.location_schedule import ClosureKind, LocationClosure
from app.worktime.models.absence import AbsenceState, WorktimeAbsence
from app.worktime.models.category import WorktimeAbsenceCategory
from app.worktime.services import absences
from app.worktime.services.absence_periods import PeriodEntry
from app.worktime.services.absences import Actor
from tests.identity_support import create_dealership
from tests.platform.test_kan204_locations import seed_holiday_calendars
from tests.token_support import dealer_group_of
from tests.worktime_absence_support import TODAY, Garage
from tests.worktime_support import add_pattern, add_person, headers_of

MON, FRI, SUN = dt.date(2027, 7, 19), dt.date(2027, 7, 23), dt.date(2027, 7, 25)
WEEK = dt.timedelta(days=7)


class Closing(Garage):
    """Marco works five days, Sandra Meier four, nobody knows Beat's hours; the manager works five."""

    def __init__(self, client, db):
        super().__init__(client, db)
        for actor, name, days in ((self.marco, "Marco Rossi", 5), (self.sandra, "Sandra Meier", 4), (self.boss, "Boss", 5)):
            person = add_person(db, self.id, actor.user_id, name)
            add_pattern(db, person, valid_from=dt.date(2027, 1, 4), weekdays=range(1, days + 1))
        db.commit()
        self.closure = self.close(MON, SUN)

    def close(self, first, last, kind=ClosureKind.COMPANY_HOLIDAYS, location_id=None) -> uuid.UUID:
        row = LocationClosure(
            location_id=location_id or self.seat, starts_on=first, ends_on=last, reason="Sommerferien", kind=kind
        )
        self.db.add(row)
        self.db.commit()
        return row.id

    def move(self, first, last):
        row = self.db.get(LocationClosure, self.closure)
        row.starts_on, row.ends_on = first, last
        self.db.commit()

    def path(self, closure_id=None, tail=""):
        return f"closures/{closure_id or self.closure}/holidays{tail}"

    def read(self):
        return self.call("GET", self.path())

    def post(self, *actors, kind="holidays", **kw):
        return self.call("POST", self.path(), self.body(*actors, kind=kind), **kw)

    def body(self, *actors, kind="holidays"):
        return {"categoryId": str(self.kinds[kind]), "userIds": [str(actor.user_id) for actor in actors]}

    def withdraw(self, **kw):
        return self.call("POST", self.path(tail="/withdrawal"), **kw)

    def rows(self, actor=None) -> list[WorktimeAbsence]:
        self.db.expire_all()
        stmt = select(WorktimeAbsence).where(WorktimeAbsence.tenant_id == self.id).order_by(WorktimeAbsence.id)
        return [row for row in self.db.scalars(stmt) if actor is None or row.user_id == actor.user_id]


@pytest.fixture()
def garage(client, db_session, monkeypatch):
    monkeypatch.setattr(absences, "today", lambda: TODAY)
    return Closing(client, db_session)


def states(answer) -> dict[str, tuple[str | None, str]]:
    return {person["userLabel"].split()[0]: (person["days"], person["state"]) for person in answer["people"]}


def boss_name(garage) -> str:
    user = garage.db.get(User, garage.boss_id)
    return f"{user.first_name} {user.last_name}"


def test_five_and_four_days(garage):
    """The ticket's criterion, with the closure entered in Verwaltung as the page does."""

    g = garage
    closed = g.client.post(
        f"/v1/dealerships/{g.id}/locations/{g.seat}/closures",
        json={"kind": "company_holidays", "startsOn": "2027-10-04", "endsOn": "2027-10-10", "reason": "Herbst"},
        headers=headers_of(g.id, manager=True, user_id=g.boss_id),
    )
    assert closed.status_code == 201, closed.text
    path = g.path(closed.json()["id"])
    proposed = g.call("GET", path)
    assert (proposed["name"], proposed["firstDay"], proposed["lastDay"]) == ("Herbst", "2027-10-04", "2027-10-10")
    assert proposed["locationLabel"] == g.db.get(Location, g.seat).name
    assert proposed["categoryId"] == str(g.kinds["holidays"])
    assert [category["name"] for category in proposed["categories"]] == ["Ferien"]
    first = boss_name(g).split()[0]
    assert states(proposed) == {
        "Marco": ("5", "not_entered"), "Sandra": ("4", "not_entered"), "Beat": (None, "no_pattern"),
        first: ("5", "not_entered"),
    }
    assert g.rows() == []

    entered = g.call("POST", path, g.body(g.marco, g.sandra))
    assert (states(entered)["Marco"], states(entered)["Sandra"]) == (("5", "entered"), ("4", "entered"))
    assert (states(entered)["Beat"], states(entered)[first]) == ((None, "no_pattern"), ("5", "not_entered"))
    ids = {person["userLabel"]: person["absenceId"] for person in entered["people"]}
    his = g.call("GET", f"absences/{ids['Marco Rossi']}")
    assert (his["state"], his["category"]["name"], his["days"]) == ("approved", "Ferien", "5")
    assert (his["firstDay"], his["lastDay"], his["part"]) == ("2027-10-04", "2027-10-10", "whole")
    assert his["enteredByName"] == his["decidedByName"] == boss_name(g)
    assert g.stated() == [("approved", "entered", "approved", 1)] * 2
    assert [entry.occasion.value for entry in g.history()] == ["entered"] * 2
    assert len(g.audits("worktime_absence")) == 2


def test_a_public_holiday_and_a_free_day_inside_take_no_holiday(garage):
    calendars = seed_holiday_calendars(garage.db).values()
    garage.db.get(Location, garage.seat).holiday_calendar_id = next(c.id for c in calendars if c.canton == "ZH")
    # The week of Auffahrt (Thursday), with the Friday free.
    garage.move(dt.date(2027, 5, 3), dt.date(2027, 5, 7))
    garage.close(dt.date(2027, 5, 7), dt.date(2027, 5, 7), ClosureKind.EXTRA_FREE_DAY)
    found = states(garage.read())
    assert (found["Marco"][0], found["Sandra"][0]) == ("3", "3")


def test_repeating_enters_nobody_twice(garage):
    g = garage
    once = g.post(g.marco, g.sandra)
    before = g.traces()
    assert g.post(g.marco, g.sandra, g.marco) == once
    assert (g.traces(), len(g.rows())) == (before, 2)
    # Somebody ticked later joins them.
    assert states(g.post(g.beat))["Beat"] == (None, "entered")
    assert len(g.rows()) == 3


def test_the_same_key_answers_the_same(garage):
    g = garage
    key = {"Idempotency-Key": str(uuid.uuid4())}
    first = g.post(g.marco, **key)
    g.withdraw()
    assert g.post(g.marco, **key) == first
    assert [row.state for row in g.rows()] == [AbsenceState.WITHDRAWN]


def test_the_table_takes_one_approved_absence_per_person_and_closure(garage):
    g = garage
    g.post(g.marco)
    [row] = g.rows()
    # Withdrawn ones do not count; other days do not help.
    copy = {column.key: getattr(row, column.key) for column in WorktimeAbsence.__table__.columns if column.key != "id"}
    g.db.add(WorktimeAbsence(**{**copy, "state": AbsenceState.WITHDRAWN}))
    g.db.flush()
    with pytest.raises(IntegrityError, match="uq_worktime_absence_closure_user"), g.db.begin_nested():
        g.db.add(WorktimeAbsence(**{**copy, "first_day": MON + WEEK, "last_day": SUN + WEEK}))
        g.db.flush()


def test_the_managers_own_holidays_wait_for_nobody(garage):
    """Beside a second manager too, who would have to approve a request of theirs."""

    g = garage
    g.employee("Peter", "Keller", isDealerManager=True)
    g.post(g.boss)
    [row] = g.rows(g.boss)
    assert (row.state, row.decided_by) == (AbsenceState.APPROVED, g.boss_id)


def test_moved_dates_move_those_who_are_named(garage):
    g = garage
    g.post(g.marco, g.sandra)
    g.move(MON + WEEK, SUN + WEEK)
    found = states(g.read())
    assert (found["Marco"], found["Sandra"]) == (("5", "differs"), ("4", "differs"))
    after = states(g.post(g.marco))
    assert (after["Marco"][1], after["Sandra"][1]) == ("entered", "differs")
    [his], [hers] = g.rows(g.marco), g.rows(g.sandra)
    assert (his.first_day, his.last_day, his.version) == (MON + WEEK, SUN + WEEK, 2)
    assert (hers.first_day, hers.version) == (MON, 1)
    assert g.stated()[-1] == ("changed", "changed", "approved", 2)
    last = g.audits("worktime_absence")[-1]
    assert (last.before["period"]["firstDay"], last.after["period"]["firstDay"]) == ("2027-07-19", "2027-07-26")


def test_who_is_away_already_is_left_out(garage):
    g = garage
    own = g.enter(g.marco, first=FRI, last=FRI + WEEK)
    assert states(g.read())["Marco"] == ("5", "already_away")
    before = g.traces()
    assert states(g.post(g.marco))["Marco"][1] == "already_away"
    assert (g.traces(), [row.id for row in g.rows()]) == (before, [own.id])

    # Entered, and the new days are taken: they keep the old ones.
    g.post(g.sandra)
    g.enter(g.boss, first=MON + WEEK, of=g.sandra)
    g.move(MON + WEEK, SUN + WEEK)
    found = g.post(g.sandra)
    [hers] = [person for person in found["people"] if person["userId"] == str(g.sandra.user_id)]
    assert (hers["state"], hers["absenceId"] is not None) == ("already_away", True)
    assert g.rows(g.sandra)[0].first_day == MON


def test_a_weekly_absence_is_in_nobodys_way(garage):
    g = garage
    g.enter(g.boss, "vocational_school", TODAY, FRI + WEEK, of=g.marco, weekdays=[2])
    assert states(g.post(g.marco))["Marco"] == ("5", "entered")


def test_works_through(garage):
    """Cancelled by the superior afterwards, the person has no holidays and may be named again."""

    g = garage
    g.post(g.marco)
    g.act(absences.withdraw, g.sandra, g.rows()[0])
    assert states(g.read())["Marco"] == ("5", "not_entered")
    assert states(g.post(g.marco))["Marco"] == ("5", "entered")
    assert [row.state.value for row in g.rows()] == ["withdrawn", "approved"]


def test_an_asked_change_is_decided_first(garage):
    g = garage
    g.post(g.marco, g.sandra)
    row = g.rows(g.marco)[0]
    g.act(absences.ask_change, g.marco, row, entry=None)
    g.move(MON + WEEK, SUN + WEEK)
    before = g.traces()
    assert states(g.post(g.marco))["Marco"] == ("5", "change_asked")
    assert g.traces() == before
    answer = g.withdraw()
    assert answer == {"withdrawn": 1, "left": [{"userId": str(g.marco.user_id), "userLabel": "Marco Rossi"}]}
    assert [row.state.value for row in (*g.rows(g.marco), *g.rows(g.sandra))] == ["approved", "withdrawn"]


def test_ill_during_the_betriebsferien_is_no_longer_theirs(garage):
    """Given another kind that takes no holidays, the absence is not taken away with the closure's."""

    g = garage
    g.post(g.marco)
    row = g.rows()[0]
    g.act(absences.change, g.sandra, row, entry=g.entry("sickness", MON, SUN))
    assert states(g.read())["Marco"] == ("5", "already_away")
    assert g.withdraw() == {"withdrawn": 0, "left": []}
    assert g.rows()[0].state is AbsenceState.APPROVED


def test_withdrawal_and_again(garage):
    g = garage
    g.post(g.marco, g.sandra)
    own = g.enter(g.marco, first=MON + 2 * WEEK)
    assert g.withdraw() == {"withdrawn": 2, "left": []}
    assert g.stated()[-2:] == [("cancelled", "cancelled", "withdrawn", 2)] * 2
    assert {row.id for row in g.rows() if row.state is not AbsenceState.WITHDRAWN} == {own.id}
    before = g.traces()
    assert g.withdraw() == {"withdrawn": 0, "left": []}
    assert g.traces() == before
    assert states(g.read())["Marco"] == ("5", "not_entered")


@pytest.mark.parametrize("became", ["deleted", "a free day"])
def test_the_closure_is_gone_and_the_holidays_can_still_go(garage, became):
    g = garage
    g.post(g.marco)
    closure = g.db.get(LocationClosure, g.closure)
    if became == "deleted":
        g.db.delete(closure)
    else:
        closure.kind = ClosureKind.EXTRA_FREE_DAY
    g.db.commit()
    if became == "deleted":
        g.refused("GET", g.path(), None, 404, "worktime_closure_not_found")
    else:
        # KAN-1918: the free day still names whose holidays stand, so that its removal can ask about them.
        # A free day takes no holiday day any more; the absence entered from it still stands.
        assert states(g.read()) == {"Marco": ("0", "entered")}
    g.refused("POST", g.path(), g.body(g.marco), 404, "worktime_closure_not_found")
    assert g.withdraw()["withdrawn"] == 1
    g.refused("GET", g.path(), None, 404, "worktime_closure_not_found")
    # Nothing is left of either: there is no such closure.
    g.refused("POST", g.path(tail="/withdrawal"), None, 404, "worktime_closure_not_found")


def test_a_free_day_from_which_nobody_was_entered_is_no_closure_of_holidays(garage):
    """KAN-1918: only Betriebsferien that became a free day with holidays still entered are read."""

    g = garage
    free = g.close(MON + 4 * WEEK, MON + 4 * WEEK, kind=ClosureKind.EXTRA_FREE_DAY)
    g.refused("GET", g.path(free), None, 404, "worktime_closure_not_found")
    g.refused("POST", g.path(free), g.body(g.marco), 404, "worktime_closure_not_found")


def test_somebody_who_left_or_moved_is_still_shown_with_what_was_entered(garage):
    g = garage
    g.post(g.marco, g.sandra)
    g.db.get(User, g.marco.user_id).status = UserStatus.DEACTIVATED
    g.db.commit()
    found = states(g.read())
    assert found["Marco"] == ("5", "entered")
    assert g.withdraw()["withdrawn"] == 2
    assert "Marco" not in states(g.read())


def test_the_people_are_those_of_the_location(garage):
    g = garage
    south = Location(tenant_id=g.id, code="SUED", name="Süd")
    g.db.add(south)
    g.db.commit()
    # Two locations: without a primary one nobody can say which closure is theirs.
    assert g.read()["people"] == []
    lea = Actor(g.employee("Lea", "Süd", primaryLocationId=str(south.id)), is_manager=False)
    max_ = Actor(g.employee("Max", "Sitz", primaryLocationId=str(g.seat)), is_manager=False)
    assert states(g.read()) == {"Max": (None, "no_pattern")}
    details = g.refused("POST", g.path(), g.body(max_, lea), 422, "worktime_closure_not_their_location")
    assert details["userIds"] == [str(lea.user_id)]
    assert g.rows() == []


def test_only_a_category_that_takes_holiday_days(garage):
    g = garage
    g.refused("POST", g.path(), g.body(g.marco, kind="sickness"), 422, "worktime_category_takes_no_holidays")
    g.db.get(WorktimeAbsenceCategory, g.kinds["holidays"]).is_active = False
    g.db.commit()
    g.refused("POST", g.path(), g.body(g.marco), 422, "worktime_category_inactive")
    found = g.read()
    assert (found["categoryId"], found["categories"]) == (None, [])
    assert g.rows() == []


def test_who_is_let_in(garage):
    """A manager of this Betrieb: not the superior, not staff in a support session either, no other Betrieb."""

    g = garage
    g.post(g.marco)
    before = g.traces()
    other = uuid.UUID(create_dealership(g.client))
    url = f"/v1/dealerships/{g.id}/worktime/{g.path()}"
    elsewhere = f"/v1/dealerships/{other}/worktime/{g.path()}"
    acts = (("GET", "", None), ("POST", "", g.body(g.sandra)), ("POST", "/withdrawal", None))

    def answers(base, headers):
        return [g.client.request(method, base + tail, json=body, headers=headers).status_code for method, tail, body in acts]

    assert answers(url, headers_of(g.id, roles={AccessRole.AFTERSALES}, user_id=g.sandra.user_id)) == [403] * 3
    assert answers(url, headers_of(g.id, roles={AccessRole.PLATFORM_ADMIN}, manager=True)) == [404] * 3
    assert answers(url, headers_of(other, manager=True)) == [404] * 3
    assert answers(elsewhere, headers_of(other, manager=True))[::2] == [404] * 2

    principal = Principal(
        user_id=uuid.uuid4(), tenant_id=g.id, group_id=dealer_group_of(g.id), memberships=frozenset({g.id}),
        active_location_id=None, roles=frozenset({AccessRole.PLATFORM_ADMIN}), is_dealer_manager=True,
        amr=frozenset({"pwd", "otp", "mfa"}), mfa=True, acting_for=g.boss_id,
    )
    app.dependency_overrides[get_current_principal] = lambda: principal
    try:
        assert answers(url, {}) == [404] * 3
    finally:
        app.dependency_overrides.pop(get_current_principal, None)
    assert g.traces() == before


def test_one_refusal_enters_nobody(garage):
    """One transaction for all: an unknown person beside a good one leaves nothing."""

    g = garage
    before = g.traces()
    g.refused("POST", g.path(), g.body(g.marco, Actor(uuid.uuid4(), False)), 422, "worktime_closure_not_their_location")
    assert (g.traces(), g.rows()) == (before, [])


def test_the_read_does_not_ask_per_person(garage):
    g = garage

    def queries() -> int:
        seen = []
        hook = lambda *args: seen.append(args[2])
        event.listen(g.db.get_bind(), "before_cursor_execute", hook)
        try:
            g.read()
        finally:
            event.remove(g.db.get_bind(), "before_cursor_execute", hook)
        return len(seen)

    few = queries()
    for number in range(6):
        user_id = g.employee(f"Person{number}", "Muster")
        add_pattern(g.db, add_person(g.db, g.id, user_id, f"Person{number} Muster"), valid_from=dt.date(2027, 1, 4))
    g.db.commit()
    assert len(g.read()["people"]) == 10
    assert queries() <= few


def test_a_shortened_one_differs(garage):
    g = garage
    g.post(g.marco)
    entry = absences.AbsenceEntry(g.kinds["holidays"], PeriodEntry(MON, FRI))
    g.act(absences.change, g.sandra, g.rows()[0], entry=entry)
    assert states(g.read())["Marco"] == ("5", "differs")
