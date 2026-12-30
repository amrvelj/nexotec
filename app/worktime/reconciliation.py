"""Worktime's outbound references (rule 10, ADR-107): the platform ids its rows hold. Read-only;
a finding is reported, never repaired.

- every row names a Betrieb that exists;
- a person names a user that exists. A deactivated one is no finding: the patterns are kept;
- an absence names a user that exists, and so do who entered, asked, decided or acted on it;
- a break for one location names a location that exists;
- the closure an absence was entered from (`source_closure_id`) is not looked for: a closure may be deleted
  and the holidays taken stand;
- the actor columns of every table that has them (KAN-243).
"""

from sqlalchemy.orm import Session

from app.core.reconciliation import ReconciliationRun, ReferenceCheck, StateCheck, run_reconciliation
from app.platform.public import (
    actor_reference_checks,
    dealership_reference_check,
    location_reference_check,
    user_reference_check,
)
from app.worktime.models.absence import WorktimeAbsence, WorktimeAbsenceChange, WorktimeAbsenceHistory
from app.worktime.models.category import WorktimeAbsenceCategory, WorktimeStartingSet
from app.worktime.models.fixed_break import WorktimeBreak
from app.worktime.models.pattern import WorktimePattern, WorktimePatternDay
from app.worktime.models.person import WorktimePerson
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
        )
    ]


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
    location_reference_check(
        label="worktime_break.location_id -> location.id",
        source_model=WorktimeBreak,
        source_row_id_column=WorktimeBreak.id,
        source_fk_column=WorktimeBreak.location_id,
        nullable=True,  # a break of every location names none
    ),
    *actor_reference_checks(*ACTOR_TABLES),
]


def run(db: Session) -> ReconciliationRun:
    return run_reconciliation(db, context=CONTEXT, checks=CHECKS)
