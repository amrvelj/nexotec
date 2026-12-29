"""The only surface other contexts may import from aftersales. Import-linter's
contract allows `app.<other-context>` to import `app.aftersales.public`, never
`app.aftersales.models` / `services` / `api` / `schemas` / `reconciliation`.

It hands out functions, enums and plain values, never a mapped class
(ADR-162). Today: the exporter the composition root registers (KAN-218),
the order's states, and the names of the facts the order publishes
(KAN-810) — `aftersales.service_order.created` and `.cancelled`, one payload
shape (ADR-202): `serviceOrderId`, `orderNumber`, `state`, `locationId`,
`orderDate`, `contactId`, `invoiceRecipientContactId`, `driverContactId`,
`vehicleId`, `cancelledAt`, `cancelledBy`, `cancelReason`. Nothing consumes
them yet. KAN-837, KAN-818: the gauges of the two nightly label refreshes
(`oldest_order_label_age_seconds`, `oldest_package_label_age_seconds`; KAN-1529:
`oldest_due_date_label_age_seconds`), for
the worker's heartbeat; KAN-818: the catalogue's part in «copy configuration
from a sister Betrieb» (`ServiceCatalogueCopier`, registered at the
composition root). The refreshes themselves are not here (KAN-865): the daily
jobs `aftersales.order_labels` and `.package_labels` run them through
`app/aftersales/daily_jobs.py` (KAN-812), the composition root's door to
aftersales' daily work. KAN-816: `register_settings` declares O17
`aftersales.billing_step_minutes` (the composition root `app/setting_registry.py`
calls it), and `aftersales.service_order.ready_for_billing` names the order made
ready for billing with its package; nothing consumes it yet (Finance later).
KAN-862: `referenced_configuration_ids` is vehicle's — which of the configurations it
names an order or a stay holds (a car before its VIN), for its daily purge of the
configurations no host ever took; a SELECT only. `aftersales.service_order.configuration_attached`
(`SERVICE_ORDER_CONFIGURATION_ATTACHED_EVENT`, the order's payload shape with `configurationId`)
is the host's fact vehicle stamps the configuration taken from. KAN-862 PR-3 (the VIN arrives):
`aftersales.service_order.vehicle_identified` (the order's shape, `vehicleId` now set beside
`configurationId`, with `vehicleLabel`) — Planning moves the order's bookings to the record — and
`aftersales.service_stay.vehicle_identified` (the stay's shape) — Vehicle records the stay's
mileages on the record, each with its day. KAN-935 («VIN korrigieren»): both are stated again when a
VIN is corrected, with `formerCarIds` and `correctedFromVehicleId` (null on every other fact) — the
bookings and the mileages move off the wrong car.
KAN-942 (ADR-441): `aftersales.service_order.plate_answered` (the order's shape, `plateAnswer` set:
the other car's plate assignments the desk answered about, never the plate) says an order took in a new
car on a plate the register knows on another; Vehicle writes its register from it.
KAN-964 (ruling 207, ADR-278 (6)): `record_invoice_issued` is Finance's call down — it issued an
invoice from a package version (the `packageId` of the `billingPackage` the order's facts carry);
from then on «Rechnungsbereit» cannot be taken back. Nothing calls it until Finance exists.
`aftersales.service_order.ready_for_billing_taken_back` (`SERVICE_ORDER_READY_FOR_BILLING_TAKEN_BACK_EVENT`,
the order's shape, `billingPackage` the version taken back with `takenBack`: reason, when, who)
says a release was taken back; the package's `version` names its version.
KAN-1103 (ruling 227): `self_checks_of_day` lists the «Selbstkontrollen» of one Zurich day in a
Betrieb as plain values (`SelfCheckOfDay`) — what the Geschäftsführer's daily view will read
(ADR-346: a query, not a fact). A SELECT only.
KAN-1339: `vehicles_named_by_service_orders` (ids, a SELECT only) and `service_order_vehicle_check` (the
nightly check) are for Vehicle's projection of the cars a dealer group knows, which `.created` and
`.vehicle_identified` feed.
"""

from app.aftersales.models.service_order import ServiceOrderState
from app.aftersales.services.billing import READY_FOR_BILLING_EVENT as SERVICE_ORDER_READY_FOR_BILLING_EVENT
from app.aftersales.services.billing import TAKEN_BACK_EVENT as SERVICE_ORDER_READY_FOR_BILLING_TAKEN_BACK_EVENT
from app.aftersales.services.billing import record_invoice_issued
from app.aftersales.services.billing_settings import register_settings
from app.aftersales.services.configuration_reference import (
    referenced_configuration_ids,
    vehicles_named_by_service_orders,
)
from app.aftersales.services.data_export import AftersalesExporter
from app.aftersales.services.due_date_labels import oldest_due_date_label_age_seconds
from app.aftersales.services.order_grid import service_order_grid_schema
from app.aftersales.services.order_references import oldest_order_label_age_seconds
from app.aftersales.services.package_labels import oldest_package_label_age_seconds
from app.aftersales.services.quality_checks import SelfCheckOfDay, self_checks_of_day
from app.aftersales.services.reconciliation_targets import service_order_vehicle_check
from app.aftersales.services.service_catalogue_copier import ServiceCatalogueCopier
from app.aftersales.services.service_order import CANCELLED_EVENT as SERVICE_ORDER_CANCELLED_EVENT
from app.aftersales.services.service_order import (
    CONFIGURATION_ATTACHED_EVENT as SERVICE_ORDER_CONFIGURATION_ATTACHED_EVENT,
)
from app.aftersales.services.service_order import CREATED_EVENT as SERVICE_ORDER_CREATED_EVENT
from app.aftersales.services.service_order import PLATE_ANSWERED_EVENT as SERVICE_ORDER_PLATE_ANSWERED_EVENT
from app.aftersales.services.vin_arrival import STAY_VEHICLE_IDENTIFIED_EVENT as SERVICE_STAY_VEHICLE_IDENTIFIED_EVENT
from app.aftersales.services.vin_arrival import VEHICLE_IDENTIFIED_EVENT as SERVICE_ORDER_VEHICLE_IDENTIFIED_EVENT

__all__ = [
    "SERVICE_ORDER_CANCELLED_EVENT",
    "SERVICE_ORDER_CONFIGURATION_ATTACHED_EVENT",
    "SERVICE_ORDER_CREATED_EVENT",
    "SERVICE_ORDER_PLATE_ANSWERED_EVENT",
    "SERVICE_ORDER_READY_FOR_BILLING_EVENT",
    "SERVICE_ORDER_READY_FOR_BILLING_TAKEN_BACK_EVENT",
    "SERVICE_ORDER_VEHICLE_IDENTIFIED_EVENT",
    "SERVICE_STAY_VEHICLE_IDENTIFIED_EVENT",
    "AftersalesExporter",
    "SelfCheckOfDay",
    "ServiceCatalogueCopier",
    "ServiceOrderState",
    "oldest_due_date_label_age_seconds",
    "oldest_order_label_age_seconds",
    "oldest_package_label_age_seconds",
    "record_invoice_issued",
    "referenced_configuration_ids",
    "register_settings",
    "self_checks_of_day",
    "service_order_grid_schema",
    "service_order_vehicle_check",
    "vehicles_named_by_service_orders",
]
