"""Worktime's outbound references (rule 10, ADR-107): the platform ids its rows hold. Read-only;
a finding is reported, never repaired.

- every row names a Betrieb that exists;
- a person names a user that exists. A deactivated one is no finding: the patterns are kept;
- an absence names a user that exists, and so do who entered, asked, decided or acted on it;
- who corrected a presence, or said that a break was not taken, exists;
- a presence shows the times of its last correction, and without one those of its stamps (KAN-1876);
- a break for one location names a location that exists, and so does what it was before;
- a break is what its last state says (KAN-1878): days are worked out from the states alone;
- the closure an absence was entered from (`source_closure_id`) is not looked for: a closure may be deleted
  and the holidays taken stand;
- the actor columns of every table that has them (KAN-243).
"""

from typing import Any

from sqlalchemy import ColumnElement, and_, extract, or_, select
from sqlalchemy.orm import InstrumentedAttribute, Session

from app.core.reconciliation import ReconciliationRun, ReferenceCheck, StateCheck, run_reconciliation
from app.platform.public import (
    actor_reference_checks,
    dealership_reference_check,
    location_reference_check,
    user_reference_check,
)
from app.worktime.models.absence import WorktimeAbsence, WorktimeAbsenceChange, WorktimeAbsenceHistory
from app.worktime.models.break_history import WorktimeBreakMark, WorktimeBreakState
from app.worktime.models.category import WorktimeAbsenceCategory, WorktimeStartingSet
from app.worktime.models.fixed_break import WorktimeBreak
from app.worktime.models.pattern import WorktimePattern, WorktimePatternDay
from app.worktime.models.person import WorktimePerson
from app.worktime.models.presence import PresenceSource, WorktimePresence, WorktimePresenceCorrection
from app.worktime.models.template import WorktimeTemplate, WorktimeTemplateDay

CONTEXT = "worktime"

# Every worktime table with created_by / updated_by (KAN-243).
ACTOR_TABLES = (
    WorktimePerson,
    WorktimePattern,
    WorktimeTemplate,
    WorktimeBreak,
    WorktimeAbsenceCategory,
    WorktimeAbsence,
    WorktimeAbsenceChange,
    WorktimePresence,
)

# Every other column that names a user, and whether it may be empty.
_USER_COLUMNS = (
    (WorktimePerson, "user_id", False),
    (WorktimeAbsence, "user_id", False),
    (WorktimeAbsence, "entered_by", False),
    (WorktimeAbsence, "decided_by", True),
    (WorktimeAbsenceChange, "asked_by", False),
    (WorktimeAbsenceChange, "decided_by", True),
    (WorktimeAbsenceHistory, "actor_id", False),
    (WorktimePresenceCorrection, "corrected_by", False),
    (WorktimeBreakMark, "marked_by", False),
)


def _tenant_checks() -> list[ReferenceCheck | StateCheck]:
    return [
        dealership_reference_check(
            label=f"{model.__tablename__}.tenant_id -> dealership.id",
            source_model=model,
            source_row_id_column=model.id,
            source_fk_column=model.tenant_id,
        )
        for model in (
            WorktimePerson,
            WorktimePattern,
            WorktimePatternDay,
            WorktimeTemplate,
            WorktimeTemplateDay,
            WorktimeBreak,
            WorktimeAbsenceCategory,
            WorktimeStartingSet,
            WorktimeAbsence,
            WorktimeAbsenceChange,
            WorktimeAbsenceHistory,
            WorktimePresence,
            WorktimePresenceCorrection,
            WorktimeBreakState,
            WorktimeBreakMark,
        )
    ]


def _not_the_minute_of(
    shown: InstrumentedAttribute[Any], recorded: InstrumentedAttribute[Any]
) -> ColumnElement[bool]:
    seconds = extract("epoch", recorded) - extract("epoch", shown)
    return or_(seconds < 0, seconds >= 60)


def _times_nobody_accounts_for() -> ColumnElement[bool]:
    """A start or an end that is neither the last correction's nor the minute of the stamp. A last correction
    without an end left the presence open, so its end is a stamp made since then: an end recorded before
    that correction would have been taken away by it, which nobody may do."""

    presence, correction = WorktimePresence, WorktimePresenceCorrection
    last = (
        select(correction.id)
        .where(correction.presence_id == presence.id)
        .order_by(correction.corrected_at.desc(), correction.id.desc())
        .limit(1)
        .correlate(presence)
        .scalar_subquery()
    )

    def corrected(*conditions: ColumnElement[bool]) -> ColumnElement[bool]:
        return select(correction.id).where(correction.id == last, *conditions).correlate(presence).exists()

    return or_(
        corrected(correction.new_started_at != presence.started_at),
        and_(
            ~corrected(),
            or_(
                presence.start_source == PresenceSource.ENTERED,
                _not_the_minute_of(presence.started_at, presence.start_recorded_at),
            ),
        ),
        corrected(
            correction.new_ended_at.is_not(None),
            or_(presence.ended_at.is_(None), correction.new_ended_at != presence.ended_at),
        ),
        corrected(correction.new_ended_at.is_(None), presence.end_recorded_at < correction.corrected_at),
        and_(
            ~corrected(correction.new_ended_at.is_not(None)),
            presence.ended_at.is_not(None),
            or_(
                presence.end_source == PresenceSource.ENTERED,
                _not_the_minute_of(presence.ended_at, presence.end_recorded_at),
            ),
        ),
    )


def _break_no_state_says() -> ColumnElement[bool]:
    """The state of the break's version is missing, says something else, or is not the last."""

    row, state = WorktimeBreak, WorktimeBreakState
    said = select(state.id).where(
        state.break_id == row.id,
        state.version == row.version,
        state.removed == row.removed_at.is_not(None),
        state.name == row.name,
        state.starts_at == row.starts_at,
        state.ends_at == row.ends_at,
        state.weekdays == row.weekdays,
        state.location_id.is_not_distinct_from(row.location_id),
        state.counts_as_working_time == row.counts_as_working_time,
    )
    later = select(state.id).where(state.break_id == row.id, state.version > row.version)
    return or_(~said.correlate(row).exists(), later.correlate(row).exists())


CHECKS: list[ReferenceCheck | StateCheck] = [
    *_tenant_checks(),
    *(
        user_reference_check(
            label=f"{model.__tablename__}.{column} -> user.id",
            source_model=model,
            source_row_id_column=model.id,
            source_fk_column=getattr(model, column),
            nullable=nullable,
        )
        for model, column, nullable in _USER_COLUMNS
    ),
    *(
        location_reference_check(
            label=f"{model.__tablename__}.location_id -> location.id",
            source_model=model,
            source_row_id_column=model.id,
            source_fk_column=model.location_id,
            nullable=True,  # a break of every location names none
        )
        for model in (WorktimeBreak, WorktimeBreakState)
    ),
    *actor_reference_checks(*ACTOR_TABLES),
    StateCheck(
        label="worktime_presence times without a stamp or a correction",
        source_model=WorktimePresence,
        source_row_id_column=WorktimePresence.id,
        where=_times_nobody_accounts_for,
    ),
    StateCheck(
        label="worktime_break its last state does not say",
        source_model=WorktimeBreak,
        source_row_id_column=WorktimeBreak.id,
        where=_break_no_state_says,
    ),
]


def run(db: Session) -> ReconciliationRun:
    return run_reconciliation(db, context=CONTEXT, checks=CHECKS)
