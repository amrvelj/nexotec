"""KAN-1873 (FR-Z-15, FR-Z-16, FR-Z-19): a person's absences: who may enter, change, withdraw, approve and
refuse, what two absences may not share, and what every write leaves: history, audit row, fact. The routes
come with the ticket's next slices, so the services are called here."""

import dataclasses
import datetime as dt
import json
import threading
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.errors import AppError
from app.core.outbox_model import OutboxMessage
from app.core.person_day import DayPart
from app.platform.identity.models.user import User, UserStatus
from app.worktime.models.absence import WorktimeAbsence, WorktimeAbsenceHistory
from app.worktime.models.category import WorktimeAbsenceCategory
from app.worktime.services import absence_facts, absences
from app.worktime.services.absence_periods import PeriodEntry
from app.worktime.services.absences import AbsenceEntry, Actor
from app.worktime.services.starting_set import ensure_starting_set, rename_samples
from tests.append_only_support import assert_delete_refused, assert_update_refused
from tests.postgres_only import POSTGRES_SQL, ROW_LOCKS
from tests.worktime_support import PIKETT, Betrieb, add_pattern, add_person

TODAY = dt.date(2027, 4, 20)
YESTERDAY = TODAY - dt.timedelta(days=1)
THU, FRI = dt.date(2027, 5, 6), dt.date(2027, 5, 7)


class Garage(Betrieb):
    """Marco, Sandra his superior, Beat a colleague, and the manager."""

    def __init__(self, client, db):
        super().__init__(client, db)
        sandra = self.employee("Sandra", "Meier")
        self.sandra = Actor(sandra, is_manager=False)
        self.marco = Actor(self.employee("Marco", "Rossi", lineManagerUserId=str(sandra)), is_manager=False)
        self.beat = Actor(self.employee("Beat", "Keller"), is_manager=False)
        self.boss = Actor(self.boss_id, is_manager=True)
        ensure_starting_set(db, dealership_id=self.id)
        db.commit()
        self.kinds = {
            row.seed_code: row.id
            for row in db.scalars(select(WorktimeAbsenceCategory).where(WorktimeAbsenceCategory.tenant_id == self.id))
        }

    def entry(self, kind="holidays", first=THU, last=None, note=None, **period) -> AbsenceEntry:
        return AbsenceEntry(self.kinds[kind], PeriodEntry(first, last or first, **period), note)

    def enter(self, actor, kind="holidays", first=THU, last=None, *, of=None, **fields) -> WorktimeAbsence:
        row = absences.enter(
            self.db, dealership_id=self.id, actor=actor, user_id=(of or actor).user_id,
            entry=self.entry(kind, first, last, **fields),
        )
        self.db.commit()
        return row

    def act(self, action, actor, row, *, version=None, **fields) -> WorktimeAbsence:
        found = action(
            self.db, dealership_id=self.id, actor=actor, absence_id=row.id,
            expected_version=row.version if version is None else version, **fields,
        )
        self.db.commit()
        return found

    def refused_by(self, reason, call, *args, **kw) -> dict:
        """The whole write is refused and leaves nothing."""

        before = self.traces()
        with pytest.raises(AppError) as refusal:
            call(*args, **kw)
        self.db.rollback()
        assert self.traces() == before
        details = {"status": refusal.value.status_code, **(refusal.value.details or {})}
        assert details.get("reason") == reason
        return details

    def traces(self):
        return (len(self.facts()), len(self.audits("worktime_absence")), len(self.history()))

    def facts(self) -> list[OutboxMessage]:
        return list(
            self.db.scalars(
                select(OutboxMessage)
                .where(OutboxMessage.tenant_id == self.id, OutboxMessage.event_type.like("worktime.absence.%"))
                .order_by(OutboxMessage.id)
            )
        )

    def history(self) -> list[WorktimeAbsenceHistory]:
        return list(
            self.db.scalars(
                select(WorktimeAbsenceHistory)
                .where(WorktimeAbsenceHistory.tenant_id == self.id)
                .order_by(WorktimeAbsenceHistory.id)
            )
        )

    def stated(self) -> list[tuple[str, str, str, int]]:
        return [
            (fact.event_type.rsplit(".", 1)[1], fact.payload["occasion"], fact.payload["state"], fact.payload["version"])
            for fact in self.facts()
        ]


