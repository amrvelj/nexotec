"""Who writes a person's presences by hand (FR-Z-06; KAN-1876), and who says that a break was not taken
(FR-Z-10; KAN-1878).

| Who | What | Reason |
| --- | --- | --- |
| The person | Today: change a presence, add one | Optional |
| The person | A missing «Gehen», of whatever day: only its end, which completes and corrects nothing | Optional |
| The superior, a manager | Any day of their people: change, add, complete | At least five characters |
| A manager | Their own earlier days too, under their own name | At least five characters |
| Who may change the times of the day | «Pause nicht gemacht», and taking it back | None asked |
| Everybody else | Nothing: they are answered 404 | |

`corrections.py` and `break_marks.py` refuse by these rules and the reads tell the screen beforehand, so no screen repeats them.
"""

import datetime as dt
import uuid
from dataclasses import dataclass

from app.core.errors import ForbiddenError
from app.worktime.services.viewers import Viewer


@dataclass(frozen=True)
class PresenceRights:
    is_self: bool
    # The superior, or a manager, of themselves too.
    leads: bool

    def may_change(self, day: dt.date, *, today: dt.date) -> bool:
        """The times of a presence of `day`, a further presence on it, or whether a break of it was taken."""

        return day <= today and (self.leads or (self.is_self and day == today))

    def change_needs_reason(self, day: dt.date, *, today: dt.date) -> bool:
        return not (self.is_self and day == today)

    @property
    def may_complete(self) -> bool:
        return self.is_self or self.leads

    @property
    def completion_needs_reason(self) -> bool:
        return not self.is_self


def not_yours() -> ForbiddenError:
    return ForbiddenError(
        "An earlier day is corrected by the superior or a manager.",
        details={"reason": "worktime_correction_not_yours"},
    )


def rights_of(viewer: Viewer, user_id: uuid.UUID) -> PresenceRights:
    """For a reader whose role writes at all, which the route asks; a Nexotec account has none."""

    if viewer.is_staff:
        return PresenceRights(is_self=False, leads=False)
    return PresenceRights(
        is_self=viewer.user_id == user_id, leads=viewer.is_manager or user_id in viewer.leads
    )
