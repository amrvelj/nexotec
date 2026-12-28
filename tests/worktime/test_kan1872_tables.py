"""KAN-1872 (ADR-522): what worktime's tables themselves refuse, so no later writer can store a
pattern the planner cannot read. On Postgres."""

import datetime as dt
import uuid

import pytest
from sqlalchemy.exc import IntegrityError

from app.worktime.models.fixed_break import WorktimeBreak
from app.worktime.models.pattern import WorktimePattern, WorktimePatternDay
from app.worktime.models.template import WorktimeTemplateDay
from tests.worktime_support import HOURS, add_break, add_pattern, add_person, add_template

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