@pytest.fixture()
def garage(client, db_session, monkeypatch):
    monkeypatch.setattr(absences, "today", lambda: TODAY)
    monkeypatch.setattr(absence_facts, "today_in_session_zone", lambda: (TODAY, None))
    return Garage(client, db_session)


# --- enter and decide ------------------------------------------------------------------------


def test_marco_asks_and_his_superior_approves(garage):
    row = garage.enter(garage.marco, last=FRI, note="  mit der Familie ")
    assert (row.state.value, row.user_label, row.entered_by_name, row.note, row.version) == (
        "requested", "Marco Rossi", "Marco Rossi", "mit der Familie", 1
    )
    assert (row.decided_by, row.decided_by_name, row.decided_at) == (None, None, None)

    approved = garage.act(absences.approve, garage.sandra, row)
    assert (approved.state.value, approved.decided_by, approved.decided_by_name, approved.version) == (
        "approved", garage.sandra.user_id, "Sandra Meier", 2
    )
    assert approved.decided_at is not None
    assert [(line.occasion.value, line.actor_name, line.details["state"]) for line in garage.history()] == [
        ("requested", "Marco Rossi", "requested"), ("approved", "Sandra Meier", "approved"),
    ]
    assert garage.history()[0].details["category"] == "Ferien"

    assert garage.stated() == [("requested", "requested", "requested", 1), ("approved", "approved", "approved", 2)]
    label = {
        "name": "Ferien", "nameTranslations": {"en": "Holidays", "fr": "Vacances", "it": "Vacanze"}, "colour": "green",
    }
    fact = garage.facts()[-1]
    assert (fact.producer, fact.aggregate_type, fact.aggregate_id) == ("worktime", "absence", row.id)
    assert fact.payload == {
        "absenceId": str(row.id), "userId": str(garage.marco.user_id), "personLabel": "Marco Rossi", "version": 2,
        "state": "approved", "occasion": "approved", "categoryLabel": label, "everyoneLabel": label,
        "period": {
            "firstDay": "2027-05-06", "lastDay": "2027-05-07", "weekdays": None, "excludedDays": [], "part": "whole",
            "startsAt": None, "endsAt": None,
        },
        "enteredBy": str(garage.marco.user_id), "enteredByName": "Marco Rossi",
        "decidedBy": str(garage.sandra.user_id), "decidedByName": "Sandra Meier",
    }


def test_sickness_needs_no_approval_and_its_name_is_not_for_everybody(garage):
    row = garage.enter(garage.marco, "sickness", TODAY)
    assert (row.state.value, row.decided_by) == ("approved", None)
    [fact] = garage.facts()
    assert (fact.event_type, fact.payload["occasion"]) == ("worktime.absence.approved", "reported")
    assert (fact.payload["categoryLabel"]["name"], fact.payload["everyoneLabel"]) == ("Krankheit", None)


def test_the_audit_log_and_the_facts_never_say_more_than_they_may(garage):
    row = garage.enter(garage.marco, "holidays", note="NOTIZ-7")
    garage.act(absences.change, garage.sandra, row, entry=garage.entry("sickness", note="NOTIZ-8"))
    garage.act(absences.refuse, garage.sandra, row, refusal_reason="GRUND-9")
    audits = garage.audits("worktime_absence")
    assert [audit.action for audit in audits] == ["requested", "changed", "refused"]
    period = garage.facts()[0].payload["period"]
    before = {"userId": str(garage.marco.user_id), "state": "requested", "period": period}
    assert audits[1].before == before
    assert audits[1].after == {**before, "categoryChanged": True, "noteChanged": True}
    logged = json.dumps([[audit.before, audit.after, audit.reason] for audit in audits], ensure_ascii=False)
    stated = json.dumps([fact.payload for fact in garage.facts()])
    for text in ("NOTIZ", "GRUND"):
        assert text not in logged and text not in stated
    for text in ("Ferien", "Krankheit", *map(str, garage.kinds.values())):
        assert text not in logged
    last = garage.history()[-1]
    assert (last.details["category"], last.details["refusalReason"]) == ("Krankheit", "GRUND-9")


