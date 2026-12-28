"""Aftersales' outbound cross-context references (KAN-810; rule 10, ADR-107).

A workshop order names, by plain GUIDs (the three-column pattern, rule 2):
its Betrieb and location (platform), its contact, invoice recipient and
driver (contact), and its car (vehicle); a labour position names its labour
category (platform); every row names the users who wrote it. Each must name
a row that exists — an orphan is reported, never repaired. Read-only; see
app.core.reconciliation for the mechanism.

Beyond existence (slice 1, section 6; KAN-810 review): an order that is not
cancelled must not name a merged contact (contact, invoice recipient or
driver), a contact outside its Betrieb's dealer group (ADR-014), or a merged
vehicle record. Since KAN-837 the consumers `aftersales.contact_merged` and
`aftersales.vehicle_merged` re-point the orders (`services/order_references.py`),
so these StateChecks find an order only when a consumer has not run or failed
(its dead letter alerts too). The service catalogue (KAN-818): a package position names its labour
category (platform) and every package row its Betrieb and writers.

A cancelled order is history and is left as it is;
a ready-for-billing order is reported, since its invoice still names them.
A merge is judged after a day's grace, as the labour-rate agreements' check
does (KAN-806): a consumer's re-point in flight is not a finding.

The order in the planner (KAN-812; ADR-221 T6): the order's drop-off and
pick-up slots, the projection's bookings and the release decisions name
planning bookings that exist; an open order's time and its booked slot start
at the same instant (decision 12 — the consumer makes the order follow a slot
moved in the planner, so a difference means it has not run or failed); a
release decided more than a day ago that is still pending is reported (the
daily repair `aftersales.booking_releases` retries it).

The responsible advisor (KAN-866): the order names a user who exists, and an
open order never names a deactivated one (D-A-35: a leaver's open orders are
handed over; the module's reconciliation reports one left behind).

The article on a line (KAN-1141; KAN-964 PR-4): every row that names a Parts article
(`ARTICLE_TABLES`: the order's positions, the answer's copy of them and the service catalogue's
package positions) must name an article of its own Betrieb — one that is missing or another
Betrieb's is reported, whatever the order's state (Parts never deletes an article, so a finding
is a row written wrong). The label refresh leaves such a row alone (`unresolved`); this reports it.

Not checked here: a position's `labour_rate_id`, which names a platform rate
or agreement row by `rate_source` and is provenance, never read back (a rate
row is never deleted, ruling 178).
"""

import datetime as dt
from typing import Any

from sqlalchemy import ColumnElement
from sqlalchemy.orm import InstrumentedAttribute, Session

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
    ServiceOrderState,
)
from app.aftersales.models.service_package import ServicePackage, ServicePackagePosition
from app.aftersales.models.service_quick_choice import ServiceQuickChoice, ServiceQuickChoiceEntry
from app.aftersales.models.service_stay import ServiceOrderStay, ServiceStay
from app.aftersales.models.stay_payment import ServiceStayPayment
from app.aftersales.models.work_needs import (
    ServiceOrderJobQualification,
    ServicePackageQualification,
    ServiceWorkKind,
    ServiceWorkKindQualification,
)
from app.contact.public import contact_exists, contact_in_group, contact_is_merged, contact_reference_check
from app.core.base import utcnow
from app.core.reconciliation import ReconciliationRun, ReferenceCheck, RowsCheck, StateCheck, run_reconciliation
from app.parts.public import article_not_of_dealership
from app.planning.public import (
    PlannerList,
    booking_reference_check,
    booking_starts_elsewhere,
    list_entry_not_of_dealership,
)
from app.platform.public import (
    NumberRangeDocumentType,
    actor_reference_checks,
    dealership_group_of,
    dealership_reference_check,
    labour_rate_category_reference_check,
    location_reference_check,
    number_known_to_range_check,
    user_is_deactivated,
    user_reference_check,
)
from app.vehicle.public import (
    configuration_has_record,
    configuration_names_another_record,
    configuration_reference_check,
    configuration_untaken,
    vehicle_is_merged,
    vehicle_reference_check,
)

