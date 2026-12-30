"""KAN-1873 (FR-Z-16): the change of an approved absence. The person asks for another period or that it falls
away; the absence stands until the superior or a manager decides; one change at a time."""

import datetime as dt
import json
import uuid

import pytest
from sqlalchemy import select

from app.core.person_day import DayPart
from app.platform.identity.models.user import User
from app.worktime.models.absence import AbsenceState, WorktimeAbsenceChange
from app.worktime.models.category import WorktimeAbsenceCategory
from app.worktime.services import absences
from app.worktime.services.absence_periods import PeriodEntry
from tests.worktime_absence_support import FRI, THU, TODAY, YESTERDAY

MON = dt.date(2027, 5, 10)


@pytest.fixture()
def approved(garage):
    """Marco's «Ferien», Thursday to Friday, approved by Sandra: version 2."""

    return garage.act(absences.approve, garage.sandra, garage.enter(garage.marco, last=FRI))


def asked(garage, row, entry=PeriodEntry(THU, MON), actor=None):
    return garage.act(absences.ask_change, actor or garage.marco, row, entry=entry)


def _open(garage, row, *, of=None):
    return absences.open_changes_of(garage.db, dealership_id=of or garage.id, absence_ids=[row.id])


def changes(garage) -> list[WorktimeAbsenceChange]:
    garage.db.expire_all()
    stmt = select(WorktimeAbsenceChange).where(WorktimeAbsenceChange.tenant_id == garage.id)
    return list(garage.db.scalars(stmt.order_by(WorktimeAbsenceChange.id)))


def test_the_absence_stands_until_the_superior_approves_the_change(garage, approved):
    row = asked(garage, approved)
    assert (row.state.value, row.last_day, row.version) == ("approved", FRI, 3)
    [change] = changes(garage)
    assert (change.state.value, change.cancels, change.first_day, change.last_day) == ("requested", False, THU, MON)
    assert (change.asked_by, change.asked_by_name) == (garage.marco.user_id, "Marco Rossi")
    assert _open(garage, row) == {row.id: change}
    assert _open(garage, row, of=uuid.uuid4()) == {}
    assert garage.facts()[-1].payload["period"]["lastDay"] == "2027-05-07"

    row = garage.act(absences.decide_change, garage.sandra, row, approve=True)
    assert (row.state.value, row.last_day, row.version) == ("approved", MON, 4)
    [change] = changes(garage)
    assert (change.state.value, change.decided_by_name) == ("approved", "Sandra Meier")
    assert change.decided_at is not None
    assert _open(garage, row) == {}
    assert garage.stated()[2:] == [
        ("changed", "change_requested", "approved", 3), ("changed", "change_approved", "approved", 4)
    ]
    assert garage.facts()[-1].payload["period"]["lastDay"] == "2027-05-10"


def test_a_cancellation_that_is_approved_ends_the_absence(garage, approved):
    row = asked(garage, approved, None)
    [change] = changes(garage)
    assert (row.state.value, change.cancels, change.first_day, change.part) == ("approved", True, None, None)
    # Beside the superior any manager may decide.
    row = garage.act(absences.decide_change, garage.boss, row, approve=True)
    assert (row.state.value, row.first_day, row.decided_by_name) == ("withdrawn", THU, "Sandra Meier")
    assert garage.stated()[-1] == ("cancelled", "change_approved", "withdrawn", 4)
    assert [fact.payload["changeCancels"] for fact in garage.facts()] == [None, None, True, True]
    assert (garage.facts()[-1].payload["actorId"], garage.facts()[-1].payload["actorName"]) == (
        str(garage.boss_id), garage.history()[-1].actor_name
    )
    # The days are free again.
    assert garage.enter(garage.marco).state.value == "requested"


def test_a_refused_change_leaves_the_absence_and_says_why(garage, approved):
    row = asked(garage, approved)
    for reason in (None, "  "):
        refused = garage.refused_by(
            "worktime_refusal_reason_required", garage.act, absences.decide_change, garage.sandra, row,
            approve=False, refusal_reason=reason,
        )
        assert refused["status"] == 422
    row = garage.act(absences.decide_change, garage.sandra, row, approve=False, refusal_reason=" GRUND-9 ")
    assert (row.state.value, row.last_day, row.refusal_reason, row.version) == ("approved", FRI, None, 4)
    [change] = changes(garage)
    assert (change.state.value, change.refusal_reason) == ("refused", "GRUND-9")
    assert garage.stated()[-1] == ("changed", "change_refused", "approved", 4)
    # And the person may ask again.
    assert asked(garage, row).version == 5


