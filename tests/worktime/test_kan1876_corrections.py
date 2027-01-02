"""KAN-1876 (FR-Z-06, Z-RULE-1): who writes times by hand, what is kept, and what is refused."""

import datetime as dt
import uuid

import pytest
from sqlalchemy import update
from sqlalchemy.exc import DatabaseError

from app.core.append_only import REFUSED_SQLSTATE
from app.core.auth import AccessRole
from app.core.reconciliation import ReconciliationAlarm
from app.platform.identity.models.user import User, UserStatus
from app.worktime import reconciliation
from app.worktime.models.presence import WorktimePresence, WorktimePresenceCorrection
from tests.worktime_presence_support import MONDAY, TUESDAY, at, instant, workshop  # noqa: F401
from tests.worktime_support import Betrieb, add_pattern

SUNDAY = MONDAY - dt.timedelta(days=1)


@pytest.fixture()
def monday(workshop):  # noqa: F811
    """Marco was here on Monday, 07:28 to 17:05; it is Tuesday, 08:00."""

    workshop.stamp(workshop.marco, "come", source="phone")
    workshop.it_is("17:05")
    workshop.monday = workshop.stamp(workshop.marco, "go")["presence"]["id"]
    workshop.it_is("08:00", TUESDAY)
    return workshop


def nightly_finds(w) -> int:
    """The reconciliation of every worktime reference, the times nobody accounts for among them."""

    return reconciliation.run(w.db).orphans_found


def test_yesterday_is_the_superiors(monday):
    w = monday
    refused = {"version": 2, "reason": "Stau auf der A1", "status": 403, "refusal": "worktime_correction_not_yours"}
    w.correct(w.marco, w.monday, "07:10", "17:05", **refused)
    [mine] = w.days(w.marco)["items"]
    assert mine["presences"][0]["may"] == {
        "correct": False, "correctNeedsReason": False, "complete": False, "completeNeedsReason": False,
    }
    assert mine["may"] == {"add": False, "addNeedsReason": False}

    [hers] = w.days(w.sandra, of=w.marco)["items"]
    assert (hers["presences"][0]["may"]["correct"], hers["presences"][0]["may"]["correctNeedsReason"]) == (True, True)
    day = w.correct(w.sandra, w.monday, "07:10", "17:05", version=2, reason=" Stau auf der A1 ")
    [one] = day["presences"]
    assert (instant(one["startedAt"]), one["version"], day["actualMinutes"]) == (at("07:10"), 3, 595)
    # Where and how it was stamped stays.
    assert (one["startSource"], one["endSource"]) == ("phone", "desktop")
    [kept] = one["corrections"]
    assert [instant(kept[name]) for name in ("oldStartedAt", "oldEndedAt", "newStartedAt", "newEndedAt")] == [
        at("07:28"), at("17:05"), at("07:10"), at("17:05"),
    ]
    assert (kept["byName"], kept["byThePerson"], kept["reason"]) == ("Sandra Meier", False, "Stau auf der A1")
    assert instant(kept["at"]) == at("08:00", TUESDAY)
    # The person reads who, when and why.
    assert w.days(w.marco)["items"][0]["presences"][0]["corrections"] == [kept]
    assert nightly_finds(w) == 0


def test_today_is_the_persons_and_needs_no_reason(workshop):  # noqa: F811
    w = workshop
    came = w.stamp(w.marco, "come")["presence"]["id"]
    w.it_is("10:00")
    day = w.correct(w.marco, came, "07:15", version=1)
    assert day["actualMinutes"] == 165 and day["presences"][0]["may"]["correct"]
    # Still open: «Gehen» ends it as ever, and then its end moves too.
    w.stamp(w.marco, "go", presence_id=came)
    day = w.correct(w.marco, came, "07:15", "09:50", version=3)
    assert (day["presences"][0]["endSource"], day["actualMinutes"]) == ("desktop", 155)
    assert [row.by_the_person for row in w.corrections()] == [True, True]
    assert nightly_finds(w) == 0


