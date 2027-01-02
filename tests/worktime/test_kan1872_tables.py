"""KAN-1872 (ADR-522): what worktime's tables themselves refuse, so no later writer can store a
pattern the planner cannot read. On Postgres."""

import datetime as dt
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.person_day import DayPart
from app.worktime.models.absence import AbsenceState, WorktimeAbsenceChange
from app.worktime.models.break_history import WorktimeBreakState
from app.worktime.models.fixed_break import WorktimeBreak
from app.worktime.models.pattern import WorktimePattern, WorktimePatternDay
from app.worktime.models.template import WorktimeTemplateDay
from tests.append_only_support import assert_delete_refused, assert_update_refused
from tests.postgres_only import POSTGRES_SQL
from tests.worktime_support import (
    HOURS,
    absence,
    add_break,
    add_pattern,
    add_person,
    add_template,
    break_mark,
    break_state,
    category,
    presence,
    presence_correction,
)

_TENANT = uuid.UUID(int=1)
_OTHER = uuid.UUID(int=2)
_USER = uuid.UUID(int=3)


def _refused(db, constraint: str, *rows: object) -> None:
    """The rows break exactly this constraint."""

    with pytest.raises(IntegrityError) as refusal, db.begin_nested():
        db.add_all(rows)
        db.flush()
    assert constraint in str(refusal.value.orig)


def test_a_user_is_one_person_per_betrieb(db_session):
    add_person(db_session, _TENANT, _USER)
    add_person(db_session, _OTHER, _USER)
    with pytest.raises(IntegrityError, match="uq_worktime_person_tenant_user"):
        add_person(db_session, _TENANT, _USER)


def test_a_person_has_one_pattern_per_start_date_and_keeps_the_earlier_ones(db_session):
    person = add_person(db_session, _TENANT, _USER)
    add_pattern(db_session, person, valid_from=dt.date(2026, 1, 1))
    add_pattern(db_session, person, valid_from=dt.date(2027, 1, 1))
    with pytest.raises(IntegrityError, match="uq_worktime_pattern_person_valid_from"):
        add_pattern(db_session, person, valid_from=dt.date(2027, 1, 1))


def test_a_child_row_never_names_another_betriebs_parent(db_session):
    person = add_person(db_session, _TENANT, _USER)
    pattern, template = add_pattern(db_session, person), add_template(db_session, _TENANT)
    _refused(
        db_session,
        "fk_worktime_pattern_person_tenant",
        WorktimePattern(
            tenant_id=_OTHER, person_id=person.id, valid_from=dt.date(2028, 1, 1), stamps=True, two_weeks=False
        ),
    )
    _refused(
        db_session,
        "fk_worktime_pattern_day_pattern_tenant",
        WorktimePatternDay(tenant_id=_OTHER, pattern_id=pattern.id, weekday=7, **HOURS),
    )
    _refused(
        db_session,
        "fk_worktime_template_day_template_tenant",
        WorktimeTemplateDay(tenant_id=_OTHER, template_id=template.id, weekday=7, **HOURS),
    )


@pytest.mark.parametrize(
    ("change", "constraint"),
    [
        ({"week": 3}, "week"),
        ({"weekday": 0}, "weekday"),
        ({"weekday": 8}, "weekday"),
        ({"ends_at": dt.time(7, 30)}, "interval"),
        ({"second_ends_at": None}, "second_interval"),
        ({"second_starts_at": dt.time(12, 0)}, "second_interval"),
        ({"second_ends_at": dt.time(13, 0)}, "second_interval"),
    ],
)
def test_a_day_outside_the_week_or_with_disordered_hours_is_refused(db_session, change, constraint):
    pattern = add_pattern(db_session, add_person(db_session, _TENANT, _USER))
    template = add_template(db_session, _TENANT)
    day = {**HOURS, "weekday": 7, **change}
    _refused(
        db_session,
        f'"ck_worktime_pattern_day_{constraint}"',
        WorktimePatternDay(tenant_id=_TENANT, pattern_id=pattern.id, **day),
    )
    _refused(
        db_session,
        f'"ck_worktime_template_day_{constraint}"',
        WorktimeTemplateDay(tenant_id=_TENANT, template_id=template.id, **day),
    )


