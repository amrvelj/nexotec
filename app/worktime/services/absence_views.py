"""What of an absence a reader is shown (Z-D-11, Z-RULE-4; KAN-1873). The one place that decides it: every
route that mentions an absence asks here, and none builds a label itself.

- The category's name goes to everybody when the category says so (`visible_to_all`), else to the person,
  their superior, a manager and who plans the person. Everybody else gets no name, no colour and no id:
  the screen writes «Abwesend».
- An absence nobody has approved yet is known to those four only.
- The whole absence, with its note, the reason of a refusal and its history, opens to the person, the
  superior and a manager. The planner sees the category, never the note.
- A Nexotec account is shown no category and opens no absence, whatever its flags say, in a support session
  too: it reads no more than that somebody is away.
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass

from app.worktime.models.absence import AbsenceState, WorktimeAbsence
from app.worktime.models.category import WorktimeAbsenceCategory
from app.worktime.services.viewers import Viewer


@dataclass(frozen=True)
class AbsenceLabel:
    """All None: the category is not for this reader."""

    name: str | None = None
    name_translations: Mapping[str, str] | None = None
    colour: str | None = None


WITHHELD = AbsenceLabel()


def may_open(viewer: Viewer, user_id: uuid.UUID) -> bool:
    """Whether the reader may open this person's absences. The caller answers 404 when not."""

    if viewer.is_staff:
        return False
    return viewer.is_manager or viewer.user_id == user_id or user_id in viewer.leads


def _stands_close(viewer: Viewer, user_id: uuid.UUID) -> bool:
    return not viewer.is_staff and (may_open(viewer, user_id) or user_id in viewer.plans)


def may_know_of(viewer: Viewer, absence: WorktimeAbsence) -> bool:
    """Whether a list of who is away names this absence to the reader at all."""

    if absence.state is AbsenceState.APPROVED:
        return True
    return absence.state is AbsenceState.REQUESTED and _stands_close(viewer, absence.user_id)


def label_for(viewer: Viewer, user_id: uuid.UUID, category: WorktimeAbsenceCategory) -> AbsenceLabel:
    """The category of an absence of `user_id`, as this reader may see it."""

    if viewer.is_staff or not (category.visible_to_all or _stands_close(viewer, user_id)):
        return WITHHELD
    return AbsenceLabel(
        name=category.name,
        name_translations=dict(category.name_translations or {}),
        colour=category.colour.value,
    )
