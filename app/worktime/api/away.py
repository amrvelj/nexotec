"""Who is away (KAN-1873; the calendar of KAN-1880 reads it): for everybody of the Betrieb, and the only
absence read a colleague has. It names no absence by its id; the category is there for who may know it."""

import datetime as dt
import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.errors import UnprocessableEntityError
from app.core.idempotent_route import IdempotentRoute
from app.core.permissions import require_read
from app.db import get_db
from app.platform.public import list_people
from app.worktime.api.guard import BASE, refuse_staff_at_work
from app.worktime.schemas.absences import (
    WorktimeAbsenceLabelRead,
    WorktimeAwayDay,
    WorktimeAwayList,
    WorktimeAwayPerson,
)
from app.worktime.services.away import people_at, who_is_away
from app.worktime.services.platform_refs import location_label_for
from app.worktime.services.viewers import viewer_of

router = APIRouter(
    tags=["worktime"], route_class=IdempotentRoute, dependencies=[Depends(refuse_staff_at_work)]
)

# Two full months: what a calendar shows at once.
MAX_DAYS = 62


@router.get(f"{BASE}/away", response_model=WorktimeAwayList)
def list_away(
    dealership_id: uuid.UUID,
    first_day: dt.date = Query(alias="from"),
    last_day: dt.date = Query(alias="to"),
    location_id: uuid.UUID | None = Query(default=None, alias="locationId"),
    principal: Principal = Depends(require_read("colleague_absence")),
    db: Session = Depends(get_db),
):
    """The people away on a day from `from` to `to`, by name, each day with its part and what the absence is
    called to this reader. `locationId`: only the people of that location."""

    if not 0 <= (last_day - first_day).days < MAX_DAYS:
        raise UnprocessableEntityError(
            f"The period runs from a day to one at most {MAX_DAYS} days on, both counted.",
            details={"reason": "worktime_absence_period_invalid", "field": "to"},
        )
    people = everybody = list_people(db, dealership_id=dealership_id)
    if location_id is not None:
        location_label_for(db, dealership_id=dealership_id, location_id=location_id)
        people = people_at(db, everybody, dealership_id=dealership_id, location_id=location_id)
    found = who_is_away(
        db,
        dealership_id=dealership_id,
        viewer=viewer_of(db, principal, people=everybody),
        people=people,
        first_day=first_day,
        last_day=last_day,
    )
    return WorktimeAwayList(
        items=[
            WorktimeAwayPerson(
                user_id=away.person.user_id,
                user_label=away.person.label,
                department=away.person.department,
                days=[
                    WorktimeAwayDay(
                        day=entry.day,
                        part=entry.part,
                        starts_at=entry.starts_at,
                        ends_at=entry.ends_at,
                        state=entry.state,
                        label=WorktimeAbsenceLabelRead.model_validate(entry.label),
                    )
                    for entry in away.days
                ],
            )
            for away in found
        ]
    )