def test_the_superior_and_any_manager_enter_for_the_person_also_backwards(garage):
    by_sandra = garage.enter(garage.sandra, "sickness", YESTERDAY, of=garage.marco)
    by_boss = garage.enter(garage.boss, "holidays", of=garage.marco)
    for row, name in ((by_sandra, "Sandra Meier"), (by_boss, "Anna Muster")):
        assert (row.state.value, row.entered_by_name, row.decided_by_name) == ("approved", name, name)
        assert row.user_id == garage.marco.user_id
    assert garage.stated() == [("approved", "entered", "approved", 1)] * 2


def test_the_person_starts_today_at_the_earliest(garage):
    refused = garage.refused_by("worktime_absence_in_the_past", garage.enter, garage.marco, "sickness", YESTERDAY, FRI)
    assert (refused["status"], refused["day"]) == (422, "2027-04-19")
    assert garage.enter(garage.marco, "sickness", TODAY)


def test_a_colleague_enters_nothing_and_finds_nothing(garage):
    refused = garage.refused_by("worktime_absence_not_your_team", garage.enter, garage.beat, of=garage.marco)
    assert refused["status"] == 403
    # A superior is one for their own people, not for everybody.
    garage.refused_by("worktime_absence_not_your_team", garage.enter, garage.sandra, of=garage.beat)
    row = garage.enter(garage.marco)
    entry = garage.entry(first=FRI)
    for action, fields in (
        (absences.approve, {}), (absences.refuse, {"refusal_reason": "x"}), (absences.withdraw, {}),
        (absences.change, {"entry": entry}),
    ):
        assert garage.refused_by(None, garage.act, action, garage.beat, row, **fields)["status"] == 404
        # Nor does the manager of another Betrieb.
        with pytest.raises(AppError) as refusal:
            action(garage.db, dealership_id=uuid.uuid4(), actor=garage.boss, absence_id=row.id, expected_version=1, **fields)
        assert refusal.value.status_code == 404


def test_somebody_who_does_not_work_here_has_no_absence(client, db_session, garage):
    other = Betrieb(client, db_session)
    stranger = Actor(other.boss_id, is_manager=True)
    garage.refused_by("worktime_person_not_in_dealership", garage.enter, garage.boss, of=stranger)


def test_nobody_decides_on_their_own_request(garage):
    own = garage.enter(garage.sandra)
    for action, fields in ((absences.approve, {}), (absences.refuse, {"refusal_reason": "x"})):
        refused = garage.refused_by("worktime_absence_own_decision", garage.act, action, garage.sandra, own, **fields)
        assert refused["status"] == 403
    # Sandra has no superior: the manager decides.
    assert garage.act(absences.approve, garage.boss, own).state.value == "approved"


def test_a_manager_with_somebody_above_asks_and_one_with_nobody_does_not(garage):
    alone = garage.enter(garage.boss, "holidays", YESTERDAY, TODAY)
    assert (alone.state.value, alone.decided_by) == ("approved", None)
    assert garage.stated() == [("approved", "entered", "approved", 1)]
    garage.act(absences.withdraw, garage.boss, alone)

    garage.employee("Zoe", "Zweite", isDealerManager=True)
    asked = garage.enter(garage.boss)
    assert asked.state.value == "requested"
    garage.refused_by("worktime_absence_own_decision", garage.act, absences.approve, garage.boss, asked)


def test_without_an_active_superior_and_without_a_manager_a_request_waits(garage):
    db = garage.db
    db.get(User, garage.sandra.user_id).status = UserStatus.DEACTIVATED
    db.commit()
    row = garage.enter(garage.marco)
    assert garage.refused_by(None, garage.act, absences.approve, garage.sandra, row)["status"] == 404
    db.get(User, garage.boss_id).status = UserStatus.SUSPENDED
    db.commit()
    assert garage.enter(garage.marco, first=FRI).state.value == "requested"


