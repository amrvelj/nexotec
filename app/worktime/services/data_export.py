"""Worktime's export declaration (KAN-218; FR-A-44): people with their patterns, the Betrieb's
templates, its fixed breaks with what they were before, its absence categories with the marker of their
starting set, the absences with their changes and history, and the presences with their corrections and the
breaks not taken. Every table carries `tenant_id`, so each is scoped by it."""

from collections.abc import Sequence

from app.core.export import ExportedTable, TableExporter, table_of
from app.worktime.models.absence import WorktimeAbsence, WorktimeAbsenceChange, WorktimeAbsenceHistory
from app.worktime.models.break_history import WorktimeBreakMark, WorktimeBreakState
from app.worktime.models.category import WorktimeAbsenceCategory, WorktimeStartingSet
from app.worktime.models.fixed_break import WorktimeBreak
from app.worktime.models.pattern import WorktimePattern, WorktimePatternDay
from app.worktime.models.person import WorktimePerson
from app.worktime.models.presence import WorktimePresence, WorktimePresenceCorrection
from app.worktime.models.template import WorktimeTemplate, WorktimeTemplateDay


def _tenant(model) -> ExportedTable:
    table = table_of(model)
    return ExportedTable(table=table, scope=lambda scope: table.c.tenant_id == scope.dealership_id)


class WorktimeExporter(TableExporter):
    context = "worktime"

    def exported_tables(self) -> Sequence[ExportedTable]:
        return (
            _tenant(WorktimePerson),
            _tenant(WorktimePattern),
            _tenant(WorktimePatternDay),
            _tenant(WorktimeTemplate),
            _tenant(WorktimeTemplateDay),
            _tenant(WorktimeBreak),
            _tenant(WorktimeBreakState),
            _tenant(WorktimeAbsenceCategory),
            _tenant(WorktimeStartingSet),
            _tenant(WorktimeAbsence),
            _tenant(WorktimeAbsenceChange),
            _tenant(WorktimeAbsenceHistory),
            _tenant(WorktimePresence),
            _tenant(WorktimePresenceCorrection),
            _tenant(WorktimeBreakMark),
        )