CONTEXT = "aftersales"

ACTOR_TABLES = (ServiceOrder, ServiceOrderJob, ServiceOrderJobAnswer, ServiceOrderJobAnswerLine, ServiceOrderPosition, ServiceStay,
                ServiceOrderStay, ServicePackage, ServicePackagePosition, ServiceOrderBooking, ServiceOrderNoShow,
                ServiceOrderBookingRelease, ServiceOrderClock, ServiceOrderWorkFollow,
                ServiceOrderWorkEnd, ServiceOrderClockCorrection, ServiceOrderQualityCheck,
                ServiceOrderTimeToBill, ServiceOrderBillingPackage, ServiceStayPayment,
                ServiceOrderBillingWithdrawal, ServiceOrderBillingInvoice, ServiceQuickChoice, ServiceQuickChoiceEntry,
                ServiceDueKind, ServiceDueDate, ServicePackageQualification, ServiceWorkKind,
                ServiceWorkKindQualification, ServiceOrderJobQualification)


# KAN-1389 (ADR-517 (8)): every copy of a planner list entry what work needs names (rule 2) must name an
# entry of that list of its own Betrieb. A finding is an entry the Betrieb deleted since (the label
# refresh keeps its last name and restamps it, so this is what reports it), another list's, or another
# Betrieb's (a row written wrong).
def _need_not_of_its_betrieb(
    kind: PlannerList, model: type[Any], column: InstrumentedAttribute[Any], label: str
) -> StateCheck:
    def where() -> ColumnElement[bool]:
        return list_entry_not_of_dealership(kind, column, model.tenant_id, correlate=model)

    return StateCheck(label=label, source_model=model, source_row_id_column=model.id, where=where)


def _need_reference_checks() -> list[StateCheck]:
    checks: list[StateCheck] = []
    for model in (ServicePackage, ServiceWorkKind, ServiceOrderJob):
        for kind, column in ((PlannerList.TECHNICIAN_TYPE, model.technician_type_id),
                             (PlannerList.WORKPLACE_TYPE, model.workplace_type_id)):
            checks.append(_need_not_of_its_betrieb(
                kind, model, column, f"{model.__tablename__}.{column.key} names no planning_{kind.value} of its business"))
    for qualified in (ServicePackageQualification, ServiceWorkKindQualification, ServiceOrderJobQualification):
        checks.append(_need_not_of_its_betrieb(
            PlannerList.QUALIFICATION, qualified, qualified.qualification_id,
            f"{qualified.__tablename__}.qualification_id names no planning_qualification of its business"))
    return checks

# A release decision still pending after this is a finding (the repair runs daily).
_RELEASE_GRACE = dt.timedelta(days=1)
# A planner's follow of a start or end of a job's work still pending after this is a finding (the repair runs daily).
_FOLLOW_GRACE = dt.timedelta(days=1)

_MERGE_GRACE = dt.timedelta(days=1)

# The order's contacts: the customer, the invoice recipient and the driver.
_CONTACT_COLUMNS: tuple[InstrumentedAttribute[Any], ...] = (
    ServiceOrder.contact_id,
    ServiceOrder.invoice_recipient_contact_id,
    ServiceOrder.driver_contact_id,
)


_OPEN = (ServiceOrderState.DRAFT, ServiceOrderState.ACCEPTED)


# KAN-1141: every Aftersales table naming a Parts article (rule 2's three-column pattern).
# `tests/aftersales/test_kan1141_article_reconciliation.py` fails on a mapped `article_id`
# missing here — a new table naming an article joins this tuple with its column.
# The answer's lines are an append-only copy of the job's (KAN-1005): reported, never touched.
# The service catalogue's article positions arrived with KAN-964 PR-6.
_ArticleTable = type[ServiceOrderPosition] | type[ServiceOrderJobAnswerLine] | type[ServicePackagePosition]
ARTICLE_TABLES: tuple[_ArticleTable, ...] = (ServiceOrderPosition, ServiceOrderJobAnswerLine, ServicePackagePosition)