def test_a_refusal_needs_a_reason_and_is_final(garage):
    row = garage.enter(garage.marco)
    refused = garage.refused_by(
        "worktime_refusal_reason_required", garage.act, absences.refuse, garage.sandra, row, refusal_reason="  "
    )
    assert refused["status"] == 422
    refusal = garage.act(absences.refuse, garage.sandra, row, refusal_reason=" Reifenwechsel ")
    assert (refusal.state.value, refusal.refusal_reason, refusal.decided_by_name) == (
        "refused", "Reifenwechsel", "Sandra Meier"
    )
    assert garage.stated()[-1] == ("changed", "refused", "refused", 2)
    for action, actor, fields in (
        (absences.approve, garage.sandra, {}), (absences.withdraw, garage.marco, {}),
        (absences.change, garage.sandra, {"entry": garage.entry(first=FRI)}),
    ):
        assert garage.refused_by("worktime_absence_not_open", garage.act, action, actor, row, **fields)["status"] == 409


def test_every_step_is_made_against_the_version_that_was_read(garage):
    row = garage.enter(garage.marco)
    for action, actor, fields in (
        (absences.approve, garage.sandra, {}), (absences.refuse, garage.sandra, {"refusal_reason": "x"}),
        (absences.withdraw, garage.marco, {}), (absences.change, garage.marco, {"entry": garage.entry(first=FRI)}),
    ):
        refused = garage.refused_by(None, garage.act, action, actor, row, version=7, **fields)
        assert (refused["status"], refused["currentVersion"]) == (409, 1)


# --- change and withdraw -----------------------------------------------------------------------


def test_the_person_changes_and_takes_back_a_request(garage):
    row = garage.enter(garage.marco)
    changed = garage.act(absences.change, garage.marco, row, entry=garage.entry(last=FRI, note="neu"))
    assert (changed.state.value, changed.last_day, changed.note, changed.version) == ("requested", FRI, "neu", 2)
    same = garage.act(absences.change, garage.marco, row, entry=garage.entry(last=FRI, note=" neu "))
    assert same.version == 2 and len(garage.facts()) == 2
    withdrawn = garage.act(absences.withdraw, garage.marco, row)
    assert (withdrawn.state.value, withdrawn.version) == ("withdrawn", 3)
    assert garage.stated()[1:] == [
        ("changed", "changed", "requested", 2), ("cancelled", "withdrawn", "withdrawn", 3)
    ]
    assert garage.history()[1].details["noteChanged"] is True


def test_the_category_stays_what_the_person_asked_for(garage):
    row = garage.enter(garage.marco)
    refused = garage.refused_by(
        "worktime_absence_category_fixed", garage.act, absences.change, garage.marco, row,
        entry=garage.entry("sickness"),
    )
    assert refused["status"] == 422
    assert garage.act(absences.change, garage.sandra, row, entry=garage.entry("compensation")).version == 2


def test_an_approved_absence_is_the_superiors_to_change_and_cancel(garage):
    row = garage.act(absences.approve, garage.sandra, garage.enter(garage.marco))
    entry = garage.entry(first=FRI)
    garage.refused_by("worktime_absence_not_open", garage.act, absences.change, garage.marco, row, entry=entry)
    garage.refused_by("worktime_absence_not_open", garage.act, absences.withdraw, garage.marco, row)
    changed = garage.act(absences.change, garage.sandra, row, entry=entry)
    assert (changed.state.value, changed.first_day) == ("approved", FRI)
    cancelled = garage.act(absences.withdraw, garage.boss, row)
    assert (cancelled.state.value, cancelled.decided_by_name) == ("withdrawn", "Sandra Meier")
    assert garage.stated()[2:] == [
        ("changed", "changed", "approved", 3), ("cancelled", "cancelled", "withdrawn", 4)
    ]


def test_a_superior_refuses_a_request_and_does_not_take_it_back(garage):
    row = garage.enter(garage.marco)
    assert garage.refused_by(None, garage.act, absences.withdraw, garage.sandra, row)["status"] == 403


