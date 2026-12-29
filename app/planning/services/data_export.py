"""Planning's export declaration (KAN-218; FR-A-44): the Betrieb's planner
lists and resources with their qualifications and departments (ADR-518), its copy of the
people's working hours (worktime's), and its
bookings with the resources each holds and the warnings overruled, and the
marker of the starting sets copied (ADR-222). Every
planning table carries `tenant_id` (ADR-221 T7), so each is scoped by it."""

from collections.abc import Sequence

from app.core.export import ExportedTable, TableExporter, table_of
from app.planning.models.booking import Booking, BookingResource, OverruledWarning
from app.planning.models.lists import Qualification, TechnicianType, WorkplaceType
from app.planning.models.person_hours import PersonHours
from app.planning.models.resource import Resource, ResourceDepartment, ResourceQualification
from app.planning.models.starting_set import StartingSet


def _tenant(model) -> ExportedTable:
    table = table_of(model)
    return ExportedTable(table=table, scope=lambda scope: table.c.tenant_id == scope.dealership_id)


class PlanningExporter(TableExporter):
    context = "planning"

    def exported_tables(self) -> Sequence[ExportedTable]:
        return (
            _tenant(WorkplaceType),
            _tenant(TechnicianType),
            _tenant(Qualification),
            _tenant(Resource),
            _tenant(ResourceQualification),
            _tenant(ResourceDepartment),
            _tenant(PersonHours),
            _tenant(Booking),
            _tenant(BookingResource),
            _tenant(OverruledWarning),
            _tenant(StartingSet),
        )