def _names_an_article_outside_the_betrieb(model: _ArticleTable) -> StateCheck:
    return StateCheck(
        label=f"{model.__tablename__}.article_id names no article of its business",
        source_model=model,
        source_row_id_column=model.id,
        where=lambda: article_not_of_dealership(model.article_id, model.tenant_id, correlate=model),
    )


def _live() -> ColumnElement[bool]:
    return ServiceOrder.state != ServiceOrderState.CANCELLED


def _names_a_merged_contact(column: InstrumentedAttribute[Any]) -> StateCheck:
    return StateCheck(
        label=f"service_order.{column.key} names a merged contact",
        source_model=ServiceOrder,
        source_row_id_column=ServiceOrder.id,
        where=lambda: _live()
        & contact_is_merged(column, merged_before=utcnow() - _MERGE_GRACE).correlate(ServiceOrder),
    )


def _names_a_contact_outside_the_group(column: InstrumentedAttribute[Any]) -> StateCheck:
    def where() -> ColumnElement[bool]:
        group = dealership_group_of(ServiceOrder.tenant_id, correlate=ServiceOrder)
        named = contact_exists(column).correlate(ServiceOrder)
        return _live() & named & ~contact_in_group(column, group).correlate(ServiceOrder)

    return StateCheck(
        label=f"service_order.{column.key} names a contact outside the business's group",
        source_model=ServiceOrder,
        source_row_id_column=ServiceOrder.id,
        where=where,
    )

# KAN-862: how long the order's `configuration_attached` fact may be in flight (Stock's grace, KAN-633).
_OUTBOX_LAG_GRACE = dt.timedelta(hours=1)


def _names_an_untaken_configuration() -> StateCheck:
    """KAN-862 (KAN-633's rule for a host, rule 10): the order names a configuration vehicle still
    counts as never taken (`first_taken_at` null) an hour after the order last changed — its
    `aftersales.service_order.configuration_attached` fact was not consumed, so vehicle's purge
    could delete the car's only identification the day its safety net misses it. Any state: a
    reference is kept under its host. A configuration that is gone is the reference check's."""

    return StateCheck(
        label="service_order.vehicle_configuration_id names a configuration vehicle has not stamped as taken",
        source_model=ServiceOrder,
        source_row_id_column=ServiceOrder.id,
        where=lambda: configuration_untaken(ServiceOrder.vehicle_configuration_id, correlate=ServiceOrder)
        & (ServiceOrder.updated_at < utcnow() - _OUTBOX_LAG_GRACE),
    )


def _vin_entered_but_not_followed(model: type[ServiceOrder] | type[ServiceStay]) -> StateCheck:
    """KAN-862 (ADR-242 (4)): the row still names a car before its VIN although Vehicle linked that
    configuration to the car's record — and has not written it since, for the outbox grace or longer
    (the grace runs from the configuration's write, never the row's: an old order whose VIN is being
    entered right now is no alarm) — «the VIN arrives» ran its Vehicle half and not the workshop's (the
    request failed between them). Entering the VIN again finishes it (Vehicle's half is idempotent).
    Monitors, never repairs."""

    return StateCheck(
        label=f"{model.__tablename__} names a car before its VIN whose configuration has its record",
        source_model=model,
        source_row_id_column=model.id,
        where=lambda: model.vehicle_id.is_(None)
        & configuration_has_record(
            model.vehicle_configuration_id, correlate=model, unchanged_since=utcnow() - _OUTBOX_LAG_GRACE
        ),
    )


