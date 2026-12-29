"""Who reads (KAN-1873, Z-D-11): how a signed-in user stands to the people of the Betrieb, worked out
once per request. What follows from it is `absence_views.py`'s alone.

A planner of a person: somebody who may write the planner, in a Betrieb that holds the workshop module,
for a person who is planned there. A service advisor sees why a mechanic is missing, not why another
advisor is. Whom planning plans arrives through `register_planned_people`, for planning sits above
worktime (`app/planned_people_registry.py`); not registered, nobody is planned.
"""

import uuid
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from typing import Protocol

from sqlalchemy.orm import Session

from app.core.auth import AccessRole, Principal
from app.core.permissions import ModuleCode, holds_entitlement, read_settings_of, writable_capabilities
from app.platform.public import PersonFacts


class PlannedPeople(Protocol):
    """Which of these users are planned in the Betrieb. Reads only."""

    def __call__(
        self, db: Session, *, dealership_id: uuid.UUID, user_ids: Collection[uuid.UUID]
    ) -> frozenset[uuid.UUID]: ...


_planned_people: PlannedPeople | None = None


def register_planned_people(reader: PlannedPeople) -> None:
    """The composition root's door. Registering again replaces the reader."""

    global _planned_people
    _planned_people = reader


@dataclass(frozen=True)
class Viewer:
    user_id: uuid.UUID
    # A Nexotec account, in a support session too: whatever else holds, it is shown no category.
    is_staff: bool
    is_manager: bool
    # Whose superior they are.
    leads: frozenset[uuid.UUID] = frozenset()
    # Whom they plan. Not worked out for a manager, who sees everybody's.
    plans: frozenset[uuid.UUID] = frozenset()


def viewer_of(db: Session, principal: Principal, *, people: Iterable[PersonFacts]) -> Viewer:
    """The reader in their active Betrieb, towards `people` (`platform.public.list_people`)."""

    # A support session may carry the roles and the manager's flag of the user it acts for.
    if AccessRole.PLATFORM_ADMIN in principal.roles or principal.acting_for is not None:
        return Viewer(user_id=principal.user_id, is_staff=True, is_manager=False)
    if principal.is_dealer_manager:
        return Viewer(user_id=principal.user_id, is_staff=False, is_manager=True)
    everybody = list(people)
    return Viewer(
        user_id=principal.user_id,
        is_staff=False,
        is_manager=False,
        leads=frozenset(person.user_id for person in everybody if person.line_manager_user_id == principal.user_id),
        plans=_planned_by(db, principal, [person.user_id for person in everybody]),
    )


def _planned_by(db: Session, principal: Principal, user_ids: Collection[uuid.UUID]) -> frozenset[uuid.UUID]:
    if _planned_people is None or not holds_entitlement(db, principal, ModuleCode.AFTERSALES):
        return frozenset()
    writes = writable_capabilities(
        roles=principal.roles,
        is_dealer_manager=principal.is_dealer_manager,
        settings=read_settings_of(db, principal),
    )
    if "planner" not in writes:
        return frozenset()
    return _planned_people(db, dealership_id=principal.tenant_id, user_ids=user_ids)
