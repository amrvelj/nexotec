"""The car leaves: the handover (D12) and «Fahrzeug geht: festhalten» — the one gate of a
stay's departure (KAN-817, AS1-14; build slice 1, table 3.4; ADR-213, Decision C; ADR-247;
decisions 77, 318; ruling 63; checks 38-42).

| What happens | In state | Result | Refused when |
| --- | --- | --- | --- |
| Handover: who takes the car (the customer, the driver, or another person by name), the key, the mileage | Here | Left. Every order of the stay that is ready for billing counts as handed over. | An order of the stay is not ready for billing (decision 77, check 39). The time lies before the arrival (decision 318). With a Kreditsperre: the payment is not recorded — amount and method (ruling 63; since KAN-1005 ruling 210, checks 38 and 52) — or is less than the total of the orders that leave (KAN-1005 D2 = A). |
| «Fahrzeug geht: festhalten» on a cancelled order: who took the car, and when | Here, and no live order holds the stay | Left | Another order holds the stay. The time lies before the arrival (check 41). |

**Every departure passes `_gate`, and `_depart` is the one writer of a stay's end**
(`tests/architecture/test_one_departure_writer.py` fails on a second write path). The mark
«nicht verkehrssicher» (the slice «flow B9») is one more check in `_gate`; no screen has a way
round it.

The departure is a fact of the stay: one step for the car, however many orders it holds
(check 40). Every order of the stay gets its history row and its workshop status worked out
again (handed over). Who took the car is never a company (criterion 3): the order's contact or
«the driver» is refused for a business contact, and another person is named. The name is
stored as it was shown, with the key, the mileage, the payment (KAN-1005: its own append-only
entries, `service_stay_payment`) and the orders with their
totals and terms (criterion 7). The mileage reaches `vehicle` through
`aftersales.service_stay.departed` (section 6), which `vehicle` records as a reading with the
source «service visit»; a lower one is kept with its flag, as at the arrival.

Locks: the car's merge lock, then its stay lock, then the stay's orders in id order, read
afresh (ADR-237), as every write that begins or joins a stay takes them.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.aftersales.models.service_billing import PaymentTermsSource
from app.aftersales.models.service_order import ServiceOrder, ServiceOrderState
from app.aftersales.models.service_stay import DepartureKind, ServiceOrderStay, ServiceStay, TakerKind
from app.aftersales.models.stay_payment import CORRECTION_REASON_LENGTH, PaymentMethod, ServiceStayPayment
from app.aftersales.services import billing_package, stays
from app.aftersales.services import service_order as orders
from app.contact.public import contact_display_name, get_contact_or_404
from app.core.base import utcnow
from app.core.concurrency import check_version
from app.core.errors import ConflictError, NotFoundError, UnprocessableEntityError
from app.core.outbox import OutboxEvent, publish
from app.platform.public import get_active_user_acting_in
from app.vehicle.public import current_mileage

DEPARTED_EVENT = "aftersales.service_stay.departed"
_NAME_LENGTH = 200
# A departure time typed a moment ahead of the server's clock is the same moment, not the future.
_CLOCK_SKEW = dt.timedelta(minutes=2)
# KAN-1005 (ruling 210): the largest amount the record holds (Numeric(12, 2)).
_MAX_PAYMENT = Decimal("9999999999.99")


@dataclass(frozen=True)
class PaymentInput:
    """KAN-1005 (ruling 210, check 52): what the customer with a Kreditsperre paid at the
    handover — the amount in CHF and how. Who took it and when are the desk's user and now."""

    amount: Decimal
    method: PaymentMethod


@dataclass(frozen=True)
class PaymentCorrectionInput:
    """A wrong payment entry is corrected by a new entry with a reason (ruling 210)."""

    amount: Decimal
    method: PaymentMethod
    reason: str


