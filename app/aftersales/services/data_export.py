"""Aftersales' export declaration (KAN-218; FR-A-44): the Betrieb's workshop
orders with their jobs, the customer's answers (KAN-811) and positions (KAN-810), the stays of
the cars with the workshop status (KAN-813), and the service catalogue's
packages with their positions (KAN-818), the «Schnellwahl» (KAN-1667), and the due dates with
the garage's own kinds (KAN-1529), and what a package, a kind of work and a job need
(KAN-1389). They are all the Betrieb's
own (`tenant_id`); the contacts they name are exported for the Betrieb's
relationship through `references`."""

import uuid
from collections.abc import Mapping, Sequence

from sqlalchemy import ScalarResult, select, union
from sqlalchemy.orm import Session

from app.aftersales.models.due_date import ServiceDueDate, ServiceDueKind
from app.aftersales.models.order_planning import (
    ServiceOrderBooking,
    ServiceOrderBookingRelease,
    ServiceOrderNoShow,
    ServiceOrderWorkEnd,
    ServiceOrderWorkFollow,
)
from app.aftersales.models.service_billing import (
    ServiceOrderBillingInvoice,
    ServiceOrderBillingPackage,
    ServiceOrderBillingWithdrawal,
    ServiceOrderTimeToBill,
)
from app.aftersales.models.service_clock import ServiceOrderClock, ServiceOrderClockCorrection
from app.aftersales.models.service_order import (
    ServiceOrder,
    ServiceOrderJob,
    ServiceOrderJobAnswer,
    ServiceOrderJobAnswerLine,
    ServiceOrderPosition,
    ServiceOrderQualityCheck,
)
from app.aftersales.models.service_package import ServicePackage, ServicePackagePosition
from app.aftersales.models.service_quick_choice import ServiceQuickChoice, ServiceQuickChoiceEntry
from app.aftersales.models.service_stay import ServiceOrderStay, ServiceOrderWorkshopStatus, ServiceStay
from app.aftersales.models.stay_payment import ServiceStayPayment
from app.aftersales.models.work_needs import (
    ServiceOrderJobQualification,
    ServicePackageQualification,
    ServiceWorkKind,
    ServiceWorkKindQualification,
)
from app.core.export import ExportedTable, ExportScope, TableExporter, table_of


def _tenant(model) -> ExportedTable:
    table = table_of(model)
    return ExportedTable(table=table, scope=lambda scope: table.c.tenant_id == scope.dealership_id)


class AftersalesExporter(TableExporter):
    context = "aftersales"

    def exported_tables(self) -> Sequence[ExportedTable]:
        return (
            _tenant(ServiceOrder),
            _tenant(ServiceOrderJob),
            _tenant(ServiceOrderJobAnswer),
            _tenant(ServiceOrderJobAnswerLine),
            _tenant(ServiceOrderPosition),
            _tenant(ServicePackage),
            _tenant(ServicePackagePosition),
            # KAN-1667: the «Schnellwahl» of the service catalogue.
            _tenant(ServiceQuickChoice),
            _tenant(ServiceQuickChoiceEntry),
            _tenant(ServiceStay),
            _tenant(ServiceOrderStay),
            _tenant(ServiceOrderWorkshopStatus),
            _tenant(ServiceOrderBooking),
            _tenant(ServiceOrderNoShow),
            _tenant(ServiceOrderBookingRelease),
            _tenant(ServiceOrderClock),
            _tenant(ServiceOrderClockCorrection),
            _tenant(ServiceOrderQualityCheck),
            # KAN-1005: the payment recorded at the handover.
            _tenant(ServiceStayPayment),
            _tenant(ServiceOrderWorkFollow),
            _tenant(ServiceOrderWorkEnd),
            # KAN-816: the time to bill and the package for the customer.
            _tenant(ServiceOrderTimeToBill),
            _tenant(ServiceOrderBillingPackage),
            # KAN-964: versions taken back, and Finance's word that it invoiced one.
            _tenant(ServiceOrderBillingWithdrawal),
            _tenant(ServiceOrderBillingInvoice),
            # KAN-1529: the due dates of the Betrieb's cars and the garage's own kinds.
            _tenant(ServiceDueKind),
            _tenant(ServiceDueDate),
            # KAN-1389: what a package, a kind of work and a job need.
            _tenant(ServicePackageQualification),
            _tenant(ServiceWorkKind),
            _tenant(ServiceWorkKindQualification),
            _tenant(ServiceOrderJobQualification),
        )

    def references(self, db: Session, scope: ExportScope) -> Mapping[str, frozenset[uuid.UUID]]:
        mine = ServiceOrder.tenant_id == scope.dealership_id
        ids: ScalarResult[uuid.UUID | None] = db.scalars(
            union(
                select(ServiceOrder.contact_id).where(mine),
                select(ServiceOrder.invoice_recipient_contact_id).where(mine),
                select(ServiceOrder.driver_contact_id).where(mine, ServiceOrder.driver_contact_id.is_not(None)),
            )
        )
        return {"contact": frozenset(contact_id for contact_id in ids if contact_id is not None)}