def test_the_person_takes_the_change_back(garage, approved):
    row = asked(garage, approved)
    refused = garage.refused_by(
        "worktime_absence_only_the_person", garage.act, absences.withdraw_change, garage.sandra, row
    )
    assert refused["status"] == 403
    row = garage.act(absences.withdraw_change, garage.marco, row)
    assert (row.state.value, row.last_day, row.version) == ("approved", FRI, 4)
    assert changes(garage)[0].state is AbsenceState.WITHDRAWN
    assert garage.stated()[-1] == ("changed", "change_withdrawn", "approved", 4)


def test_the_history_tells_what_was_asked_and_the_audit_log_not_why(garage, approved):
    row = asked(garage, approved)
    garage.act(absences.decide_change, garage.sandra, row, approve=False, refusal_reason="GRUND-9")
    period = {
        "firstDay": "2027-05-06", "lastDay": "2027-05-10", "weekdays": None, "excludedDays": [], "part": "whole",
        "startsAt": None, "endsAt": None,
    }
    requested, refused = garage.history()[-2:]
    assert (requested.occasion.value, requested.actor_name) == ("change_requested", "Marco Rossi")
    assert requested.details["change"] == {"state": "requested", "cancels": False, "period": period}
    assert "refusalReason" not in requested.details
    assert (refused.occasion.value, refused.actor_name) == ("change_refused", "Sandra Meier")
    assert (refused.details["change"]["state"], refused.details["refusalReason"]) == ("refused", "GRUND-9")

    audits = garage.audits("worktime_absence")[-2:]
    assert [audit.action for audit in audits] == ["change_requested", "change_refused"]
    assert audits[0].after["change"]["period"] == period
    logged = json.dumps([[audit.before, audit.after, audit.reason] for audit in audits], ensure_ascii=False)
    stated = json.dumps([fact.payload for fact in garage.facts()])
    assert "GRUND" not in logged and "GRUND" not in stated
    assert "Ferien" not in logged and str(garage.kinds["holidays"]) not in logged


def test_nobody_decides_on_their_own_change_and_a_colleague_finds_nothing(garage, approved):
    row = asked(garage, approved)
    for approve in (True, False):
        refused = garage.refused_by(
            "worktime_absence_own_decision", garage.act, absences.decide_change, garage.marco, row,
            approve=approve, refusal_reason="x",
        )
        assert refused["status"] == 403
    for action, fields in (
        (absences.ask_change, {"entry": None}), (absences.withdraw_change, {}),
        (absences.decide_change, {"approve": True}),
    ):
        assert garage.refused_by(None, garage.act, action, garage.beat, row, **fields)["status"] == 404


def test_every_step_of_a_change_is_made_against_the_version_that_was_read(garage, approved):
    refused = garage.refused_by(None, garage.act, absences.ask_change, garage.marco, approved, version=1, entry=None)
    assert (refused["status"], refused["currentVersion"]) == (409, 2)
    row = asked(garage, approved)
    for action, actor, fields in (
        (absences.decide_change, garage.sandra, {"approve": True}), (absences.withdraw_change, garage.marco, {}),
    ):
        refused = garage.refused_by(None, garage.act, action, actor, row, version=2, **fields)
        assert (refused["status"], refused["currentVersion"]) == (409, 3)


def test_until_a_change_is_decided_nothing_goes_past_it(garage, approved):
    row = asked(garage, approved)
    already = "worktime_change_already_asked"
    assert garage.refused_by(already, asked, garage, row, None)["status"] == 409
    garage.refused_by(already, garage.act, absences.withdraw, garage.sandra, row)
    garage.refused_by(already, garage.act, absences.change, garage.boss, row, entry=garage.entry(first=FRI))
    # Nor when the category stops needing an approval meanwhile.
    garage.db.get(WorktimeAbsenceCategory, garage.kinds["holidays"]).needs_approval = False
    garage.db.commit()
    garage.refused_by(already, garage.act, absences.withdraw, garage.marco, row)


