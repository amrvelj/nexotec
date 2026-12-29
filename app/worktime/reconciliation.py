"""Worktime's outbound references (rule 10, ADR-107): the platform ids its rows hold. Read-only;
a finding is reported, never repaired.

- every row names a Betrieb that exists;
- a person names a user that exists. A deactivated one is no finding: the patterns are kept;
- a break for one location names a location that exists;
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
from app.worktime.models.category import WorktimeAbsenceCategory, WorktimeStartingSet
from app.worktime.models.fixed_break import WorktimeBreak
from app.worktime.models.pattern import WorktimePattern, WorktimePatternDay
from app.worktime.models.person import WorktimePerson
from app.worktime.models.template import WorktimeTemplate, WorktimeTemplateDay

CONTEXT = "worktime"

# Every worktime table with created_by / updated_by (KAN-243).
ACTOR_TABLES = (WorktimePerson, WorktimePattern, WorktimeTemplate, WorktimeBreak, WorktimeAbsenceCategory)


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
        )
    ]


CHECKS: list[ReferenceCheck | StateCheck] = [
    *_tenant_checks(),
    user_reference_check(
        label="worktime_person.user_id -> user.id",
        source_model=WorktimePerson,
        source_row_id_column=WorktimePerson.id,
        source_fk_column=WorktimePerson.user_id,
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
