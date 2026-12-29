"""Registers every context's exporter with `app.core.export` (KAN-218;
Dealer Administration FR-A-44…46). A composition root directly under app/,
like app.ownership_registry: the one place that may name every context's
exporter, so that platform's export job asks the registry and imports no
context, and no context imports platform.

The stub contexts register a `StubExporter`: the registry is the complete
inventory of contexts, and a first table there fails the completeness test
(`tests/cross_context/test_data_export_completeness.py`) until its exporter declares it.

Imported by app.main (the API: offboarding asks every exporter for the
Betrieb's last write) and app.worker (the export job runs there). Importing
it twice is harmless: the registry replaces by context.
"""

from app.aftersales.public import AftersalesExporter
from app.contact.public import ContactExporter
from app.core.export import StubExporter, register_exporter
from app.core.export_core import CoreExporter
from app.integration.public import IntegrationExporter
from app.inventory.public import InventoryExporter
from app.parts.public import PartsExporter
from app.planning.public import PlanningExporter
from app.platform.public import PlatformExporter
from app.reporting.public import ReportingExporter
from app.sales.public import SalesExporter
from app.valuation.public import ValuationExporter
from app.vehicle.public import VehicleExporter
from app.worktime.public import WorktimeExporter

STUB_CONTEXTS = ("finance", "compliance")


def register_exporters() -> None:
    for exporter in (
        CoreExporter(),
        PlatformExporter(),
        WorktimeExporter(),
        PlanningExporter(),
        IntegrationExporter(),
        VehicleExporter(),
        ContactExporter(),
        ValuationExporter(),
        InventoryExporter(),
        PartsExporter(),
        SalesExporter(),
        AftersalesExporter(),
        ReportingExporter(),
        *(StubExporter(context) for context in STUB_CONTEXTS),
    ):
        register_exporter(exporter)


register_exporters()
