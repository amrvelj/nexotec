"""States a Betrieb's working time again (KAN-1874; ADR-522 (4)), for a consumer that arrived after the facts did
or whose copy was damaged. Run by `scripts/restate_worktime_facts.py`, never in a request.

Every fact carries the version its record has now, so a consumer that holds it already writes the same again and
one that holds a newer one leaves it. The locks of the Betrieb's writers are taken first: what is stated is one
state, never half of a write.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import select, union
from sqlalchemy.orm import Session

from app.worktime.models.absence import WorktimeAbsence
from app.worktime.models.fixed_break import WorktimeBreak
from app.worktime.models.person import WorktimePerson
from app.worktime.services.absence_facts import restate_recent_absences
from app.worktime.services.break_facts import publish_break_changed
from app.worktime.services.breaks import list_breaks
from app.worktime.services.locks import lock_settings
from app.worktime.services.pattern_facts import publish_pattern_changed


@dataclass(frozen=True)
class RestatedFacts:
    """How many of each were stated for one Betrieb."""

    dealership_id: uuid.UUID
    patterns: int
    breaks: int
    absences: int


def dealerships_with_working_time(db: Session) -> list[uuid.UUID]:
    """Every Betrieb that has anything to state, an offboarded one too: its copies are compared as well."""

    return list(
        db.scalars(
            union(
                *(select(model.tenant_id.label("tenant_id")) for model in (WorktimePerson, WorktimeBreak, WorktimeAbsence))
            ).order_by("tenant_id")
        )
    )


def restate_facts(db: Session, *, dealership_id: uuid.UUID) -> RestatedFacts:
    """Adds and flushes; the caller commits, one Betrieb at a time so that its writers wait only briefly."""

    lock_settings(db, dealership_id)
    people = db.scalars(
        select(WorktimePerson)
        .where(WorktimePerson.tenant_id == dealership_id)
        .order_by(WorktimePerson.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    for person in people:
        publish_pattern_changed(db, person)
    breaks = list_breaks(db, dealership_id=dealership_id)
    for row in breaks:
        publish_break_changed(db, row)
    return RestatedFacts(
        dealership_id=dealership_id,
        patterns=len(people),
        breaks=len(breaks),
        absences=restate_recent_absences(db, dealership_id=dealership_id),
    )
