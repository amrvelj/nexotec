"""KAN-1873: absences over the API: request, approve, enter for somebody, change, and who gets a 404."""

import dataclasses
import datetime as dt
import uuid

import pytest
from sqlalchemy import event

from app.core.auth import AccessRole
from app.core.permissions import CAPABILITY_MATRIX, may_write
from app.platform.identity.models.user import User
from app.platform.organisation.models.dealership import Location
from app.worktime.models.category import WorktimeAbsenceCategory
from tests.platform.test_kan204_locations import seed_holiday_calendars
from tests.worktime_absence_support import FRI, THU, TODAY, YESTERDAY, Garage
from tests.worktime_support import Betrieb, add_pattern, add_person, headers_of

TECH, SALES = AccessRole.TECHNICIAN, AccessRole.SALES


@pytest.fixture()
def marcos(garage):
    """Marco works Monday to Friday at a seat with Zurich's holidays."""

    calendars = seed_holiday_calendars(garage.db).values()
    garage.db.get(Location, garage.seat).holiday_calendar_id = next(c.id for c in calendars if c.canton == "ZH")
    person = add_person(garage.db, garage.id, garage.marco.user_id, "Marco Rossi")
    add_pattern(garage.db, person, valid_from=dt.date(2027, 1, 4), weekdays=range(1, 6))
    garage.db.commit()
    return garage


def body(garage: Garage, kind="holidays", first=THU, last=None, **fields) -> dict:
    return {
        "categoryId": str(garage.kinds[kind]), "firstDay": first.isoformat(), "lastDay": (last or first).isoformat(),
        "weekdays": None, "excludedDays": [], "part": "whole", "startsAt": None, "endsAt": None, "note": None, **fields,
    }


def period(garage, first, last=None, **fields) -> dict:
    return {name: value for name, value in body(garage, first=first, last=last, **fields).items() if name not in ("categoryId", "note")}


def ask(garage: Garage, who, method, path, json=None, *, version=None, status=200, role=SALES, params=None, **headers):
    response = garage.client.request(
        method, f"/v1/dealerships/{garage.id}/worktime/{path}", json=json, params=params,
        headers={**headers_of(garage.id, roles={role}, manager=who.is_manager, version=version, user_id=who.user_id), **headers},
    )
    assert response.status_code == status, response.text
    return response.json()


def of(actor) -> str:
    return f"people/{actor.user_id}/absences"


def reason(answer) -> str:
    return answer["error"]["details"]["reason"]


def test_request_and_approval(marcos):
    """The ticket's first criterion, without the message that tells him (slice 1873-6)."""

    g = marcos
    asked = ask(g, g.marco, "POST", of(g.marco), body(g, last=FRI, note="  Tessin "), role=TECH, status=201)
    assert (asked["state"], asked["days"], asked["hint"], asked["note"]) == ("requested", "1", None, "Tessin")
    assert (asked["userLabel"], asked["category"]["name"], asked["version"]) == ("Marco Rossi", "Ferien", 1)
    assert asked["decidedByName"] is None
    assert asked["may"] == {
        "change": True, "withdraw": True, "askChange": False, "askCancellation": False, "withdrawChange": False,
        "decide": False, "decideChange": False,
    }

    path = f"absences/{asked['id']}"
    hers = ask(g, g.sandra, "GET", path)
    assert hers["may"]["decide"] and not hers["may"]["withdraw"]
    approved = ask(g, g.sandra, "POST", f"{path}/approval", version=1)
    assert (approved["state"], approved["decidedByName"], approved["version"]) == ("approved", "Sandra Meier", 2)

    [his] = ask(g, g.marco, "GET", of(g.marco), role=TECH)["items"]
    assert (his["state"], his["decidedByName"]) == ("approved", "Sandra Meier")
    assert his["may"]["askChange"] and not his["may"]["change"]
    assert [(entry["occasion"], entry["actorName"]) for entry in his["history"]] == [
        ("requested", "Marco Rossi"), ("approved", "Sandra Meier")
    ]
    assert his["history"][0]["details"]["category"] == {
        "name": "Ferien", "nameTranslations": {"en": "Holidays", "fr": "Vacances", "it": "Vacanze"},
    }
    assert his["history"][0]["details"]["period"]["lastDay"] == "2027-05-07"