def test_the_superior_says_why_today_too(workshop):  # noqa: F811
    w = workshop
    came = w.stamp(w.marco, "come")["presence"]["id"]
    for reason in (None, "", "Stau", "  ab  "):
        w.correct(w.sandra, came, "07:15", version=1, reason=reason, status=422, refusal="worktime_reason_too_short")
    assert w.correct(w.sandra, came, "07:15", version=1, reason="Panne")["presences"][0]["version"] == 2


def test_a_managers_own_earlier_day_is_theirs_with_a_reason_and_a_superiors_is_not(workshop):  # noqa: F811
    w = workshop
    w.it_is("08:00", TUESDAY)
    w.add(w.sandra, "07:30", "12:00", reason="vergessen", status=403, refusal="worktime_correction_not_yours")
    w.add(w.boss, "07:30", "12:00", status=422, refusal="worktime_reason_too_short")
    day = w.add(w.boss, "07:30", "12:00", reason="vergessen")
    [kept] = day["presences"][0]["corrections"]
    assert (kept["byThePerson"], kept["reason"], kept["oldStartedAt"]) == (True, "vergessen", None)


def test_only_the_end_is_the_persons_to_give_and_the_superior_says_why(workshop):  # noqa: F811
    w = workshop
    old = w.stamp(w.marco, "come")["presence"]["id"]
    w.it_is("08:00", TUESDAY)
    [day] = w.days(w.marco)["items"]
    assert day["presences"][0]["may"] == {
        "correct": False, "correctNeedsReason": False, "complete": True, "completeNeedsReason": False,
    }
    w.correct(w.marco, old, "07:00", "17:00", version=1, status=403, refusal="worktime_correction_not_yours")
    w.correct(w.marco, old, "07:00", version=1, status=403, refusal="worktime_correction_not_yours")
    w.correct(w.sandra, old, "07:28", "17:00", version=1, status=422, refusal="worktime_reason_too_short")
    w.correct(w.marco, old, "07:28", "17:00", version=1)
    # Given once, it is an earlier day like any other.
    w.correct(w.marco, old, "07:28", "17:30", version=2, status=403, refusal="worktime_correction_not_yours")
    assert nightly_finds(w) == 0


def test_night_work_is_completed_in_one_step(workshop):  # noqa: F811
    w = workshop
    w.it_is("22:00")
    late = w.stamp(w.marco, "come")["presence"]["id"]
    w.it_is("07:30", TUESDAY)
    day = w.correct(w.marco, late, "22:00", "02:00", end_day=TUESDAY, version=1)
    assert (day["day"], day["actualMinutes"]) == ("2027-01-04", 240)


def test_a_colleague_the_other_betrieb_and_staff_find_nothing(client, monday):
    w = monday
    w.correct(w.beat, w.monday, "07:00", "17:00", version=2, reason="Stau auf", status=404)
    w.add(w.beat, "07:00", "07:10", of=w.marco, reason="Stau auf", status=404)
    w.days(w.beat, of=w.marco, status=404)
    w.correct(w.boss, uuid.uuid4(), "07:00", version=1, status=404)
    w.ask(
        w.boss, "GET", f"people/{w.marco.user_id}/days", role=AccessRole.PLATFORM_ADMIN, status=404,
        params={"from": "2027-01-04", "to": "2027-01-04"},
    )
    other = Betrieb(client, w.db)
    body = w.times("07:00", "17:00", reason="Stau auf")
    other.call("POST", f"presences/{w.monday}/corrections", body, version=2, status=404)
    other.call("POST", f"people/{w.marco.user_id}/presences", body, status=404)
    other.call("GET", f"people/{w.marco.user_id}/days?from=2027-01-04&to=2027-01-04", status=404)
    assert w.corrections() == []


