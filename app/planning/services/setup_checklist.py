"""Planning's item on the setup checklist (KAN-1336, ADR-NEW-1336).

A workshop order is planned onto a workplace and a person, and Nexotec ships neither: a new
Betrieb's planner is empty, and the set-up guide never said so. The checklist is platform's and
platform never calls up (ADR-131), so the item is described here as a `ChecklistContribution` and
registered by `app/checklist_registry.py`, as Parts' article groups are (ADR-266).

**Complete** while one active location holds both an active workplace and an active person who
works in the Betrieb: a booking's resources are at one active location (`bookings.py`), so a
person at one location and a workplace at another plan nothing, and a person who left counts no
more. Derived on every read, never ticked.

It is a reminder (KAN-1267, ADR-380 (10)): it never holds activation back and names no blocked
action; the planner itself refuses work without a workplace, so the item is marked
`refuses_its_use` and the checklist never says it «blocks nothing».

The item's code has no dot (a code with a dot is a setting's key); the SPA titles it from
`setup.items.planner_resources`.
"""

import uuid

from sqlalchemy.orm import Session

from app.core.permissions import ModuleCode
from app.core.setup_checklist import ChecklistContribution
from app.planning.models.resource import ResourceKind
from app.planning.services.platform_refs import active_locations_among, users_acting_in
from app.planning.services.resources import list_resources

PLANNER_RESOURCES_ITEM_CODE = "planner_resources"
# The tab «Planer-Ressourcen» of Verwaltung › Werkstatt.
PLANNER_RESOURCES_LINK = "/administration/workshop/planner-resources"


def _work_can_be_planned(db: Session, dealership_id: uuid.UUID) -> bool:
    active = list_resources(db, dealership_id=dealership_id)
    workplaces = {row.location_id for row in active if row.kind is ResourceKind.WORKPLACE}
    people = [row for row in active if row.kind is ResourceKind.PERSON and row.location_id in workplaces]
    if not people:
        return False
    here = users_acting_in(db, dealership_id=dealership_id)
    both = {row.location_id for row in people if row.user_id in here}
    return bool(active_locations_among(db, dealership_id=dealership_id, location_ids=both))


def planner_resources_checklist_item() -> ChecklistContribution:
    return ChecklistContribution(
        code=PLANNER_RESOURCES_ITEM_CODE,
        applies_to_modules=frozenset({ModuleCode.AFTERSALES.value}),
        blocks=None,
        link=PLANNER_RESOURCES_LINK,
        is_complete=_work_can_be_planned,
        refuses_its_use=True,
    )