def test_who_is_well_again_shortens_the_sickness_and_moves_no_day_that_is_past(garage, monkeypatch):
    row = garage.enter(garage.marco, "sickness", TODAY, FRI)
    later = TODAY + dt.timedelta(days=2)
    monkeypatch.setattr(absences, "today", lambda: later)
    refused = garage.refused_by("worktime_absence_in_the_past", garage.act, absences.withdraw, garage.marco, row)
    assert refused["day"] == TODAY.isoformat()
    for first, last, day in (
        (TODAY, TODAY, later - dt.timedelta(days=1)), (later, FRI, TODAY), (YESTERDAY, FRI, YESTERDAY)
    ):
        refused = garage.refused_by(
            "worktime_absence_in_the_past", garage.act, absences.change, garage.marco, row,
            entry=garage.entry("sickness", first, last),
        )
        assert refused["day"] == day.isoformat()
    well = garage.act(
        absences.change, garage.marco, row, entry=garage.entry("sickness", TODAY, later - dt.timedelta(days=1))
    )
    assert (well.state.value, well.version) == ("approved", 2)
    # The superior may correct what is past.
    assert garage.act(absences.withdraw, garage.sandra, row).state.value == "withdrawn"


def test_a_report_of_a_day_to_come_is_taken_back_by_the_person(garage):
    row = garage.enter(garage.marco, "medical_or_authority", THU)
    assert garage.act(absences.withdraw, garage.marco, row).state.value == "withdrawn"
    assert garage.stated()[-1] == ("cancelled", "cancelled", "withdrawn", 2)


# --- the period ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("first", "last", "period", "field"),
    [
        (FRI, THU, {}, "lastDay"),
        (THU, THU + dt.timedelta(days=732), {}, "lastDay"),
        (dt.date(1999, 12, 31), THU, {}, "firstDay"),
        (THU, FRI, {"part": DayPart.MORNING}, "lastDay"),
        (THU, THU, {"part": DayPart.HOURS}, "startsAt"),
        (THU, THU, {"part": DayPart.HOURS, "starts_at": dt.time(9)}, "endsAt"),
        (THU, THU, {"part": DayPart.HOURS, "starts_at": dt.time(9), "ends_at": dt.time(9)}, "endsAt"),
        (THU, THU, {"part": DayPart.HOURS, "starts_at": dt.time(9, 0, 1), "ends_at": dt.time(10)}, "startsAt"),
        (THU, THU, {"starts_at": dt.time(0)}, "startsAt"),
        (THU, THU, {"part": DayPart.MORNING, "ends_at": dt.time(9)}, "endsAt"),
        (THU, FRI, {"weekdays": []}, "weekdays"),
        (THU, FRI, {"weekdays": [4, 4]}, "weekdays"),
        (THU, FRI, {"weekdays": [0]}, "weekdays"),
        (THU, FRI, {"weekdays": [1]}, "weekdays"),
        (THU, FRI, {"weekdays": [4], "excluded_days": [FRI]}, "excludedDays"),
        (THU, FRI, {"weekdays": [4], "excluded_days": [THU]}, "excludedDays"),
        (THU, FRI, {"excluded_days": [dt.date(2027, 5, 8)]}, "excludedDays"),
    ],
)
def test_a_period_that_does_not_hold_together_is_refused_and_named(garage, first, last, period, field):
    refused = garage.refused_by("worktime_absence_period_invalid", garage.enter, garage.boss, "holidays", first, last, **period)
    assert (refused["status"], refused["field"]) == (422, field)


def test_a_series_and_hours_are_kept_and_stated_as_they_were_entered(garage):
    out = [dt.date(2027, 5, 18), dt.date(2027, 5, 11)]
    row = garage.enter(
        garage.marco, "vocational_school", dt.date(2027, 5, 4), dt.date(2027, 7, 9), weekdays=[4, 2], excluded_days=out,
        part=DayPart.HOURS, starts_at=dt.time(8), ends_at=dt.time(11, 30),
    )
    garage.db.expire_all()
    assert (row.weekdays, row.excluded_days) == (0b1010, ["2027-05-11", "2027-05-18"])
    assert garage.facts()[0].payload["period"] == {
        "firstDay": "2027-05-04", "lastDay": "2027-07-09", "weekdays": [2, 4],
        "excludedDays": ["2027-05-11", "2027-05-18"], "part": "hours", "startsAt": "08:00:00", "endsAt": "11:30:00",
    }
    entry = garage.entry(
        "vocational_school", row.first_day, row.last_day, weekdays=[2, 4], excluded_days=sorted(out),
        part=DayPart.HOURS, starts_at=dt.time(8), ends_at=dt.time(11, 30),
    )
    assert garage.act(absences.change, garage.marco, row, entry=entry).version == 1


