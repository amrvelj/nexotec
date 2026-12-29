"""What other contexts and the composition roots may use of worktime (ADR-162: functions, enums
and plain values, never a mapped class). Callers: the contexts above it (ADR-522); worktime itself
calls platform only.

For the contexts above: the name of the fact `worktime.pattern.changed`, and `pattern_states`, the
read a nightly reconciliation compares its copy with. No request may call it: a request reads its own
copy (rule 11). For the composition roots: the exporter, the ownership provider, and the nightly
label refreshes with their ages for the worker's heartbeat.
"""

from app.worktime.ownership import WorktimeOwnershipProvider
from app.worktime.services.data_export import WorktimeExporter
from app.worktime.services.labels import (
    oldest_break_location_label_age_seconds,
    oldest_person_label_age_seconds,
    refresh_break_location_labels,
    refresh_person_labels,
)
from app.worktime.services.pattern_facts import PATTERN_CHANGED_EVENT
from app.worktime.services.pattern_states import PatternState, pattern_states

__all__ = [
    "PATTERN_CHANGED_EVENT",
    "PatternState",
    "WorktimeExporter",
    "WorktimeOwnershipProvider",
    "oldest_break_location_label_age_seconds",
    "oldest_person_label_age_seconds",
    "pattern_states",
    "refresh_break_location_labels",
    "refresh_person_labels",
]