def test_sickness_needs_no_approval(garage):
    ill = ask(garage, garage.marco, "POST", of(garage.marco), body(garage, "sickness", TODAY), role=TECH, status=201)
    assert (ill["state"], ill["decidedByName"]) == ("approved", None)
    # Without a pattern the days are unknown, not zero.
    assert (ill["days"], ill["hint"]) == (None, "hours_unknown")


def test_superior_enters_yesterday(garage):
    g = garage
    ill = ask(g, g.sandra, "POST", of(g.marco), body(g, "sickness", YESTERDAY), status=201)
    assert (ill["state"], ill["enteredByName"], ill["userLabel"]) == ("approved", "Sandra Meier", "Marco Rossi")
    late = ask(g, g.marco, "POST", of(g.marco), body(g, "sickness", YESTERDAY), status=422)
    assert reason(late) == "worktime_absence_in_the_past"


def test_refusal_needs_a_reason(garage):
    g = garage
    row = g.enter(g.marco)
    path = f"absences/{row.id}/refusal"
    assert reason(ask(g, g.sandra, "POST", path, {"reason": "  "}, version=1, status=422)) == "worktime_refusal_reason_required"
    ask(g, g.sandra, "POST", path, {"reason": "x" * 501}, version=1, status=422)
    refused = ask(g, g.sandra, "POST", path, {"reason": "Zwei sind schon weg"}, version=1)
    assert (refused["state"], refused["refusalReason"]) == ("refused", "Zwei sind schon weg")
    assert refused["history"][-1]["details"]["refusalReason"] == "Zwei sind schon weg"
    assert set(refused["may"].values()) == {False}


def test_own_request_cannot_be_decided(garage):
    row = garage.enter(garage.marco)
    answer = ask(garage, garage.marco, "POST", f"absences/{row.id}/approval", version=1, status=403)
    assert reason(answer) == "worktime_absence_own_decision"


def test_without_superior_the_managers_decide(garage):
    g = garage
    row = g.enter(g.beat)
    ask(g, g.sandra, "POST", f"absences/{row.id}/approval", version=1, status=404)
    assert ask(g, g.boss, "POST", f"absences/{row.id}/approval", version=1)["decidedByName"]


def test_change_withdraw_and_a_stale_version(garage):
    g = garage
    path = f"absences/{g.enter(g.marco).id}"
    changed = ask(g, g.marco, "PUT", path, body(g, first=FRI), version=1)
    assert (changed["firstDay"], changed["version"]) == ("2027-05-07", 2)
    ask(g, g.marco, "PUT", path, body(g), version=1, status=409)
    assert ask(g, g.marco, "POST", f"{path}/withdrawal", version=2)["state"] == "withdrawn"
    assert reason(ask(g, g.marco, "PUT", path, body(g), version=3, status=409)) == "worktime_absence_not_open"


def test_a_change_of_an_approved_absence_is_asked_for_and_decided(marcos):
    g = marcos
    row = g.enter(g.sandra, of=g.marco, last=FRI)
    path = f"absences/{row.id}/change-request"
    asked = ask(g, g.marco, "POST", path, {"period": period(g, FRI)}, version=1)
    assert (asked["state"], asked["firstDay"], asked["days"]) == ("approved", "2027-05-06", "1")
    change = asked["openChange"]
    assert (change["period"]["firstDay"], change["days"], change["askedByName"]) == ("2027-05-07", "1", "Marco Rossi")
    assert asked["history"][-1]["details"]["change"]["period"]["firstDay"] == "2027-05-07"
    assert asked["may"]["withdrawChange"] and not asked["may"]["askChange"]
    assert ask(g, g.sandra, "GET", f"absences/{row.id}")["may"]["decideChange"]

    again = ask(g, g.sandra, "POST", f"{path}/refusal", {"reason": "Zu knapp"}, version=2)
    assert (again["openChange"], again["firstDay"]) == (None, "2027-05-06")
    ask(g, g.marco, "POST", path, {"period": period(g, FRI)}, version=3)
    assert ask(g, g.marco, "POST", f"{path}/withdrawal", version=4)["openChange"] is None
    asked = ask(g, g.marco, "POST", path, {"period": None}, version=5)
    assert (asked["openChange"]["period"], asked["openChange"]["days"]) == (None, None)
    done = ask(g, g.sandra, "POST", f"{path}/approval", version=6)
    assert (done["state"], done["openChange"]) == ("withdrawn", None)
    # Falling away is said, never the result of a field left out.
    ask(g, g.marco, "POST", path, {}, version=7, status=422)