def test_only_who_needs_an_approval_asks_for_a_change(garage):
    """A request the person changes themselves, and so a report; the superior changes the absence."""

    not_open = "worktime_absence_not_open"
    request, report = garage.enter(garage.marco), garage.enter(garage.marco, "sickness", FRI)
    for row in (request, report):
        assert garage.refused_by(not_open, asked, garage, row)["status"] == 409
        garage.refused_by(not_open, garage.act, absences.decide_change, garage.sandra, row, approve=True)
        garage.refused_by(not_open, garage.act, absences.withdraw_change, garage.marco, row)
    garage.act(absences.approve, garage.sandra, request)
    garage.refused_by("worktime_absence_only_the_person", asked, garage, request, actor=garage.sandra)
    # The only manager changes their own at once.
    own = garage.enter(garage.boss)
    garage.refused_by(not_open, asked, garage, own, actor=garage.boss)


def test_the_period_that_is_stored_already_asks_for_nothing(garage, approved):
    assert asked(garage, approved, PeriodEntry(THU, FRI)).version == 2
    assert changes(garage) == []


def test_no_change_moves_a_day_that_is_past(garage, monkeypatch):
    row = garage.act(absences.approve, garage.sandra, garage.enter(garage.marco, first=TODAY, last=FRI))
    tomorrow = TODAY + dt.timedelta(days=1)
    monkeypatch.setattr(absences, "today", lambda: tomorrow)
    for entry, day in ((None, TODAY), (PeriodEntry(tomorrow, FRI), TODAY), (PeriodEntry(YESTERDAY, FRI), YESTERDAY)):
        assert garage.refused_by("worktime_absence_in_the_past", asked, garage, row, entry)["day"] == day.isoformat()
    assert asked(garage, row, PeriodEntry(TODAY, THU)).version == 3


def test_a_change_never_takes_time_of_another_absence_also_when_it_is_approved(garage, approved):
    other = garage.enter(garage.marco, "compensation", MON)
    assert garage.refused_by("worktime_absence_overlaps", asked, garage, approved)["firstDay"] == MON.isoformat()
    garage.act(absences.withdraw, garage.marco, other)
    row = asked(garage, approved)
    garage.enter(garage.sandra, "course", MON, of=garage.marco)
    garage.refused_by(
        "worktime_absence_overlaps", garage.act, absences.decide_change, garage.sandra, row, approve=True
    )
    assert garage.act(absences.decide_change, garage.sandra, row, approve=False, refusal_reason="Kurs").last_day == FRI


def test_a_change_of_a_series_keeps_its_shape(garage):
    series = {"weekdays": [2, 4], "part": DayPart.HOURS, "starts_at": dt.time(8), "ends_at": dt.time(11, 30)}
    row = garage.enter(garage.marco, "course", dt.date(2027, 5, 4), dt.date(2027, 7, 9), **series)
    garage.act(absences.approve, garage.sandra, row)
    out = dt.date(2027, 5, 11)
    asked(garage, row, PeriodEntry(row.first_day, dt.date(2027, 6, 30), excluded_days=[out], **series))
    row = garage.act(absences.decide_change, garage.sandra, row, approve=True)
    assert (row.weekdays, row.excluded_days, row.part, row.starts_at, row.ends_at, row.last_day) == (
        0b1010, ["2027-05-11"], DayPart.HOURS, dt.time(8), dt.time(11, 30), dt.date(2027, 6, 30)
    )


def test_a_period_asked_for_is_checked_like_one_entered(garage, approved):
    refused = garage.refused_by("worktime_absence_period_invalid", asked, garage, approved, PeriodEntry(FRI, THU))
    assert refused["field"] == "lastDay"


def test_an_auditor_as_superior_leaves_the_decision_to_the_managers(garage):
    garage.db.get(User, garage.sandra.user_id).access_roles = ["auditor"]
    garage.db.commit()
    row = garage.enter(garage.marco)
    assert garage.refused_by(None, garage.act, absences.approve, garage.sandra, row)["status"] == 404
    assert garage.act(absences.approve, garage.boss, row).state.value == "approved"