def test_a_category_not_on_offer_is_refused_and_one_kept_stays(client, db_session, garage):
    row = garage.enter(garage.marco)
    db_session.get(WorktimeAbsenceCategory, garage.kinds["holidays"]).is_active = False
    db_session.commit()
    foreign = Garage(client, db_session).kinds["sickness"]
    garage.kinds |= {"foreign": foreign, "none": uuid.uuid4()}
    for kind in ("holidays", "foreign", "none"):
        assert garage.refused_by("worktime_category_inactive", garage.enter, garage.marco, kind, FRI)["status"] == 422
    # What was asked for stays movable.
    assert garage.act(absences.change, garage.marco, row, entry=garage.entry(first=FRI)).version == 2


# --- two at once ---------------------------------------------------------------------------------


def test_two_live_absences_never_take_the_same_time(garage):
    first = garage.enter(garage.marco, last=FRI)
    refused = garage.refused_by("worktime_absence_overlaps", garage.enter, garage.boss, "military", FRI, of=garage.marco)
    assert (refused["status"], refused["firstDay"], refused["lastDay"]) == (409, "2027-05-06", "2027-05-07")
    # Somebody else's never stands in the way, and moving one does not meet itself.
    assert garage.enter(garage.beat, last=FRI)
    assert garage.act(absences.change, garage.marco, first, entry=garage.entry(last=THU)).last_day == THU
    second = garage.enter(garage.marco, first=FRI)
    garage.refused_by("worktime_absence_overlaps", garage.act, absences.change, garage.marco, second, entry=garage.entry())
    garage.act(absences.withdraw, garage.marco, first)
    assert garage.enter(garage.marco)


def test_the_two_halves_of_a_day_follow_the_persons_hours(garage):
    add_pattern(garage.db, add_person(garage.db, garage.id, garage.marco.user_id), valid_from=dt.date(2027, 1, 4))
    garage.enter(garage.marco, part=DayPart.MORNING)
    # The morning ends at 12:00 and the afternoon begins at 13:00.
    midday = {"part": DayPart.HOURS, "starts_at": dt.time(12), "ends_at": dt.time(13)}
    assert garage.enter(garage.marco, "medical_or_authority", **midday)
    assert garage.enter(garage.marco, "compensation", part=DayPart.AFTERNOON)
    garage.refused_by("worktime_absence_overlaps", garage.enter, garage.marco)


def test_a_single_absence_may_lie_over_a_series_but_not_a_second_series(garage):
    first, last = dt.date(2027, 5, 3), dt.date(2027, 7, 9)
    garage.enter(garage.marco, "vocational_school", first, last, weekdays=[4])
    assert garage.enter(garage.marco, "holidays", THU, FRI)
    garage.refused_by("worktime_absence_overlaps", garage.enter, garage.marco, "course", first, last, weekdays=[3, 4])
    assert garage.enter(garage.marco, "course", first, last, weekdays=[3])


def test_sickness_inside_approved_holidays_is_the_superiors_to_enter(garage):
    holidays = garage.enter(garage.marco, last=FRI)
    # Asked for only: the plain sentence.
    garage.refused_by("worktime_absence_overlaps", garage.enter, garage.marco, "sickness", FRI)
    garage.act(absences.approve, garage.sandra, holidays)
    garage.refused_by("worktime_absence_inside_holidays", garage.enter, garage.marco, "sickness", FRI)
    garage.refused_by("worktime_absence_overlaps", garage.enter, garage.sandra, "sickness", FRI, of=garage.marco)
    garage.act(absences.change, garage.sandra, holidays, entry=garage.entry())
    assert garage.enter(garage.sandra, "sickness", FRI, of=garage.marco).state.value == "approved"


