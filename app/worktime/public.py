"""What other contexts and the composition roots may use of worktime (ADR-162: functions, enums
and plain values, never a mapped class). Callers: the contexts above it (ADR-522); worktime itself
calls platform only.

For the contexts above: the names of the facts of a pattern, a break and an absence, and two reads a nightly
reconciliation compares its copy with: `pattern_states`, the patterns as their fact states them, and
`availability_of`, what follows from patterns, breaks and absences for each person and day (KAN-1874). No request
may call either: a request reads its own copy (rule 11; `test_planning_asks_worktime_only_at_night.py`). For the composition roots: the exporter, the ownership provider, the nightly
label refreshes with their ages for the worker's heartbeat, and `register_planned_people`, through which
planning says whom it plans (KAN-1873).
"""

from app.worktime.ownership import WorktimeOwnershipProvider
from app.worktime.services.absence_facts import (
    ABSENCE_APPROVED_EVENT,
    ABSENCE_CANCELLED_EVENT,
    ABSENCE_CHANGED_EVENT,
    ABSENCE_REQUESTED_EVENT,
)
from app.worktime.services.availability import (
    AvailabilityAbsence,
    AvailabilityBreak,
    PersonAvailability,
    availability_of,
)
from app.worktime.services.break_facts import BREAK_CHANGED_EVENT
from app.worktime.services.data_export import WorktimeExporter
from app.worktime.services.labels import (
    oldest_break_location_label_age_seconds,
    oldest_person_label_age_seconds,
    refresh_break_location_labels,
    refresh_person_labels,
)
from app.worktime.services.pattern_facts import PATTERN_CHANGED_EVENT
from app.worktime.services.pattern_states import PatternState, pattern_states
from app.worktime.services.viewers import register_planned_people

__all__ = [
    "ABSENCE_APPROVED_EVENT",
    "ABSENCE_CANCELLED_EVENT",
    "ABSENCE_CHANGED_EVENT",
    "ABSENCE_REQUESTED_EVENT",
    "BREAK_CHANGED_EVENT",
    "PATTERN_CHANGED_EVENT",
    "AvailabilityAbsence",
    "AvailabilityBreak",
    "PatternState",
    "PersonAvailability",
    "WorktimeExporter",
    "WorktimeOwnershipProvider",
    "availability_of",
    "oldest_break_location_label_age_seconds",
    "oldest_person_label_age_seconds",
    "pattern_states",
    "refresh_break_location_labels",
    "refresh_person_labels",
    "register_planned_people",
]