def test_a_series_counts_nothing_where_a_single_absence_takes_its_place(marcos):
    g = marcos
    g.enter(g.marco, "vocational_school", dt.date(2027, 5, 4), dt.date(2027, 5, 25), weekdays=[2])
    g.enter(g.marco, "sickness", dt.date(2027, 5, 11))
    rows = ask(g, g.marco, "GET", of(g.marco))["items"]
    assert [(row["category"]["name"], row["days"]) for row in rows] == [("Krankheit", "1"), ("Berufsschule", "3")]


def test_every_field_is_said(garage):
    whole = body(garage)
    for name in whole:
        ask(garage, garage.marco, "POST", of(garage.marco), {k: v for k, v in whole.items() if k != name}, status=422)
    ask(garage, garage.marco, "POST", of(garage.marco), {**whole, "diagnosis": "Grippe"}, status=422)


def test_a_colleague_a_foreign_betrieb_and_staff_find_nothing(client, db_session, garage):
    g = garage
    row = g.enter(g.marco)
    calls = [
        ("GET", of(g.marco), None), ("POST", of(g.marco), body(g)), ("GET", f"absences/{row.id}", None),
        ("PUT", f"absences/{row.id}", body(g)), *((("POST", f"absences/{row.id}/{act}", json)) for act, json in (
            ("withdrawal", None), ("approval", None), ("refusal", {"reason": "nein"}), ("change-request", {"period": None}),
            ("change-request/withdrawal", None), ("change-request/approval", None), ("change-request/refusal", {"reason": "nein"}),
        )),
    ]
    other = Garage(client, db_session)
    staff = {AccessRole.PLATFORM_ADMIN}
    before = g.traces()
    for method, path, json in calls:
        ask(g, g.beat, method, path, json, version=1, status=404)
        url = f"/v1/dealerships/{g.id}/worktime/{path}"
        for headers in (
            headers_of(other.id, manager=True, version=1, user_id=other.boss_id),
            headers_of(g.id, roles=staff, manager=True, version=1, user_id=g.boss_id),
        ):
            assert client.request(method, url, json=json, headers=headers).status_code == 404, (method, path)
        # The other Betrieb's manager under his own address: the id is not his.
        if path.startswith("absences/"):
            ask(other, other.boss, method, path, json, version=1, status=404)
    assert g.traces() == before
    ask(g, g.boss, "GET", f"people/{uuid.uuid4()}/absences", status=404)
    ask(g, g.boss, "GET", f"people/{other.marco.user_id}/absences", status=404)


def test_the_auditor_reads_their_own_and_writes_nothing(garage):
    g = garage
    row = g.enter(g.sandra, of=g.marco)
    read = ask(g, g.marco, "GET", f"absences/{row.id}", role=AccessRole.AUDITOR)
    assert set(read["may"].values()) == {False}
    ask(g, g.marco, "POST", of(g.marco), body(g, first=FRI), role=AccessRole.AUDITOR, status=403)
    ask(g, g.sandra, "POST", f"absences/{row.id}/approval", role=AccessRole.AUDITOR, version=1, status=403)
    for role in set(AccessRole) - {AccessRole.AUDITOR}:
        assert may_write("own_time", roles=frozenset({role}), is_dealer_manager=False)


def test_somebody_elses_absence_asks_the_team_row_and_ones_own_the_own_row(garage, monkeypatch):
    """The same roles hold both rows today; the day they part, each act follows its own."""

    g = garage
    his, hers = g.enter(g.sandra, of=g.marco), g.enter(g.sandra)
    preview = {"categoryId": str(g.kinds["sickness"]), "firstDay": FRI.isoformat(), "lastDay": FRI.isoformat()}

    def acts(who, row, status):
        path = f"people/{who.user_id}"
        ask(g, g.sandra, "GET", f"{path}/absence-preview", params=preview, status=status)
        ask(g, g.sandra, "POST", f"{path}/absences", body(g, "sickness", first=FRI), status=201 if status == 200 else status)
        ask(g, g.sandra, "PUT", f"absences/{row.id}", body(g, note="neu"), version=1, status=status)
        ask(g, g.sandra, "POST", f"absences/{row.id}/withdrawal", version=2, status=status)

    def with_nobody_writing(patch, row):
        closed = dataclasses.replace(CAPABILITY_MATRIX[row], write_roles=frozenset())
        patch.setitem(CAPABILITY_MATRIX, row, closed)

    with monkeypatch.context() as patch:
        with_nobody_writing(patch, "own_time")
        acts(g.sandra, hers, 403)
        acts(g.marco, his, 200)
    with monkeypatch.context() as patch:
        with_nobody_writing(patch, "team_time")
        acts(g.marco, g.enter(g.sandra, of=g.marco), 403)


