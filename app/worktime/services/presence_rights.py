"""Who writes a person's presences by hand (FR-Z-06; KAN-1876).

| Who | What | Reason |
| --- | --- | --- |
| The person | Today: change a presence, add one | Optional |
| The person | A missing «Gehen», of whatever day: only its end, which completes and corrects nothing | Optional |
| The superior, a manager | Any day of their people: change, add, complete | At least five characters |
| A manager | Their own earlier days too, under their own name | At least five characters |
| Everybody else | Nothing: they are answered 404 | |

`corrections.py` refuses by these rules and the reads tell the screen beforehand, so no screen repeats them.
"""

import datetime as dt
import uuid
from dataclasses import dataclass

from app.worktime.services.viewers import Viewer


@dataclass(frozen=True)
class PresenceRights:
    is_self: bool
    # The superior, or a manager, of themselves too.
    leads: bool

    def may_change(self, day: dt.date, *, today: dt.date) -> bool:
        """The times of a presence of `day`, or a further presence on it."""

        return day <= today and (self.leads or (self.is_self and day == today))

    def change_needs_reason(self, day: dt.date, *, today: dt.date) -> bool:
        return not (self.is_self and day == today)

    @property
    def may_complete(self) -> bool:
        return self.is_self or self.leads

    @property
    def completion_needs_reason(self) -> bool:
        return not self.is_self


def rights_of(viewer: Viewer, user_id: uuid.UUID) -> PresenceRights:
    """For a reader whose role writes at all, which the route asks; a Nexotec account has none."""

    if viewer.is_staff:
        return PresenceRights(is_self=False, leads=False)
    return PresenceRights(
        is_self=viewer.user_id == user_id, leads=viewer.is_manager or user_id in viewer.leads
    )