@ROW_LOCKS
def test_of_two_entries_at_once_the_second_sees_the_first(engine, garage):
    """The second waits for the Betrieb's lock and is then refused."""

    sessions = [sessionmaker(bind=engine)() for _ in range(2)]
    marco, tenant, entry = garage.marco, garage.id, garage.entry()
    outcome: list[object] = []

    def second():
        try:
            absences.enter(sessions[1], dealership_id=tenant, actor=marco, user_id=marco.user_id, entry=entry)
            sessions[1].commit()
            outcome.append("entered")
        except AppError as refusal:
            outcome.append(refusal.details["reason"])

    thread = threading.Thread(target=second)
    try:
        absences.enter(sessions[0], dealership_id=tenant, actor=marco, user_id=marco.user_id, entry=entry)
        thread.start()
        thread.join(1)
        assert outcome == []
        sessions[0].commit()
        thread.join(20)
        assert outcome == ["worktime_absence_overlaps"]
    finally:
        for session in sessions:
            session.rollback()
            session.close()


# --- the category's label -------------------------------------------------------------------------


def test_a_label_that_changes_is_stated_for_every_absence_still_of_use(garage):
    row = garage.enter(garage.marco, "military", THU)
    recent = garage.enter(garage.sandra, "military", TODAY - dt.timedelta(days=31), of=garage.marco)
    garage.enter(garage.sandra, "military", TODAY - dt.timedelta(days=32), of=garage.marco)
    gone = garage.enter(garage.beat, "military", THU)
    garage.act(absences.withdraw, garage.beat, gone)
    garage.enter(garage.beat, "course", THU)
    known, lines = len(garage.facts()), len(garage.history())

    path = f"absence-categories/{garage.kinds['military']}"
    body = {
        **PIKETT, "name": "Militär", "nameTranslations": {}, "colour": "grey", "needsApproval": False, "visibleToAll": True
    }
    garage.call("PUT", path, body, version=1)
    new = garage.facts()[known:]
    assert {fact.aggregate_id for fact in new} == {row.id, recent.id}
    for fact in new:
        assert fact.event_type == "worktime.absence.changed"
        assert (fact.payload["occasion"], fact.payload["version"]) == ("label_changed", 2)
        assert fact.payload["everyoneLabel"] == {"name": "Militär", "nameTranslations": {}, "colour": "grey"}

    # Closed to the others: the copy must not go on naming it.
    garage.call("PUT", path, {**body, "visibleToAll": False}, version=2)
    assert [fact.payload["everyoneLabel"] for fact in garage.facts()[known + 2 :]] == [None, None]
    # What no label says states nothing, and nothing happened to the absences themselves.
    garage.call("PUT", path, {**body, "visibleToAll": False, "needsApproval": True, "sortOrder": 3}, version=3)
    assert len(garage.facts()) == known + 4 and len(garage.history()) == lines


def test_a_sample_renamed_with_the_betriebs_language_is_stated_too(garage, monkeypatch):
    garage.enter(garage.marco)
    monkeypatch.setattr(
        "app.worktime.services.starting_set.get_dealership_default_correspondence_language", lambda db, _: "fr"
    )
    rename_samples(garage.db, dealership_id=garage.id, source_event_id=None)
    garage.db.commit()
    assert (garage.facts()[-1].payload["occasion"], garage.facts()[-1].payload["categoryLabel"]["name"]) == (
        "label_changed", "Vacances"
    )


# --- what the tables hold ---------------------------------------------------------------------------


@POSTGRES_SQL
def test_the_history_is_never_changed_nor_removed(engine, garage):
    garage.enter(garage.marco)
    [line] = garage.history()
    assert_update_refused(engine, "worktime_absence_history", line.id, "actor_name", "x")
    assert_delete_refused(engine, "worktime_absence_history", line.id)


def test_nothing_asks_why_somebody_is_ill(garage):
    """Z-RULE-4: no diagnosis, no certificate. A further field here is Anto's to decide."""

    assert {field.name for field in dataclasses.fields(AbsenceEntry)} == {"category_id", "period", "note"}
    assert {column.name for column in WorktimeAbsence.__table__.columns} == {
        "id", "tenant_id", "version", "created_at", "updated_at", "created_by", "updated_by", "user_id", "user_label",
        "user_label_refreshed_at", "category_id", "first_day", "last_day", "weekdays", "excluded_days", "part",
        "starts_at", "ends_at", "state", "note", "entered_by", "entered_by_name", "entered_at", "decided_by",
        "decided_by_name", "decided_at", "refusal_reason",
    }