def test_the_same_key_enters_one_absence(garage):
    g = garage
    key = {"Idempotency-Key": str(uuid.uuid4())}
    first, second = (ask(g, g.marco, "POST", of(g.marco), body(g), status=201, **key) for _ in range(2))
    assert first["id"] == second["id"]
    assert len(ask(g, g.marco, "GET", of(g.marco))["items"]) == 1


def test_a_list_holds_the_days_asked_for_the_latest_first(garage):
    g = garage
    for first, last in ((dt.date(2027, 6, 1), None), (dt.date(2027, 5, 1), dt.date(2027, 5, 10)), (dt.date(2026, 4, 1), None)):
        g.enter(g.boss, "sickness", first, last, of=g.marco)

    def firsts(**params):
        return [row["firstDay"] for row in ask(g, g.marco, "GET", of(g.marco), params=params)["items"]]

    # Without days: from a year back.
    assert firsts() == ["2027-06-01", "2027-05-01"]
    assert firsts(**{"from": "2027-05-10", "to": "2027-05-31"}) == ["2027-05-01"]
    assert firsts(**{"from": "2027-05-11", "to": "2027-05-31"}) == []
    assert firsts(**{"from": "2026-01-01"}) == ["2027-06-01", "2027-05-01", "2026-04-01"]


def test_a_list_reads_as_often_for_one_absence_as_for_many(garage, engine):
    g = garage
    g.enter(g.marco)

    def reads() -> int:
        seen = []
        listener = lambda *args: seen.append(args[2])
        event.listen(engine, "before_cursor_execute", listener)
        ask(g, g.marco, "GET", of(g.marco))
        event.remove(engine, "before_cursor_execute", listener)
        return len(seen)

    reads()  # the token's own look-ups are kept after the first call
    one = reads()
    for week in range(1, 5):
        g.enter(g.marco, first=FRI + dt.timedelta(weeks=week))
    assert one > 3 and reads() == one


def test_the_choices_are_the_active_kinds_and_come_with_the_first_read(client, db_session, garage):
    g = garage
    items = ask(g, g.marco, "GET", "absence-choices", role=TECH)["items"]
    assert [item["name"] for item in items][:2] == ["Ferien", "Krankheit"] and len(items) == 10
    assert set(items[0]) == {"id", "name", "nameTranslations", "colour", "needsApproval", "takesHolidayDays", "isSickness"}

    # «Krank melden» finds its kind by where it came from, not by its name, and only while it is offered.
    def of_sickness() -> list[str]:
        return [item["name"] for item in ask(g, g.marco, "GET", "absence-choices")["items"] if item["isSickness"]]

    assert of_sickness() == ["Krankheit"]
    sickness = db_session.get(WorktimeAbsenceCategory, g.kinds["sickness"])
    sickness.name, sickness.is_sample = "Krank gemeldet", False
    db_session.commit()
    assert of_sickness() == ["Krank gemeldet"]
    sickness.is_active = False
    db_session.commit()
    assert of_sickness() == []
    assert len(ask(g, g.marco, "GET", "absence-choices")["items"]) == 9

    fresh = Betrieb(client, db_session)
    assert len(fresh.call("GET", "absence-choices")["items"]) == 10
    assert len(fresh.call("GET", "absence-categories")["items"]) == 10


def test_whom_somebody_leads(garage):
    g = garage
    names = lambda who: [item["userLabel"] for item in ask(g, who, "GET", "people-i-lead")["items"]]
    assert (names(g.marco), names(g.sandra)) == ([], ["Marco Rossi"])
    assert set(names(g.boss)) == {"Marco Rossi", "Sandra Meier", "Beat Keller"}
    assert ask(g, g.boss, "GET", "people-i-lead")["all"] and not ask(g, g.sandra, "GET", "people-i-lead")["all"]


# --- the preview ---------------------------------------------------------------------------------


def preview(garage, who, whose=None, *, kind="holidays", first=THU, last=None, status=200, **params):
    return ask(
        garage, who, "GET", f"people/{(whose or who).user_id}/absence-preview", status=status,
        params={"categoryId": str(garage.kinds[kind]), "firstDay": first.isoformat(), "lastDay": (last or first).isoformat(), **params},
    )