def test_an_auditor_reads_their_own_days_and_writes_none(monday):
    w = monday
    w.it_is("18:00")
    [day] = w.days(w.marco, role=AccessRole.AUDITOR)["items"]
    assert not day["may"]["add"] and not day["presences"][0]["may"]["correct"]
    body = w.times("07:00", "17:00")
    w.ask(w.marco, "POST", f"presences/{w.monday}/corrections", body, version=2, role=AccessRole.AUDITOR, status=403)
    w.ask(w.marco, "POST", f"people/{w.marco.user_id}/presences", body, role=AccessRole.AUDITOR, status=403)


def test_who_left_can_still_be_corrected_by_a_manager(monday):
    w = monday
    w.db.get(User, w.marco.user_id).status = UserStatus.DEACTIVATED
    w.db.commit()
    assert w.correct(w.boss, w.monday, "07:28", "16:00", version=2, reason="Austritt")["actualMinutes"] == 512


def test_of_two_corrections_at_once_one_is_stale(monday):
    w = monday
    w.correct(w.sandra, w.monday, "07:10", "17:05", version=2, reason="Stau auf")
    w.correct(w.boss, w.monday, "07:20", "17:05", version=2, reason="Stau auf", status=409)
    w.ask(w.boss, "POST", f"presences/{w.monday}/corrections", w.times("07:20"), status=400)
    assert len(w.corrections()) == 1


def test_the_same_times_again_write_nothing(monday):
    w = monday
    assert w.correct(w.sandra, w.monday, "07:28", "17:05", version=2)["presences"][0]["version"] == 2
    assert w.corrections() == [] and w.audits("worktime_presence") == []


def test_seconds_are_cut_and_never_rounded(monday):
    w = monday
    day = w.correct(w.sandra, w.monday, "07:10:59", "17:04:59", version=2, reason="Stau auf")
    [one] = day["presences"]
    assert (instant(one["startedAt"]), instant(one["endedAt"])) == (at("07:10"), at("17:04"))


@pytest.mark.parametrize(
    ("times", "field"),
    [
        (("07:28", "07:27"), "endedAt"),
        # From Sunday, and from a Monday morning to a Tuesday that has not come so far.
        ((at("07:28", SUNDAY), at("17:05")), "endedAt"),
        ((at("23:00", SUNDAY), at("10:00")), "startedAt"),
        (("07:28", at("08:01", TUESDAY)), "endedAt"),
        ((at("08:01", TUESDAY), None), "startedAt"),
        (("07:28", None), "endedAt"),
        ((dt.datetime(1, 1, 1, tzinfo=dt.timezone(dt.timedelta(hours=14))), at("17:05")), "startedAt"),
        (("07:28", dt.datetime(9999, 12, 31, 23, 59, tzinfo=dt.timezone(-dt.timedelta(hours=14)))), "endedAt"),
    ],
)
def test_times_that_cannot_be(monday, times, field):
    w = monday
    start, end = (at(value) if isinstance(value, str) else value for value in times)
    body = {"startedAt": start.isoformat(), "endedAt": end.isoformat() if end else None, "reason": "Stau auf"}
    answer = w.ask(
        w.sandra, "POST", f"presences/{w.monday}/corrections", body, version=2, status=422,
        reason="worktime_presence_period_invalid",
    )
    assert answer["error"]["details"]["field"] == field


def test_a_presence_is_less_than_a_day_long(monday):
    w = monday
    w.it_is("23:00", TUESDAY)
    w.correct(
        w.sandra, w.monday, "07:28", "07:28", end_day=TUESDAY, version=2, reason="Stau auf", status=422,
        refusal="worktime_presence_period_invalid",
    )
    w.correct(w.sandra, w.monday, "07:28", "07:27", end_day=TUESDAY, version=2, reason="Stau auf")


def test_a_time_without_a_zone_is_refused(monday):
    body = {"startedAt": "2027-01-04T07:00:00", "endedAt": None}
    monday.ask(monday.sandra, "POST", f"presences/{monday.monday}/corrections", body, version=2, status=422)


