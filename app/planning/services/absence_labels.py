"""What of a person's absence a reader of the planner is told (Z-D-11, Z-RULE-4; KAN-1874). The one place in planning
that decides it, as `worktime/services/absence_views.py` does for worktime's own routes:

- Who may write the planner and is no Nexotec account reads the category's name of the people it plans, and a
  requested absence. To read the planner is not enough: the Betrieb may open it to other roles.
- Everybody else is told of approved absences only, by the label for everybody; without one the screen writes
  «Abwesend».
- A person switched off in the planner is planned by nobody, so theirs is the label for everybody.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.core.auth import AccessRole, Principal
from app.core.permissions import read_settings_of, writable_capabilities
from app.planning.services.person_absences import AbsenceCopy


@dataclass(frozen=True)
class AbsenceLabel:
    """All None: the category is not for this reader."""

    name: str | None = None
    name_translations: Mapping[str, str] | None = None
    colour: str | None = None


def plans_people(db: Session, principal: Principal) -> bool:
    """Whether the reader may know why somebody is away. The route has checked the Betrieb and its module."""

    # A support session may carry the roles and the manager's flag of the user it acts for.
    if AccessRole.PLATFORM_ADMIN in principal.roles or principal.acting_for is not None:
        return False
    return "planner" in writable_capabilities(
        roles=principal.roles, is_dealer_manager=principal.is_dealer_manager, settings=read_settings_of(db, principal)
    )


def _label(stated: dict[str, Any] | None) -> AbsenceLabel:
    if stated is None:
        return AbsenceLabel()
    return AbsenceLabel(stated["name"], stated["nameTranslations"], stated["colour"])


def label_for(absence: AbsenceCopy, *, plans_the_person: bool) -> AbsenceLabel | None:
    """The absence as the reader is told of it; None: not at all."""

    if plans_the_person:
        return _label(absence.category_label)
    return _label(absence.everyone_label) if absence.approved else None