def test_the_same_weekday_stands_once_per_week_and_again_in_the_second(db_session):
    pattern = add_pattern(db_session, add_person(db_session, _TENANT, _USER))
    db_session.add(
        WorktimePatternDay(tenant_id=_TENANT, pattern_id=pattern.id, weekday=1, **{**HOURS, "week": 2})
    )
    db_session.flush()
    _refused(
        db_session,
        "uq_worktime_pattern_day_pattern_week_weekday",
        WorktimePatternDay(tenant_id=_TENANT, pattern_id=pattern.id, weekday=1, **HOURS),
    )


def test_a_pattern_adapted_from_no_template_is_refused(db_session):
    person = add_person(db_session, _TENANT, _USER)
    _refused(
        db_session,
        "ck_worktime_pattern_adapted_has_template",
        WorktimePattern(
            tenant_id=_TENANT, person_id=person.id, valid_from=dt.date(2027, 1, 1), stamps=True, two_weeks=False,
            template_adapted=True,
        ),
    )


def test_a_template_name_stands_once_whatever_its_case(db_session):
    add_template(db_session, _TENANT, "Büro 80 %", is_full_time=False)
    add_template(db_session, _OTHER, "Büro 80 %", is_full_time=False)
    with pytest.raises(IntegrityError, match="uq_worktime_template_tenant_name"):
        add_template(db_session, _TENANT, "BÜRO  80 %", is_full_time=False)


def test_a_betrieb_has_one_full_time_template_at_most(db_session):
    add_template(db_session, _TENANT, "Vollzeit")
    add_template(db_session, _TENANT, "Teilzeit", is_full_time=False)
    add_template(db_session, _TENANT, "Abend", is_full_time=False)
    add_template(db_session, _OTHER, "Vollzeit")
    with pytest.raises(IntegrityError, match="uq_worktime_template_tenant_full_time"):
        add_template(db_session, _TENANT, "Vollzeit Winter")


@pytest.mark.parametrize(
    ("change", "constraint"),
    [
        ({"weekdays": 0}, "ck_worktime_break_weekdays"),
        ({"weekdays": 128}, "ck_worktime_break_weekdays"),
        ({"ends_at": dt.time(9, 0)}, "ck_worktime_break_interval"),
        ({"location_id": uuid.UUID(int=9)}, "ck_worktime_break_location"),
        ({"location_label": "Zürich"}, "ck_worktime_break_location"),
    ],
)
def test_a_break_on_no_weekday_without_length_or_with_half_a_location_is_refused(db_session, change, constraint):
    add_break(db_session, _TENANT)
    row = {"name": "Znüni", "starts_at": dt.time(9, 0), "ends_at": dt.time(9, 20), "weekdays": 31, **change}
    _refused(db_session, constraint, WorktimeBreak(tenant_id=_TENANT, **row))


def test_a_break_takes_working_time_off_unless_it_says_it_counts(db_session):
    assert add_break(db_session, _TENANT).counts_as_working_time is False


# --- absences (KAN-1873) ------------------------------------------------------------------------


@pytest.fixture()
def kind(db_session):
    row = category(_TENANT)
    db_session.add(row)
    db_session.flush()
    return row


_DECIDED = {"decided_by": _USER, "decided_by_name": "Boss", "decided_at": dt.datetime(2027, 5, 1, tzinfo=dt.UTC)}