def test_nobody_is_here_twice(monday):
    w = monday
    refused = {"of": w.marco, "reason": "Stau auf", "status": 409, "refusal": "worktime_presence_overlaps"}
    answer = w.add(w.sandra, "17:04", "18:00", **refused)
    details = answer["error"]["details"]
    assert (instant(details["startedAt"]), instant(details["endedAt"])) == (at("07:28"), at("17:05"))
    # Touching is not overlapping, and what has no length is in nobody's way.
    w.add(w.sandra, "17:05", "18:00", of=w.marco, reason="Stau auf")
    w.add(w.sandra, "12:00", "12:00", of=w.marco, reason="Stau auf")
    second = w.presences()[-1]
    w.correct(w.sandra, second.id, "17:00", "18:00", version=1, reason="Stau auf", status=409, refusal="worktime_presence_overlaps")
    # Its own old times do not stand in its way.
    w.correct(w.sandra, second.id, "17:10", "17:30", version=1, reason="Stau auf")


def test_an_open_presence_takes_everything_from_its_start_and_a_missing_end_only_its_minute(workshop):  # noqa: F811
    w = workshop
    w.stamp(w.marco, "come")
    w.it_is("10:00")
    overlaps = {"status": 409, "refusal": "worktime_presence_overlaps"}
    w.add(w.marco, "09:00", "09:30", **overlaps)
    w.add(w.marco, "07:00", **overlaps)
    w.add(w.marco, "06:00", "07:28")
    w.it_is("08:00", TUESDAY)
    why = {"of": w.marco, "reason": "vergessen"}
    w.add(w.sandra, "07:20", "09:00", **why, **overlaps)
    w.add(w.sandra, "09:00", "10:00", **why)


def test_a_night_reaches_into_the_next_day(workshop):  # noqa: F811
    w = workshop
    w.it_is("22:00")
    late = w.stamp(w.marco, "come")["presence"]["id"]
    w.it_is("01:00", TUESDAY)
    w.stamp(w.marco, "come")
    w.it_is("09:00", TUESDAY)
    w.correct(
        w.marco, late, "22:00", "02:00", end_day=TUESDAY, version=1, status=409, refusal="worktime_presence_overlaps"
    )


def test_the_23_hour_day_hides_no_overlap(workshop):  # noqa: F811
    """Less than 24 hours from Saturday 27.03.2027, 23:30, is Monday 00:25: Sunday has 23."""

    w = workshop
    saturday, monday = dt.date(2027, 3, 27), dt.date(2027, 3, 29)
    w.it_is("08:00", monday)
    why = {"of": w.marco, "reason": "vergessen"}
    overlaps = {"status": 409, "refusal": "worktime_presence_overlaps"}
    w.add(w.sandra, "23:30", "00:25", day=saturday, end_day=monday, **why)
    w.add(w.sandra, "00:10", "01:00", day=monday, **why, **overlaps)
    w.add(w.sandra, "00:25", "01:00", day=monday, **why)
    # And the other way round: the later one is there first.
    late = {"of": w.sandra, "reason": "vergessen"}
    w.add(w.boss, "00:10", "01:00", day=monday, **late)
    w.add(w.boss, "23:30", "00:25", day=saturday, end_day=monday, **late, **overlaps)


def test_a_forgotten_kommen_today_and_a_whole_presence_of_an_earlier_day(workshop):  # noqa: F811
    w = workshop
    w.it_is("09:00")
    day = w.add(w.marco, "07:30")
    [one] = day["presences"]
    assert (one["startSource"], one["endedAt"], day["actualMinutes"]) == ("entered", None, 90)
    w.it_is("12:00")
    assert w.stamp(w.marco, "go")["presence"]["id"] == one["id"]
    w.it_is("08:00", TUESDAY)
    why = {"of": w.marco, "reason": "vergessen"}
    w.add(w.sandra, "13:00", **why, status=422, refusal="worktime_presence_period_invalid")
    w.add(w.sandra, "13:00", "17:00", **why)
    [audit, _] = w.audits("worktime_presence")
    assert (audit.action, audit.actor_id, audit.before) == ("create", w.marco.user_id, None)
    assert all("vergessen" not in str((row.before, row.after, row.reason)) for row in w.audits("worktime_presence"))
    assert nightly_finds(w) == 0