def test_the_preview_names_auffahrt_and_the_superior(marcos):
    g = marcos
    before = g.traces()
    seen = preview(g, g.marco, last=FRI)
    assert (seen["days"], seen["hint"], seen["resultingState"], seen["goesTo"]) == ("1", None, "requested", ["Sandra Meier"])
    [auffahrt] = seen["skipped"]
    assert (auffahrt["day"], auffahrt["cause"], auffahrt["name"]) == ("2027-05-06", "public_holiday", "Auffahrt")
    assert auffahrt["nameTranslations"]["fr"] == "Ascension"
    assert (seen["overlaps"], seen["awayColleagues"], seen["department"]) == (None, [], None)
    ill = preview(g, g.marco, kind="sickness")
    assert (ill["resultingState"], ill["goesTo"]) == ("approved", [])
    hers = preview(g, g.sandra, g.marco)
    assert (hers["resultingState"], hers["goesTo"]) == ("approved", [])
    assert g.traces() == before


def test_the_preview_counts_half_days_hours_and_series(marcos):
    g = marcos
    assert preview(g, g.marco, first=FRI, part="morning")["days"] == "0.5"
    assert preview(g, g.marco, first=FRI, part="hours", startsAt="07:30", endsAt="09:37")["days"] == "0.25"
    tuesday = dt.date(2027, 5, 4)
    series = {"first": tuesday, "last": dt.date(2027, 5, 25), "weekdays": [2]}
    assert preview(g, g.marco, **series)["days"] == "4"
    assert preview(g, g.marco, **series, excludedDays=["2027-05-11"])["days"] == "3"
    # His single absence takes the place of the series on that day.
    g.enter(g.marco, "course", dt.date(2027, 5, 18))
    assert [entry["cause"] for entry in preview(g, g.marco, **series)["skipped"]] == ["other_absence"]


def test_the_preview_of_a_change_leaves_the_absence_itself_out(garage):
    g = garage
    row = g.enter(g.marco, last=FRI)
    assert preview(g, g.marco)["overlaps"] == {"firstDay": "2027-05-06", "lastDay": "2027-05-07"}
    assert preview(g, g.marco, absenceId=str(row.id))["overlaps"] is None
    assert not preview(g, g.marco, kind="sickness")["takesHolidayDays"]
    g.db.get(WorktimeAbsenceCategory, g.kinds["holidays"]).is_active = False
    g.db.commit()
    # Its category is no longer offered and still takes days of holiday.
    assert preview(g, g.marco, absenceId=str(row.id))["takesHolidayDays"]
    g.db.get(WorktimeAbsenceCategory, g.kinds["holidays"]).is_active = True
    g.db.commit()
    # A superior who changes a request leaves it one.
    assert preview(g, g.sandra, g.marco, absenceId=str(row.id))["resultingState"] == "requested"
    others = g.enter(g.beat)
    preview(g, g.marco, absenceId=str(others.id), status=404)
    assert reason(preview(g, g.marco, first=FRI, last=THU, status=422)) == "worktime_absence_period_invalid"
    preview(g, g.beat, g.marco, status=404)


def test_the_preview_names_who_of_the_department_is_away_and_not_why(garage):
    g = garage
    for actor, department in ((g.marco, "Werkstatt"), (g.beat, " werkstatt "), (g.sandra, "Büro")):
        g.db.get(User, actor.user_id).department = department
    g.db.commit()
    g.enter(g.beat, "sickness", THU)
    g.enter(g.sandra, "sickness", THU)
    withheld = {"name": None, "nameTranslations": None, "colour": None}
    seen = preview(g, g.marco, last=FRI)
    assert (seen["department"], seen["awayColleagues"]) == ("Werkstatt", [{"userLabel": "Beat Keller", "label": withheld}])
    # On another day he is there, and a request is nobody's business yet.
    g.enter(g.beat, "holidays", FRI)
    assert preview(g, g.marco, first=FRI)["awayColleagues"] == []
    assert preview(g, g.boss, g.marco, first=FRI)["awayColleagues"] == []
    # Marco's Fridays do not meet Beat's Thursday.
    fridays = {"first": THU - dt.timedelta(days=2), "last": FRI, "weekdays": [5]}
    assert preview(g, g.marco, **fridays)["awayColleagues"] == []
    [beat] = preview(g, g.boss, g.marco)["awayColleagues"]
    assert beat["label"]["name"] == "Krankheit"