@pytest.mark.parametrize(
    ("change", "constraint"),
    [
        ({"last_day": dt.date(2027, 5, 5)}, "days"),
        ({"last_day": dt.date(2029, 5, 7)}, "days"),
        ({"weekdays": 0}, "weekdays"),
        ({"part": DayPart.MORNING, "last_day": dt.date(2027, 5, 7)}, "part_of_one_day"),
        ({"part": DayPart.HOURS}, "hours"),
        ({"part": DayPart.HOURS, "starts_at": dt.time(9), "ends_at": dt.time(9)}, "hours"),
        ({"ends_at": dt.time(9)}, "hours"),
        ({"state": AbsenceState.REFUSED, **_DECIDED}, "refusal_reason"),
        ({"refusal_reason": "x"}, "refusal_reason"),
        ({"decided_by": _USER}, "decided"),
    ],
)
def test_an_absence_that_does_not_hold_together_is_refused(db_session, kind, change, constraint):
    row = absence(kind, _USER, dt.date(2027, 5, 6), **{"last": change.pop("last_day", None), **change})
    _refused(db_session, f'"ck_worktime_absence_{constraint}"', row)


def test_an_absence_never_names_another_betriebs_category(db_session, kind):
    row = absence(kind, _USER, dt.date(2027, 5, 6))
    row.tenant_id = _OTHER
    _refused(db_session, "fk_worktime_absence_category_tenant", row)


def test_one_change_waits_at_a_time_and_a_cancellation_has_no_period(db_session, kind):
    row = absence(kind, _USER, dt.date(2027, 5, 6))
    db_session.add(row)
    db_session.flush()

    def change(**fields):
        return WorktimeAbsenceChange(
            tenant_id=_TENANT, absence_id=row.id, asked_by=_USER, asked_by_name="Sandra", asked_at=_DECIDED["decided_at"],
            **{"cancels": True, "state": AbsenceState.REQUESTED, **fields},
        )

    period = {"first_day": row.first_day, "last_day": row.last_day, "part": DayPart.WHOLE, "excluded_days": []}
    _refused(db_session, "ck_worktime_absence_change_period", change(**period))
    _refused(db_session, "ck_worktime_absence_change_period", change(cancels=False))
    db_session.add_all([change(state=AbsenceState.WITHDRAWN), change(cancels=False, **period)])
    db_session.flush()
    _refused(db_session, "uq_worktime_absence_change_open", change())


# --- presences (KAN-1876) -----------------------------------------------------------------------

_COME, _GO = dt.datetime(2027, 1, 7, 6, 28, tzinfo=dt.UTC), dt.datetime(2027, 1, 7, 11, 2, tzinfo=dt.UTC)


def _add(db, row):
    db.add(row)
    db.flush()
    return row


def test_nobody_is_open_twice_on_a_day_and_an_open_day_before_hinders_nothing(db_session):
    person, other = add_person(db_session, _TENANT, _USER), add_person(db_session, _OTHER, _USER)
    day = dt.timedelta(days=1)
    for row in (presence(person, _COME, _GO), presence(person, _COME - day), presence(person, _GO), presence(other, _GO)):
        _add(db_session, row)
    _refused(db_session, "uq_worktime_presence_open", presence(person, _GO + dt.timedelta(hours=1)))


@pytest.mark.parametrize(
    ("change", "constraint"),
    [
        ({"ended_at": _COME - dt.timedelta(minutes=1)}, "ck_worktime_presence_interval"),
        ({"ended_at": None}, "ck_worktime_presence_end"),
        ({"end_source": None}, "ck_worktime_presence_end"),
        ({"end_recorded_at": None}, "ck_worktime_presence_end"),
        ({"tenant_id": _OTHER}, "fk_worktime_presence_person_tenant"),
    ],
)
def test_a_presence_that_does_not_hold_together_is_refused(db_session, change, constraint):
    row = presence(add_person(db_session, _TENANT, _USER), _COME, _GO)
    for field, value in change.items():
        setattr(row, field, value)
    _refused(db_session, constraint, row)