def test_nothing_is_added_where_the_working_time_is_the_patterns(workshop):  # noqa: F811
    w = workshop
    add_pattern(w.db, w.persons[w.marco], valid_from=TUESDAY, stamps=False)
    w.db.commit()
    w.it_is("18:00", TUESDAY)
    refused = {"reason": "vergessen", "status": 409, "refusal": "worktime_person_does_not_stamp"}
    w.add(w.sandra, "08:00", "09:00", day=TUESDAY, of=w.marco, **refused)
    w.add(w.boss, "08:00", "09:00", of=w.beat, **refused)
    items = w.days(w.sandra, MONDAY, TUESDAY, of=w.marco)["items"]
    assert [(day["stamps"], day["may"]["add"]) for day in items] == [(True, True), (False, False)]


def test_the_database_refuses_changes(monday):
    w = monday
    w.correct(w.sandra, w.monday, "07:10", "17:05", version=2, reason="Stau auf")
    w.db.expire_all()
    for statement in (
        update(WorktimePresenceCorrection).values(reason="anders"),
        WorktimePresenceCorrection.__table__.delete(),
        WorktimePresence.__table__.delete(),
        update(WorktimePresence).values(day=TUESDAY),
    ):
        with pytest.raises(DatabaseError, match="is refused"):
            w.db.execute(statement)
        w.db.rollback()


def test_where_and_when_an_end_was_recorded_is_written_once(workshop):  # noqa: F811
    w = workshop
    w.stamp(w.marco, "come")
    w.it_is("17:05")
    w.stamp(w.marco, "go")
    [ended] = w.presences()
    was = (ended.end_source, ended.end_recorded_at)
    for values in (
        {"end_source": "phone"},
        {"end_recorded_at": at("17:06")},
        {"end_source": None, "end_recorded_at": None, "ended_at": None},
    ):
        with pytest.raises(DatabaseError, match="is refused: .* is written once") as refused:
            w.db.execute(update(WorktimePresence).values(**values))
        assert refused.value.orig.sqlstate == REFUSED_SQLSTATE
        w.db.rollback()
    # The end itself moves, by a correction.
    w.correct(w.marco, ended.id, "07:28", "17:00", version=2)
    [moved] = w.presences()
    assert (moved.ended_at, moved.end_source, moved.end_recorded_at) == (at("17:00"), *was)


def test_the_night_finds_an_end_from_before_a_correction_that_left_none(workshop):  # noqa: F811
    w = workshop
    w.stamp(w.marco, "come")
    w.it_is("09:00")
    w.correct(w.marco, w.presences()[0].id, "07:20", version=1)
    w.db.execute(
        update(WorktimePresence).values(ended_at=at("08:00"), end_source="desktop", end_recorded_at=at("08:00"))
    )
    w.db.commit()
    with pytest.raises(ReconciliationAlarm, match="1 orphaned"):
        reconciliation.run(w.db)


def test_the_night_accepts_an_end_stamped_after_such_a_correction(workshop):  # noqa: F811
    w = workshop
    w.stamp(w.marco, "come")
    w.it_is("09:00")
    w.correct(w.marco, w.presences()[0].id, "07:20", version=1)
    w.stamp(w.marco, "go")
    assert nightly_finds(w) == 0


def test_the_night_finds_times_changed_past_the_correction(monday):
    """The twin of the zeros above."""

    w = monday
    w.db.execute(update(WorktimePresence).values(started_at=at("07:00")))
    w.db.commit()
    with pytest.raises(ReconciliationAlarm, match="1 orphaned"):
        reconciliation.run(w.db)