def _vin_corrected_but_not_followed(model: type[ServiceOrder] | type[ServiceStay]) -> StateCheck:
    """KAN-935 (ruling 234): the row names one car's record and its configuration, untouched for the
    outbox grace or longer, is linked to another — «VIN korrigieren» ran its Vehicle half, the
    workshop's failed, and Vehicle's could not be taken back. Entering the corrected VIN again
    finishes it. Monitors, never repairs. A past stay counts too: the correction takes every stay that
    names the configuration along (`vin_correction_car.read_car`)."""

    return StateCheck(
        label=f"{model.__tablename__} names another car than its configuration",
        source_model=model,
        source_row_id_column=model.id,
        where=lambda: model.vehicle_id.is_not(None)
        & configuration_names_another_record(
            model.vehicle_configuration_id,
            model.vehicle_id,
            correlate=model,
            unchanged_since=utcnow() - _OUTBOX_LAG_GRACE,
        ),
    )


CHECKS: list[ReferenceCheck | StateCheck | RowsCheck] = [
    *_need_reference_checks(),
    _names_an_untaken_configuration(),
    _vin_entered_but_not_followed(ServiceOrder),
    _vin_entered_but_not_followed(ServiceStay),
    _vin_corrected_but_not_followed(ServiceOrder),
    _vin_corrected_but_not_followed(ServiceStay),
    *(
        dealership_reference_check(
            label=f"{model.__tablename__}.tenant_id -> dealership.id",
            source_model=model,
            source_row_id_column=model.id,
            source_fk_column=model.tenant_id,
        )
        for model in ACTOR_TABLES
    ),
    location_reference_check(
        label="service_order.location_id -> location.id",
        source_model=ServiceOrder,
        source_row_id_column=ServiceOrder.id,
        source_fk_column=ServiceOrder.location_id,
    ),
    contact_reference_check(
        label="service_order.contact_id -> contact.id",
        source_model=ServiceOrder,
        source_row_id_column=ServiceOrder.id,
        source_fk_column=ServiceOrder.contact_id,
    ),
    contact_reference_check(
        label="service_order.invoice_recipient_contact_id -> contact.id",
        source_model=ServiceOrder,
        source_row_id_column=ServiceOrder.id,
        source_fk_column=ServiceOrder.invoice_recipient_contact_id,
    ),
    contact_reference_check(
        label="service_order.driver_contact_id -> contact.id",
        source_model=ServiceOrder,
        source_row_id_column=ServiceOrder.id,
        source_fk_column=ServiceOrder.driver_contact_id,
        nullable=True,
    ),
    vehicle_reference_check(
        label="service_order.vehicle_id -> vehicle_mdm.id",
        source_model=ServiceOrder,
        source_row_id_column=ServiceOrder.id,
        source_fk_column=ServiceOrder.vehicle_id,
        nullable=True,  # KAN-862: a car before its VIN names its configuration (ck_service_order_names_a_car)
    ),
    # KAN-862 (ADR-242): the configuration in mode record that names a car before its VIN.
    configuration_reference_check(
        label="service_order.vehicle_configuration_id -> vehicle_configuration.id",
        source_model=ServiceOrder,
        source_row_id_column=ServiceOrder.id,
        source_fk_column=ServiceOrder.vehicle_configuration_id,
        nullable=True,
    ),
    # KAN-813: the stay's car and location (ADR-213).
    vehicle_reference_check(
        label="service_stay.vehicle_id -> vehicle_mdm.id",
        source_model=ServiceStay,
        source_row_id_column=ServiceStay.id,
        source_fk_column=ServiceStay.vehicle_id,
        nullable=True,  # KAN-862: as the order's
    ),
    configuration_reference_check(
        label="service_stay.vehicle_configuration_id -> vehicle_configuration.id",
        source_model=ServiceStay,
        source_row_id_column=ServiceStay.id,
        source_fk_column=ServiceStay.vehicle_configuration_id,
        nullable=True,
    ),
    # KAN-1529: a due date's car (rule 2), and one still on a merged record after the merge consumer.
    vehicle_reference_check(
        label="service_due_date.vehicle_id -> vehicle_mdm.id",
        source_model=ServiceDueDate,
        source_row_id_column=ServiceDueDate.id,
        source_fk_column=ServiceDueDate.vehicle_id,
    ),
    StateCheck(
        label="service_due_date.vehicle_id names a merged vehicle record",
        source_model=ServiceDueDate,
        source_row_id_column=ServiceDueDate.id,
        where=lambda: vehicle_is_merged(
            ServiceDueDate.vehicle_id, updated_before=utcnow() - _MERGE_GRACE, correlate=ServiceDueDate
        ),
    ),
    location_reference_check(
        label="service_stay.location_id -> location.id",
        source_model=ServiceStay,
        source_row_id_column=ServiceStay.id,
        source_fk_column=ServiceStay.location_id,
    ),
    labour_rate_category_reference_check(
        label="service_order_position.labour_category_id -> labour_rate_category.id",
        source_model=ServiceOrderPosition,
        source_row_id_column=ServiceOrderPosition.id,
        source_fk_column=ServiceOrderPosition.labour_category_id,
        nullable=True,  # a text position names none
    ),
    labour_rate_category_reference_check(
        label="service_package_position.labour_category_id -> labour_rate_category.id",
        source_model=ServicePackagePosition,
        source_row_id_column=ServicePackagePosition.id,
        source_fk_column=ServicePackagePosition.labour_category_id,
        nullable=True,  # a text position names none
    ),
    *(_names_an_article_outside_the_betrieb(model) for model in ARTICLE_TABLES),
    *(_names_a_merged_contact(column) for column in _CONTACT_COLUMNS),
    *(_names_a_contact_outside_the_group(column) for column in _CONTACT_COLUMNS),
    StateCheck(
        label="service_order.vehicle_id names a merged vehicle record",
        source_model=ServiceOrder,
        source_row_id_column=ServiceOrder.id,
        where=lambda: _live()
        & vehicle_is_merged(ServiceOrder.vehicle_id, updated_before=utcnow() - _MERGE_GRACE, correlate=ServiceOrder),
    ),
    # KAN-817: who took a car is a contact id (rule 2) and follows a contact merge like the orders.
    StateCheck(
        label="service_stay.taken_by_contact_id names a merged contact",
        source_model=ServiceStay,
        source_row_id_column=ServiceStay.id,
        where=lambda: contact_is_merged(
            ServiceStay.taken_by_contact_id, merged_before=utcnow() - _MERGE_GRACE
        ).correlate(ServiceStay),
    ),
    # KAN-813: a running stay follows a vehicle merge like its orders (ADR-213).
    StateCheck(
        label="service_stay.vehicle_id names a merged vehicle record",
        source_model=ServiceStay,
        source_row_id_column=ServiceStay.id,
        where=lambda: ServiceStay.departed_at.is_(None)
        & vehicle_is_merged(ServiceStay.vehicle_id, updated_before=utcnow() - _MERGE_GRACE, correlate=ServiceStay),
    ),
    # KAN-812: the order in the planner.
    booking_reference_check(
        label="service_order.drop_off_booking_id -> planning_booking.id",
        source_model=ServiceOrder,
        source_row_id_column=ServiceOrder.id,
        source_fk_column=ServiceOrder.drop_off_booking_id,
        nullable=True,
    ),
    booking_reference_check(
        label="service_order.pick_up_booking_id -> planning_booking.id",
        source_model=ServiceOrder,
        source_row_id_column=ServiceOrder.id,
        source_fk_column=ServiceOrder.pick_up_booking_id,
        nullable=True,
    ),
    booking_reference_check(
        label="service_order_booking.booking_id -> planning_booking.id",
        source_model=ServiceOrderBooking,
        source_row_id_column=ServiceOrderBooking.id,
        source_fk_column=ServiceOrderBooking.booking_id,
    ),
    booking_reference_check(
        label="service_order_booking_release.booking_id -> planning_booking.id",
        source_model=ServiceOrderBookingRelease,
        source_row_id_column=ServiceOrderBookingRelease.id,
        source_fk_column=ServiceOrderBookingRelease.booking_id,
    ),
    StateCheck(
        label="service_order.drop_off_at differs from its slot in the planner",
        source_model=ServiceOrder,
        source_row_id_column=ServiceOrder.id,
        where=lambda: ServiceOrder.state.in_(_OPEN)
        & booking_starts_elsewhere(ServiceOrder.drop_off_booking_id, ServiceOrder.drop_off_at, correlate=ServiceOrder),
    ),
    StateCheck(
        label="service_order.pick_up_at differs from its slot in the planner",
        source_model=ServiceOrder,
        source_row_id_column=ServiceOrder.id,
        where=lambda: ServiceOrder.state.in_(_OPEN)
        & booking_starts_elsewhere(ServiceOrder.pick_up_booking_id, ServiceOrder.pick_up_at, correlate=ServiceOrder),
    ),
    # KAN-814 part 2c: the planner's follow of a start.
    booking_reference_check(
        label="service_order_work_follow.booking_id -> planning_booking.id",
        source_model=ServiceOrderWorkFollow,
        source_row_id_column=ServiceOrderWorkFollow.id,
        source_fk_column=ServiceOrderWorkFollow.booking_id,
        nullable=True,
    ),
    vehicle_reference_check(
        label="service_order_work_follow.vehicle_id -> vehicle_mdm.id",
        source_model=ServiceOrderWorkFollow,
        source_row_id_column=ServiceOrderWorkFollow.id,
        source_fk_column=ServiceOrderWorkFollow.vehicle_id,
    ),
    user_reference_check(
        label="service_order_work_follow.user_id -> user.id",
        source_model=ServiceOrderWorkFollow,
        source_row_id_column=ServiceOrderWorkFollow.id,
        source_fk_column=ServiceOrderWorkFollow.user_id,
    ),
    StateCheck(
        label="service_order_work_follow still pending after a day",
        source_model=ServiceOrderWorkFollow,
        source_row_id_column=ServiceOrderWorkFollow.id,
        where=lambda: ServiceOrderWorkFollow.followed_at.is_(None)
        & (ServiceOrderWorkFollow.requested_at < utcnow() - _FOLLOW_GRACE),
    ),
    # KAN-814 part 3: who corrected a clock.
    user_reference_check(
        label="service_order_clock_correction.corrected_by -> user.id",
        source_model=ServiceOrderClockCorrection,
        source_row_id_column=ServiceOrderClockCorrection.id,
        source_fk_column=ServiceOrderClockCorrection.corrected_by,
    ),
    # KAN-815: who checked the work.
    user_reference_check(
        label="service_order_quality_check.checked_by -> user.id",
        source_model=ServiceOrderQualityCheck,
        source_row_id_column=ServiceOrderQualityCheck.id,
        source_fk_column=ServiceOrderQualityCheck.checked_by,
    ),
    # KAN-1005: who took a payment at the handover.
    user_reference_check(
        label="service_stay_payment.taken_by -> user.id",
        source_model=ServiceStayPayment,
        source_row_id_column=ServiceStayPayment.id,
        source_fk_column=ServiceStayPayment.taken_by,
    ),
    # KAN-816: who chose a time to bill, who confirmed «Rechnungsbereit», the package's invoice recipient.
    user_reference_check(
        label="service_order_time_to_bill.chosen_by -> user.id",
        source_model=ServiceOrderTimeToBill,
        source_row_id_column=ServiceOrderTimeToBill.id,
        source_fk_column=ServiceOrderTimeToBill.chosen_by,
    ),
    user_reference_check(
        label="service_order.ready_for_billing_by -> user.id",
        source_model=ServiceOrder,
        source_row_id_column=ServiceOrder.id,
        source_fk_column=ServiceOrder.ready_for_billing_by,
        nullable=True,
    ),
    user_reference_check(
        label="service_order_billing_package.made_by -> user.id",
        source_model=ServiceOrderBillingPackage,
        source_row_id_column=ServiceOrderBillingPackage.id,
        source_fk_column=ServiceOrderBillingPackage.made_by,
    ),
    contact_reference_check(
        label="service_order_billing_package.invoice_recipient_contact_id -> contact.id",
        source_model=ServiceOrderBillingPackage,
        source_row_id_column=ServiceOrderBillingPackage.id,
        source_fk_column=ServiceOrderBillingPackage.invoice_recipient_contact_id,
    ),
    # KAN-964: who took «Rechnungsbereit» back.
    user_reference_check(
        label="service_order_billing_withdrawal.withdrawn_by -> user.id",
        source_model=ServiceOrderBillingWithdrawal,
        source_row_id_column=ServiceOrderBillingWithdrawal.id,
        source_fk_column=ServiceOrderBillingWithdrawal.withdrawn_by,
    ),
    # KAN-814 part 2d: the planner's end of a job's work.
    user_reference_check(
        label="service_order_work_end.done_by -> user.id",
        source_model=ServiceOrderWorkEnd,
        source_row_id_column=ServiceOrderWorkEnd.id,
        source_fk_column=ServiceOrderWorkEnd.done_by,
    ),
    StateCheck(
        label="service_order_work_end still pending after a day",
        source_model=ServiceOrderWorkEnd,
        source_row_id_column=ServiceOrderWorkEnd.id,
        where=lambda: ServiceOrderWorkEnd.ended_at.is_(None)
        & (ServiceOrderWorkEnd.requested_at < utcnow() - _FOLLOW_GRACE),
    ),
    StateCheck(
        label="service_order_booking_release still pending after a day",
        source_model=ServiceOrderBookingRelease,
        source_row_id_column=ServiceOrderBookingRelease.id,
        where=lambda: ServiceOrderBookingRelease.released_at.is_(None)
        & (ServiceOrderBookingRelease.requested_at < utcnow() - _RELEASE_GRACE),
    ),
    # KAN-866: the responsible advisor.
    user_reference_check(
        label="service_order.advisor_user_id -> user.id",
        source_model=ServiceOrder,
        source_row_id_column=ServiceOrder.id,
        source_fk_column=ServiceOrder.advisor_user_id,
        nullable=True,
    ),
    StateCheck(
        label="service_order.advisor_user_id names a deactivated user while the order is open",
        source_model=ServiceOrder,
        source_row_id_column=ServiceOrder.id,
        where=lambda: ServiceOrder.state.in_(_OPEN)
        & user_is_deactivated(ServiceOrder.advisor_user_id, correlate=ServiceOrder),
    ),
    *actor_reference_checks(*ACTOR_TABLES),
    # KAN-814: the person of a clock, who stopped it, and who marked a position done.
    user_reference_check(
        label="service_order_clock.user_id -> user.id",
        source_model=ServiceOrderClock,
        source_row_id_column=ServiceOrderClock.id,
        source_fk_column=ServiceOrderClock.user_id,
    ),
    user_reference_check(
        label="service_order_clock.stopped_by -> user.id",
        source_model=ServiceOrderClock,
        source_row_id_column=ServiceOrderClock.id,
        source_fk_column=ServiceOrderClock.stopped_by,
        nullable=True,
    ),
    user_reference_check(
        label="service_order_position.done_by -> user.id",
        source_model=ServiceOrderPosition,
        source_row_id_column=ServiceOrderPosition.id,
        source_fk_column=ServiceOrderPosition.done_by,
        nullable=True,
    ),
    # --- every number is one the business's number range has handed out (KAN-1335) ---
    number_known_to_range_check(
        label="service_order.order_number is not a number the business's range has handed out",
        source_model=ServiceOrder,
        source_row_id_column=ServiceOrder.id,
        tenant_column=ServiceOrder.tenant_id,
        number_column=ServiceOrder.order_number,
        document_type=NumberRangeDocumentType.SERVICE_ORDER,
    ),
]


def run(db: Session) -> ReconciliationRun:
    return run_reconciliation(db, context=CONTEXT, checks=CHECKS)