@dataclass(frozen=True)
class HandoverInput:
    taken_by: TakerKind
    key_handed_over: bool
    mileage: int
    taken_by_name: str | None = None
    # KAN-1005: replaces the tick «payment received» (ruling 210).
    payment: PaymentInput | None = None


@dataclass(frozen=True)
class CancelledDepartureInput:
    taken_by_name: str
    departed_at: dt.datetime


# --- the locks -------------------------------------------------------------------------------


def _lock_stay(db: Session, *, tenant_id: uuid.UUID, order_id: uuid.UUID) -> tuple[ServiceStay, list[ServiceOrder]]:
    """The car's merge lock, its stay lock, the running stay, then every order the stay holds in
    id order, read afresh. The order's car is not here (or the order is not held by its stay):
    409 `service_stay_car_not_here`."""

    for _ in range(3):
        row = db.execute(
            select(ServiceOrder.vehicle_id, ServiceOrder.vehicle_configuration_id).where(
                ServiceOrder.id == order_id, ServiceOrder.tenant_id == tenant_id
            )
        ).one_or_none()
        if row is None:
            raise NotFoundError(f"Service order {order_id} was not found.")
        # KAN-862: a car before its VIN is named, locked and found by its configuration.
        car = (
            orders.CarRef(vehicle_id=row.vehicle_id)
            if row.vehicle_id is not None
            else orders.CarRef(configuration_id=row.vehicle_configuration_id)
        )
        orders.lock_car(db, car)
        orders.lock_stay_car(db, tenant_id=tenant_id, car=car)
        named = (
            ServiceStay.vehicle_id == car.vehicle_id
            if car.vehicle_id is not None
            else and_(ServiceStay.vehicle_configuration_id == car.configuration_id, ServiceStay.vehicle_id.is_(None))
        )
        stay = db.scalar(
            select(ServiceStay)
            .where(ServiceStay.tenant_id == tenant_id, named, ServiceStay.departed_at.is_(None))
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        held = (
            list(
                db.scalars(
                    select(ServiceOrder)
                    .join(ServiceOrderStay, ServiceOrderStay.service_order_id == ServiceOrder.id)
                    .where(ServiceOrderStay.stay_id == stay.id)
                    .order_by(ServiceOrder.id)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
            )
            if stay is not None
            else []
        )
        requested = next((o for o in held if o.id == order_id), None)
        if stay is None or requested is None:
            current = db.execute(
                select(ServiceOrder.vehicle_id, ServiceOrder.vehicle_configuration_id).where(ServiceOrder.id == order_id)
            ).one()
            if (current.vehicle_id, current.vehicle_configuration_id if current.vehicle_id is None else None) != (
                car.vehicle_id, car.configuration_id
            ):
                continue  # a merge moved the order to another car meanwhile: follow it
            raise ConflictError(
                "The order's car is not in the house, so it cannot leave.",
                details={"reason": "service_stay_car_not_here"},
            )
        return stay, held
    raise ConflictError(
        "The order's car changed while it was leaving — reload it and try again.",
        details={"reason": "service_stay_departure_car_changed"},
    )


# --- the gate --------------------------------------------------------------------------------


def _live(held: list[ServiceOrder]) -> list[ServiceOrder]:
    return [o for o in held if o.state is not ServiceOrderState.CANCELLED]


def _numbers(held: list[ServiceOrder]) -> str:
    return ", ".join(o.order_number for o in held)


def _gate(*, stay: ServiceStay, held: list[ServiceOrder], order: ServiceOrder, kind: DepartureKind,
          at: dt.datetime) -> None:
    """Every departure passes here (decision 318): the orders of the stay and the time. The slice
    «flow B9» adds the mark «nicht verkehrssicher» as one more check."""

    if at < stay.arrived_at:
        raise UnprocessableEntityError(
            "The car cannot leave before it arrived — the time lies before its arrival.",
            details={"reason": "service_stay_departure_before_arrival", "arrivedAt": stay.arrived_at.isoformat()},
        )
    if at > utcnow() + _CLOCK_SKEW:
        raise UnprocessableEntityError(
            "A departure is recorded when it happened, never ahead of time.",
            details={"reason": "service_stay_departure_in_future"},
        )
    live = _live(held)
    if kind is DepartureKind.HANDOVER:
        not_ready = [o for o in live if o.state is not ServiceOrderState.READY_FOR_BILLING]
        if order.state is not ServiceOrderState.READY_FOR_BILLING and order not in not_ready:
            not_ready.append(order)
        if not_ready:
            raise ConflictError(
                f"The car cannot be handed over: service order {_numbers(not_ready)} is not ready for billing.",
                details={
                    "reason": "service_stay_order_not_ready_for_billing",
                    "orderNumbers": [o.order_number for o in not_ready],
                },
            )
        return
    if order.state is not ServiceOrderState.CANCELLED:
        raise ConflictError(
            f"Service order {order.order_number} is not cancelled — its car leaves with the handover.",
            details={"reason": "service_stay_order_not_cancelled"},
        )
    if live:
        raise ConflictError(
            f"The car cannot leave: service order {_numbers(live)} still holds it.",
            details={"reason": "service_stay_held_by_other_order", "orderNumbers": [o.order_number for o in live]},
        )


# --- the one writer --------------------------------------------------------------------------


@dataclass(frozen=True)
class _Departure:
    kind: DepartureKind
    at: dt.datetime
    taker: TakerKind | None
    taker_contact_id: uuid.UUID | None
    taker_name: str
    key_handed_over: bool | None
    mileage: int | None
    previous_mileage: int | None
    payment_received: bool | None
    record: dict[str, Any]


def last_known_mileage(db: Session, stay: ServiceStay) -> int | None:
    """The car's last known reading at its handover: the higher of the vehicle's own reading and this
    stay's arrival reading (KAN-1232). The arrival's reading reaches `vehicle` only through the
    `aftersales.service_stay…` event, delivered by the worker; until then the vehicle's reading is the
    one before this visit, and a departure below the arrival went unflagged. The arrival reading is
    aftersales' own data, so no read is added. KAN-862: a car before its VIN has no record yet, so
    only its arrival reading counts."""
    vehicle_reading = current_mileage(db, stay.vehicle_id) if stay.vehicle_id is not None else None
    readings = [r for r in (vehicle_reading, stay.arrival_mileage) if r is not None]
    return max(readings) if readings else None


def _depart(db: Session, *, stay: ServiceStay, held: list[ServiceOrder], actor_id: uuid.UUID,
            departure: _Departure) -> None:
    """The one writer of a stay's end: the departure, the history of every order the stay held,
    their workshop status, and the fact. Flushes; the caller commits."""

    stay.departed_at = departure.at
    stay.departed_by = actor_id
    stay.departure_kind = departure.kind
    stay.taken_by_kind = departure.taker
    stay.taken_by_contact_id = departure.taker_contact_id
    stay.taken_by_name = departure.taker_name
    stay.key_handed_over = departure.key_handed_over
    stay.departure_mileage = departure.mileage
    stay.departure_previous_mileage = departure.previous_mileage
    stay.payment_received = departure.payment_received
    stay.departure_record = departure.record
    stay.updated_by = actor_id
    db.flush()
    action = "service_order_handed_over" if departure.kind is DepartureKind.HANDOVER else "service_order_car_left"
    after = {"stayId": str(stay.id), **departure.record}
    for order in held:
        orders.record_order_change(db, order, action=action, actor_id=actor_id, after=after)
    publish(
        db,
        OutboxEvent(
            event_type=DEPARTED_EVENT,
            tenant_id=stay.tenant_id,
            producer=orders.PRODUCER,
            aggregate_type=stays.ENTITY_TYPE,
            aggregate_id=stay.id,
            payload=stays.stay_payload(stay),
        ),
    )


# --- what the handover reads -----------------------------------------------------------------


def business_parties(db: Session, *, group_id: uuid.UUID, order: ServiceOrder) -> tuple[bool, bool]:
    """D12's choices (criterion 3): whether the order's contact and its driver are companies,
    read live — a company is never offered as who takes the car."""

    contact = get_contact_or_404(db, group_id, order.contact_id).is_business
    driver = (
        get_contact_or_404(db, group_id, order.driver_contact_id).is_business if order.driver_contact_id else False
    )
    return contact, driver


def credit_blocked(db: Session, *, group_id: uuid.UUID, held: list[ServiceOrder]) -> bool:
    """Ruling 63 (check 38): an order of the stay is paid «at pick-up» because of a Kreditsperre —
    its package says so, or its invoice recipient has one now."""

    for order in _live(held):
        package = billing_package.package_of(db, order.id)
        if package is not None and package.payment_terms_source is PaymentTermsSource.CREDIT_BLOCK:
            return True
        if get_contact_or_404(db, group_id, order.invoice_recipient_contact_id).credit_block:
            return True
    return False


def _order_line(db: Session, order: ServiceOrder) -> dict[str, Any]:
    package = billing_package.package_of(db, order.id)
    return {
        "orderId": str(order.id),
        "orderNumber": order.order_number,
        "state": order.state.value,
        "readyForBillingAt": order.ready_for_billing_at.isoformat() if order.ready_for_billing_at else None,
        "total": str(package.rounded_total) if package is not None else None,
        "paymentTerms": package.payment_terms.value if package is not None and package.payment_terms else None,
        "paymentTermsDays": package.payment_terms_days if package is not None else None,
        "paymentTermsSource": package.payment_terms_source.value if package is not None else None,
    }


def _taker(db: Session, *, group_id: uuid.UUID, order: ServiceOrder, kind: TakerKind,
           name: str | None) -> tuple[uuid.UUID | None, str]:
    """Criterion 3: the order's contact («Auftraggeber»), the driver, or another person by name —
    never a company."""

    if kind is TakerKind.OTHER:
        text = (name or "").strip()
        if not text:
            raise UnprocessableEntityError(
                "Name the person who takes the car.", details={"reason": "service_stay_taker_name_required"}
            )
        if len(text) > _NAME_LENGTH:
            raise UnprocessableEntityError(
                f"A name has at most {_NAME_LENGTH} characters.",
                details={"reason": "service_stay_text_too_long", "field": "takenByName", "maxLength": _NAME_LENGTH},
            )
        return None, text
    contact_id = order.contact_id if kind is TakerKind.CONTACT else order.driver_contact_id
    # The name as D12 shows it: the order's own label (rule 2's copy), never a newer one the desk
    # did not see (criterion 7). The live contact only answers whether it is a company.
    shown = order.contact_label if kind is TakerKind.CONTACT else order.driver_label
    if contact_id is None:
        raise UnprocessableEntityError(
            f"Service order {order.order_number} has no driver — name the person who takes the car.",
            details={"reason": "service_stay_no_driver"},
        )
    contact = get_contact_or_404(db, group_id, contact_id)
    if contact.is_business:
        raise UnprocessableEntityError(
            f"{shown or contact_display_name(contact)} is a company, and a company cannot take a car — "
            "name the person who takes it.",
            details={"reason": "service_stay_taker_is_company"},
        )
    return contact.id, shown or contact_display_name(contact)


# --- the two screens -------------------------------------------------------------------------


def hand_over(
    db: Session, *, tenant_id: uuid.UUID, group_id: uuid.UUID, order_id: uuid.UUID, expected_version: int,
    actor_id: uuid.UUID, data: HandoverInput,
) -> ServiceStay:
    """D12 «Fahrzeug übergeben»: the car of the order leaves with every order of its stay
    (check 40). Takes its own locks, then judges If-Match on the order. Commits."""

    stay, held = _lock_stay(db, tenant_id=tenant_id, order_id=order_id)
    order = next(o for o in held if o.id == order_id)
    check_version(order.version, expected_version, entity_name="Service order")
    at = utcnow()
    _gate(stay=stay, held=held, order=order, kind=DepartureKind.HANDOVER, at=at)
    if not 0 <= data.mileage <= stays.MAX_MILEAGE:
        raise UnprocessableEntityError(
            f"A mileage is a whole number from 0 to {stays.MAX_MILEAGE:,}.".replace(",", "'"),
            details={"reason": "service_stay_mileage_invalid", "max": stays.MAX_MILEAGE},
        )
    if not data.key_handed_over:
        raise UnprocessableEntityError(
            "Confirm that the key was handed over.", details={"reason": "service_stay_key_not_handed_over"}
        )
    blocked = credit_blocked(db, group_id=group_id, held=held)
    if blocked and data.payment is None:
        raise ConflictError(
            "The invoice recipient has a credit block: the car leaves only once the payment is recorded — "
            "enter the amount and how it was paid.",
            details={"reason": "service_stay_payment_not_recorded"},
        )
    if not blocked and data.payment is not None:
        raise UnprocessableEntityError(
            "Only a handover with a credit block records a payment here; this one has none.",
            details={"reason": "service_stay_payment_not_asked"},
        )
    if data.payment is not None:
        _refuse_invalid_amount(data.payment.amount)
        _refuse_below_total(db, held=held, amount=data.payment.amount)
        taker_label = _payment_taker_label(db, tenant_id=tenant_id, user_id=actor_id)
    contact_id, name = _taker(db, group_id=group_id, order=order, kind=data.taken_by, name=data.taken_by_name)
    previous = last_known_mileage(db, stay)
    record = {
        "kind": DepartureKind.HANDOVER.value,
        "departedAt": at.isoformat(),
        "orders": [_order_line(db, o) for o in held],
        "takenBy": {"kind": data.taken_by.value, "contactId": str(contact_id) if contact_id else None, "name": name},
        "keyHandedOver": True,
        "keyTag": stay.key_tag,
        "mileage": data.mileage,
        "previousMileage": previous,
        "creditBlock": blocked,
        "paymentReceived": True if blocked else None,
        # KAN-1005 (ruling 210): the payment as recorded — amount, method, who took it, when.
        "payment": _payment_record(data.payment, taker_label, at) if data.payment is not None else None,
    }
    _depart(
        db, stay=stay, held=held, actor_id=actor_id,
        departure=_Departure(
            kind=DepartureKind.HANDOVER, at=at, taker=data.taken_by, taker_contact_id=contact_id, taker_name=name,
            key_handed_over=True, mileage=data.mileage, previous_mileage=previous,
            payment_received=True if blocked else None, record=record,
        ),
    )
    if data.payment is not None:
        db.add(
            ServiceStayPayment(
                tenant_id=stay.tenant_id, stay_id=stay.id, amount=data.payment.amount, method=data.payment.method,
                taken_by=actor_id, taken_by_label=taker_label, taken_at=at, created_by=actor_id,
                updated_by=actor_id,
            )
        )
        db.flush()
    db.commit()
    return stay


# --- the payment at the handover (KAN-1005 criterion 9; ruling 210, check 52) ---------------------


def _refuse_invalid_amount(amount: Decimal) -> None:
    if not amount.is_finite() or amount <= 0 or amount > _MAX_PAYMENT or amount != amount.quantize(Decimal("0.01")):
        raise UnprocessableEntityError(
            "An amount is more than CHF 0.00, in francs and Rappen.",
            details={"reason": "service_stay_payment_amount_invalid"},
        )


def leaving_total(db: Session, held: list[ServiceOrder]) -> Decimal:
    """What the orders that leave with the car cost the customer: the sum of their packages'
    totals, as «Rechnungsbereit» made them (every live order of a handover is ready for billing).
    The one rule for both the refusal below and D12's total (KAN-1073)."""

    total = Decimal("0.00")
    for order in _live(held):
        package = billing_package.package_of(db, order.id)
        if package is not None:
            total += package.rounded_total
    return total


def _refuse_below_total(db: Session, *, held: list[ServiceOrder], amount: Decimal) -> None:
    """KAN-1005 D2 = A (Anto, 2026-12-07): with a Kreditsperre the car leaves only once paid in
    full — the amount recorded is at least the total of the orders that leave. More is taken (the
    customer rounds up); less is refused, naming what is missing."""

    total = leaving_total(db, held)
    if amount < total:
        raise ConflictError(
            f"The payment is CHF {amount}, the orders that leave come to CHF {total}: CHF {total - amount} "
            "is missing. With a credit block the car leaves only once paid in full.",
            details={
                "reason": "service_stay_payment_below_total",
                "amount": str(amount),
                "total": str(total),
                "missing": str(total - amount),
            },
        )


def _payment_taker_label(db: Session, *, tenant_id: uuid.UUID, user_id: uuid.UUID) -> str:
    """Who took the payment: the user recording it, the name as it stands now (kept as it was)."""

    person = get_active_user_acting_in(db, dealership_id=tenant_id, user_id=user_id)
    if person is None:
        raise ConflictError(
            "You do not work in this business, so you cannot take a payment here.",
            details={"reason": "service_stay_payment_taker_not_acting"},
        )
    return person.label


def _payment_record(payment: PaymentInput | PaymentCorrectionInput, taker_label: str, at: dt.datetime) -> dict:
    return {
        "amount": str(payment.amount),
        "method": payment.method.value,
        "takenByLabel": taker_label,
        "takenAt": at.isoformat(),
    }


def correct_payment(
    db: Session, *, tenant_id: uuid.UUID, order_id: uuid.UUID, payment_id: uuid.UUID, expected_version: int,
    actor_id: uuid.UUID, data: PaymentCorrectionInput,
) -> ServiceStayPayment:
    """A wrong payment entry is corrected by a new entry with a reason (ruling 210, check 52); the
    entry itself is never changed — the database refuses it (ADR-276). The order's If-Match is
    judged; every order the stay held gets its history row (the order is the aggregate). An entry is
    corrected once: correct the latest. Commits."""

    entry = db.scalar(
        select(ServiceStayPayment)
        .join(ServiceOrderStay, ServiceOrderStay.stay_id == ServiceStayPayment.stay_id)
        .join(ServiceOrder, ServiceOrder.id == ServiceOrderStay.service_order_id)
        .where(
            ServiceStayPayment.id == payment_id,
            ServiceStayPayment.tenant_id == tenant_id,
            ServiceOrder.id == order_id,
            ServiceOrder.tenant_id == tenant_id,
        )
    )
    if entry is None:
        raise NotFoundError(f"Payment {payment_id} was not found on this order.")
    # The stay's orders in id order (ADR-237's order of locks), read afresh.
    held = list(
        db.scalars(
            select(ServiceOrder)
            .join(ServiceOrderStay, ServiceOrderStay.service_order_id == ServiceOrder.id)
            .where(ServiceOrderStay.stay_id == entry.stay_id)
            .order_by(ServiceOrder.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )
    order = next(o for o in held if o.id == order_id)
    check_version(order.version, expected_version, entity_name="Service order")
    reason = (data.reason or "").strip()
    if not reason:
        raise UnprocessableEntityError(
            "Say why the payment is corrected.", details={"reason": "service_stay_payment_correction_reason_required"}
        )
    if len(reason) > CORRECTION_REASON_LENGTH:
        raise UnprocessableEntityError(
            f"A reason has at most {CORRECTION_REASON_LENGTH} characters.",
            details={"reason": "service_stay_text_too_long", "field": "reason", "maxLength": CORRECTION_REASON_LENGTH},
        )
    _refuse_invalid_amount(data.amount)
    already = db.scalar(select(ServiceStayPayment.id).where(ServiceStayPayment.corrects_payment_id == entry.id))
    if already is not None:
        raise ConflictError(
            "This entry was corrected already — correct the latest entry.",
            details={"reason": "service_stay_payment_already_corrected", "correctedBy": str(already)},
        )
    at = utcnow()
    taker_label = _payment_taker_label(db, tenant_id=tenant_id, user_id=actor_id)
    correction = ServiceStayPayment(
        tenant_id=tenant_id, stay_id=entry.stay_id, amount=data.amount, method=data.method, taken_by=actor_id,
        taken_by_label=taker_label, taken_at=at, corrects_payment_id=entry.id, correction_reason=reason,
        created_by=actor_id, updated_by=actor_id,
    )
    db.add(correction)
    try:
        db.flush()
    except IntegrityError as exc:  # a second correction of the same entry, racing this one
        db.rollback()
        if "uq_service_stay_payment_corrects" not in str(exc.orig):
            raise
        raise ConflictError(
            "This entry was corrected already — correct the latest entry.",
            details={"reason": "service_stay_payment_already_corrected"},
        ) from exc
    before = {"paymentId": str(entry.id), "amount": str(entry.amount), "method": entry.method.value}
    after = {
        "stayId": str(entry.stay_id), "paymentId": str(correction.id), "correctsPaymentId": str(entry.id),
        **_payment_record(data, taker_label, at),
    }
    for held_order in held:
        orders.record_order_change(
            db, held_order, action="service_stay_payment_corrected", actor_id=actor_id, before=before, after=after,
            reason=reason,
        )
    db.commit()
    return correction


def record_cancelled_departure(
    db: Session, *, tenant_id: uuid.UUID, order_id: uuid.UUID, expected_version: int, actor_id: uuid.UUID,
    data: CancelledDepartureInput,
) -> ServiceStay:
    """«Fahrzeug geht: festhalten» on a cancelled order whose car is still here: who took it and
    when (check 41). Refused while another order holds the stay. Commits."""

    stay, held = _lock_stay(db, tenant_id=tenant_id, order_id=order_id)
    order = next(o for o in held if o.id == order_id)
    check_version(order.version, expected_version, entity_name="Service order")
    at = data.departed_at
    if at.tzinfo is None:
        raise UnprocessableEntityError(
            "A departure time names its time zone.", details={"reason": "service_stay_departure_time_without_zone"}
        )
    at = at.astimezone(dt.UTC)
    _gate(stay=stay, held=held, order=order, kind=DepartureKind.CANCELLED_ORDER, at=at)
    name = (data.taken_by_name or "").strip()
    if not name:
        raise UnprocessableEntityError(
            "Name the person who took the car.", details={"reason": "service_stay_taker_name_required"}
        )
    if len(name) > _NAME_LENGTH:
        raise UnprocessableEntityError(
            f"A name has at most {_NAME_LENGTH} characters.",
            details={"reason": "service_stay_text_too_long", "field": "takenByName", "maxLength": _NAME_LENGTH},
        )
    record = {
        "kind": DepartureKind.CANCELLED_ORDER.value,
        "departedAt": at.isoformat(),
        "orders": [_order_line(db, o) for o in held],
        "takenBy": {"kind": TakerKind.OTHER.value, "contactId": None, "name": name},
    }
    _depart(
        db, stay=stay, held=held, actor_id=actor_id,
        departure=_Departure(
            kind=DepartureKind.CANCELLED_ORDER, at=at, taker=TakerKind.OTHER, taker_contact_id=None,
            taker_name=name, key_handed_over=None, mileage=None, previous_mileage=None, payment_received=None,
            record=record,
        ),
    )
    db.commit()
    return stay