@pytest.mark.parametrize(
    ("change", "constraint"),
    [
        ({"reason": None}, "ck_worktime_presence_correction_reason"),
        ({"old_started_at": None}, "ck_worktime_presence_correction_old"),
        ({"new_ended_at": _COME - dt.timedelta(minutes=1)}, "ck_worktime_presence_correction_new"),
        ({"tenant_id": _OTHER}, "fk_worktime_presence_correction_presence_tenant"),
    ],
)
def test_a_correction_that_does_not_hold_together_is_refused(db_session, change, constraint):
    row = _add(db_session, presence(add_person(db_session, _TENANT, _USER), _COME, _GO))
    correction = presence_correction(row, by=_USER)
    for field, value in change.items():
        setattr(correction, field, value)
    _refused(db_session, constraint, correction)
    _add(db_session, presence_correction(row, by=_USER, reason=None, by_the_person=True))


@POSTGRES_SQL
def test_the_database_refuses_to_change_what_a_presence_and_its_corrections_say(engine, db_session):
    """Its times may move, its person, its day and how it started may not, and nothing is removed."""

    row = _add(db_session, presence(add_person(db_session, _TENANT, _USER), _COME, _GO))
    correction = _add(db_session, presence_correction(row, by=_USER))
    db_session.commit()
    for column, value in {
        "person_id": _OTHER, "tenant_id": _OTHER, "day": dt.date(2027, 1, 8), "start_source": "phone",
        "start_recorded_at": _GO, "created_at": _GO, "created_by": _OTHER,
    }.items():
        assert_update_refused(engine, "worktime_presence", row.id, column, value)
    assert_delete_refused(engine, "worktime_presence", row.id)
    for column in ("old_started_at", "new_started_at", "corrected_at"):
        assert_update_refused(engine, "worktime_presence_correction", correction.id, column, _GO)
    assert_update_refused(engine, "worktime_presence_correction", correction.id, "reason", "anders")
    assert_delete_refused(engine, "worktime_presence_correction", correction.id)
    row.started_at, row.ended_at, row.version = _COME - dt.timedelta(minutes=5), _GO + dt.timedelta(minutes=3), 2
    db_session.commit()


# --- a break's past and who did not take it (KAN-1878) --------------------------------------------


def test_one_state_per_version_and_a_state_or_mark_stays_in_its_betrieb(db_session):
    rest, person = add_break(db_session, _TENANT), add_person(db_session, _TENANT, _USER)
    day = dt.date(2027, 1, 4)
    _refused(db_session, "uq_worktime_break_state_break_id_version", break_state(rest))
    _add(db_session, break_state(rest, version=2))
    _refused(db_session, "fk_worktime_break_state_break_tenant", break_state(rest, version=3, tenant_id=_OTHER))
    _refused(db_session, "ck_worktime_break_state_interval", break_state(rest, version=3, ends_at=dt.time(9)))
    _refused(db_session, "ck_worktime_break_state_weekdays", break_state(rest, version=3, weekdays=0))
    _refused(db_session, "tenant", break_mark(rest, person, day, tenant_id=_OTHER))
    _refused(db_session, "fk_worktime_break_mark_break_tenant", break_mark(add_break(db_session, _OTHER), person, day, tenant_id=_TENANT))


@POSTGRES_SQL
def test_the_database_refuses_to_change_what_a_break_was_or_who_did_not_take_it(engine, db_session):
    rest, person = add_break(db_session, _TENANT), add_person(db_session, _TENANT, _USER)
    mark = _add(db_session, break_mark(rest, person, dt.date(2027, 1, 4)))
    state = db_session.scalar(select(WorktimeBreakState))
    db_session.commit()
    for column, value in {"valid_from": dt.date(2027, 1, 1), "ends_at": dt.time(9, 30), "removed": True}.items():
        assert_update_refused(engine, "worktime_break_state", state.id, column, value)
    assert_delete_refused(engine, "worktime_break_state", state.id)
    for column, value in {"taken": True, "marked_by_name": "Boss"}.items():
        assert_update_refused(engine, "worktime_break_mark", mark.id, column, value)
    assert_delete_refused(engine, "worktime_break_mark", mark.id)
