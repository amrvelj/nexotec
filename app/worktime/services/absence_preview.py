"""What an absence would be, before it is entered or changed (FR-Z-15, Z.05; KAN-1873): its days, who of
the department is away then, whether it waits for an approval and whose, and what is in its way. A read."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.platform.public import PersonFacts, list_superiors_of
from app.worktime.models.absence import AbsenceState, WorktimeAbsence
from app.worktime.models.category import WorktimeAbsenceCategory
from app.worktime.services.absence_periods import PeriodEntry, checked_period
from app.worktime.services.absence_reads import live_singles
from app.worktime.services.absence_rights import Standing
from app.worktime.services.absences import absence_in_the_way, category_on_offer
from app.worktime.services.away import AwayColleague, colleagues_away
from app.worktime.services.counting import Counted, counted_days
from app.worktime.services.viewers import Viewer


@dataclass(frozen=True)
class Preview:
    counted: Counted
    takes_holiday_days: bool
    department: str | None
    away: Sequence[AwayColleague]
    # What it is once it is sent; of a change that is asked for, that it waits.
    state: AbsenceState
    # Who decides, by name; empty when nobody has to.
    goes_to: Sequence[str]
    in_the_way: WorktimeAbsence | None


def preview_of(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    viewer: Viewer,
    standing: Standing,
    people: Sequence[PersonFacts],
    user_id: uuid.UUID,
    category_id: uuid.UUID,
    entry: PeriodEntry,
    absence: WorktimeAbsence | None,
) -> Preview:
    """`absence`: the person's own that is to be changed, None for a new one."""

    period = checked_period(entry)
    # One that is no longer offered stays with the absence that has it.
    category = (
        db.get(WorktimeAbsenceCategory, category_id)
        if absence is not None and absence.category_id == category_id
        else None
    ) or category_on_offer(db, dealership_id=dealership_id, category_id=category_id)
    other_than = absence.id if absence is not None else None
    singles = live_singles(
        db, dealership_id=dealership_id, user_id=user_id, periods=[period], other_than=other_than
    )
    [counted] = counted_days(db, dealership_id=dealership_id, user_id=user_id, periods=[period], singles=singles)
    if standing.bound and category.needs_approval:
        state = AbsenceState.REQUESTED
    else:
        state = absence.state if absence is not None else AbsenceState.APPROVED
    waits = standing.bound and state is AbsenceState.REQUESTED
    deciders = list_superiors_of(db, dealership_id=dealership_id, user_id=user_id) if waits else []
    found = absence_in_the_way(
        db, dealership_id=dealership_id, user_id=user_id, period=period, other_than=other_than
    )
    person = next((person for person in people if person.user_id == user_id), None)
    return Preview(
        counted=counted,
        takes_holiday_days=category.takes_holiday_days,
        department=person.department if person is not None else None,
        away=(
            colleagues_away(
                db, dealership_id=dealership_id, viewer=viewer, people=people, person=person, period=period
            )
            if person is not None
            else []
        ),
        state=state,
        goes_to=[user.label for user in deciders],
        in_the_way=found[0] if found is not None else None,
    )
