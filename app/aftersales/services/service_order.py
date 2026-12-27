"""The workshop order's rules (KAN-810; Aftersales build slice 1, table 3.1).

| What happens | In state | Result | Refused when |
| --- | --- | --- | --- |
| New order | – | Draft, with its number | The contact or the invoice recipient is «Blocked» (ruling 2). The car is not identified (ruling 36). |
| A job is accepted | Draft | Accepted | – |
| Jobs and positions are changed | Draft, accepted | (`positions.py`) | Ready for billing, cancelled: the order is frozen |
| «Rechnungsbereit» | Accepted | Ready for billing | (KAN-816) |
| Cancel, with a reason | Draft, accepted | Cancelled | A clock has run on the order (decision 51) |
| Contact, invoice recipient, driver changed | Draft, accepted | – | Frozen |
| The responsible advisor changed (KAN-866) | Draft, accepted | – | Frozen; somebody who does not act in the Betrieb (422) |

This module is the one place these rules live; a route only calls it. A
refusal says why in one sentence and carries a `details.reason` the SPA
says in the user's language.

**«Blocked»** is the contact's «Gesperrt» with its reason (`blocked`; Anto,
2026-11-26, KAN-810 Q1 option 1), read from `contact.public` at the moment
of the action and never copied (Contacts FR-21: «named on every refusal»).
The credit block is not «Blocked»: an order for a credit-blocked customer
exists, and the credit block only changes how it is paid (3.7, check 38). A do-not-contact contact
is not refused: do-not-contact never stops service (Contacts FR-12). A merged
contact is refused, naming the contact it was merged into.

The number comes from the Betrieb's `service_order` range inside this
transaction (ADR-109): a refused or rolled back order consumes no number.
The contacts are group-scoped (ADR-014): another group's is a 404. Every
change is an audit row on the order (its history, exit criterion 6), and
the creation and the cancellation are facts in the outbox, in the same
transaction.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import uuid
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Exists, Select, and_, exists, func, or_, select, text
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from app.aftersales.models.order_planning import NoShowEnd, ReleaseCause, ServiceOrderNoShow
from app.aftersales.models.service_order import (
    JobAnswerState,
    ServiceOrder,
    ServiceOrderJob,
    ServiceOrderState,
    live_job,
)
from app.aftersales.models.service_stay import ServiceOrderStay, ServiceStay
from app.aftersales.services import advisor as order_advisor
from app.aftersales.services import booking_releases, no_shows, work_guard, workshop_status
from app.aftersales.services.car_names import configuration_car_label, name_of_recorded_car
from app.contact.public import (
    ContactLifecycleStatus,
    ContactRef,
    contact_display_name,
    get_contact_or_404,
    resolve_live_contact_id,
)
from app.core.audit import record_audit_event
from app.core.base import utcnow
from app.core.config import get_settings
from app.core.errors import ConflictError, NotFoundError, UnprocessableEntityError
from app.core.list_query import ListQuery, run_list_query
from app.core.outbox import OutboxEvent, publish
from app.core.relative_dates import today_in_session_zone
from app.platform.public import NumberRangeDocumentType, allocate_number, get_location_or_404
from app.vehicle.public import (
    CONFIGURATION_MODE_RECORD,
    PlateAnswer,
    PlateVersionRef,
    check_order_plate,
    configuration_held_by_another_host,
    get_configuration_for_host,
    get_vehicle_mdm_or_404,
    has_vehicle_data_connection,
    resolve_merged_vehicle_id,
)

ENTITY_TYPE = "service_order"
PRODUCER = "aftersales"
CREATED_EVENT = "aftersales.service_order.created"
CANCELLED_EVENT = "aftersales.service_order.cancelled"
# KAN-862 (ADR-242, KAN-270): the order took a configuration (a car before its VIN).
CONFIGURATION_ATTACHED_EVENT = "aftersales.service_order.configuration_attached"
# KAN-942 (ADR-441): the order takes in a new car on a plate the register knows on another car.
PLATE_ANSWERED_EVENT = "aftersales.service_order.plate_answered"

# Table 3.1: jobs, positions and the people of the order change only while it is open.
OPEN_STATES = frozenset({ServiceOrderState.DRAFT, ServiceOrderState.ACCEPTED})


# --- reading ------------------------------------------------------------------------------


def get_order_or_404(db: Session, *, tenant_id: uuid.UUID, order_id: uuid.UUID, lock: bool = False) -> ServiceOrder:
    """The Betrieb's order; another Betrieb's is a 404 (rule 7). `lock` takes the
    row for the write that follows, so two saves with one If-Match cannot both land."""

    stmt = select(ServiceOrder).where(ServiceOrder.id == order_id, ServiceOrder.tenant_id == tenant_id)
    if lock:
        stmt = stmt.with_for_update()
    order = db.scalar(stmt)
    if order is None:
        raise NotFoundError(f"Service order {order_id} was not found.")
    return order


def _waiting_for_answer(order_id_column: Any) -> Exists:
    """Worked out, never stored (section 3.9): a job of the order waits for the answer."""

    return exists().where(
        ServiceOrderJob.service_order_id == order_id_column,
        ServiceOrderJob.answer_state == JobAnswerState.WAITING,
        live_job(),
    )


def waiting_for_answer_ids(db: Session, order_ids: list[uuid.UUID]) -> set[uuid.UUID]:
    if not order_ids:
        return set()
    return set(
        db.scalars(
            select(ServiceOrderJob.service_order_id).where(
                ServiceOrderJob.service_order_id.in_(order_ids),
                ServiceOrderJob.answer_state == JobAnswerState.WAITING,
                live_job(),
            )
        )
    )


def answerable_order_ids(db: Session, order_ids: list[uuid.UUID]) -> set[uuid.UUID]:
    """KAN-1136: the orders with a group that can take an answer — a live job not stopped (D8
    lists exactly those; a group without a position can, check 150). The row menu disables
    «Antwort erfassen» on the others."""

    if not order_ids:
        return set()
    return set(
        db.scalars(
            select(ServiceOrderJob.service_order_id).where(
                ServiceOrderJob.service_order_id.in_(order_ids),
                ServiceOrderJob.stopped_at.is_(None),
                live_job(),
            )
        )
    )


# The chips of D1 this slice can work out today. «Arriving today» and «pick-up today» ask the
# appointment (KAN-812; decision 323: a list of a day is a question to the appointment, never a
# flag at a booking); «in the workshop» is worked out from the stay (KAN-813's ticket keeps it).
# KAN-866: «unassigned» is the module's unassigned queue (D-A-35): open orders nobody is
# responsible for — a leaver's handed to nobody, or an order from before the advisor existed.
# KAN-1248: «in the workshop» is every order whose car is in the house now — its stay arrived
# and has not departed — whatever the order's state (a cancelled order whose car is still here
# included: the car is in the house).
CHIPS = ("in_workshop", "waiting_for_answer", "ready_for_billing", "arriving_today", "pick_up_today", "unassigned")


def _today_bounds() -> tuple[dt.datetime, dt.datetime]:
    """Today in Swiss time, as UTC instants [start, end)."""

    today, zone = today_in_session_zone()
    start = dt.datetime.combine(today, dt.time.min, tzinfo=zone)
    end = dt.datetime.combine(today + dt.timedelta(days=1), dt.time.min, tzinfo=zone)
    return start.astimezone(dt.UTC), end.astimezone(dt.UTC)


def _no_show_open(order_id_column: Any) -> Exists:
    return exists().where(
        ServiceOrderNoShow.service_order_id == order_id_column, ServiceOrderNoShow.ended_at.is_(None)
    )


def _car_matches(q: str) -> list[ColumnElement[bool]]:
    """KAN-942: the car by its VIN or a part of it, and by its plate however it is spaced: the
    register writes «ZH 862900», the desk types «ZH 862 900»."""

    compact = "".join(q.split())
    if not compact:
        return []
    return [
        ServiceOrder.vehicle_vin.icontains(compact, autoescape=True),
        func.replace(ServiceOrder.vehicle_label, " ", "").icontains(compact, autoescape=True),
    ]


def list_orders(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    chip: str | None,
    q: str | None,
    query: ListQuery,
    narrowed_to: Sequence[ColumnElement[bool]] = (),
) -> tuple[list[ServiceOrder], str | None, int, bool]:
    """The order list (D1) on the list-query layer (KAN-848): the chip and
    the search narrow it, `query` filters and sorts over
    `order_grid.SERVICE_ORDER_COLUMNS`, scoped to the Betrieb. `narrowed_to`: one
    contact's orders (`contact_orders.orders_of`, KAN-1668)."""

    stmt: Select = select(ServiceOrder).where(*narrowed_to)
    if chip == "in_workshop":
        stmt = stmt.where(
            exists().where(
                ServiceOrderStay.service_order_id == ServiceOrder.id,
                ServiceOrderStay.stay_id == ServiceStay.id,
                ServiceStay.departed_at.is_(None),
            )
        )
    elif chip == "waiting_for_answer":
        stmt = stmt.where(ServiceOrder.state.in_(OPEN_STATES), _waiting_for_answer(ServiceOrder.id))
    elif chip == "ready_for_billing":
        stmt = stmt.where(ServiceOrder.state == ServiceOrderState.READY_FOR_BILLING)
    elif chip == "unassigned":
        stmt = stmt.where(ServiceOrder.state.in_(OPEN_STATES), ServiceOrder.advisor_user_id.is_(None))
    elif chip == "arriving_today":
        # The drop-off of an open order is today, and the car has not come yet (nor missed it).
        start, end = _today_bounds()
        stmt = stmt.where(
            ServiceOrder.state.in_(OPEN_STATES),
            ServiceOrder.drop_off_at >= start,
            ServiceOrder.drop_off_at < end,
            ~exists().where(ServiceOrderStay.service_order_id == ServiceOrder.id),
            ~_no_show_open(ServiceOrder.id),
        )
    elif chip == "pick_up_today":
        # The pick-up of an order not cancelled is today, and the car has not left yet.
        start, end = _today_bounds()
        stmt = stmt.where(
            ServiceOrder.state != ServiceOrderState.CANCELLED,
            ServiceOrder.pick_up_at >= start,
            ServiceOrder.pick_up_at < end,
            ~exists().where(
                ServiceOrderStay.service_order_id == ServiceOrder.id,
                ServiceOrderStay.stay_id == ServiceStay.id,
                ServiceStay.departed_at.is_not(None),
            ),
        )
    if q:
        # `%` and `_` typed into the search are letters, not wildcards.
        stmt = stmt.where(
            or_(
                ServiceOrder.order_number.icontains(q, autoescape=True),
                ServiceOrder.contact_label.icontains(q, autoescape=True),
                ServiceOrder.invoice_recipient_label.icontains(q, autoescape=True),
                ServiceOrder.vehicle_label.icontains(q, autoescape=True),
                *_car_matches(q),
            )
        )
    return run_list_query(
        db,
        stmt,
        model=ServiceOrder,
        scope=[ServiceOrder.tenant_id == tenant_id],
        query=query,
        count_threshold=get_settings().count_exact_threshold,
    )


# --- the people and the car -----------------------------------------------------------------


# --- a write racing a merge (KAN-837) ---------------------------------------------------


def _advisory_lock(db: Session, key: str) -> None:
    if db.get_bind().dialect.name != "postgresql":
        return
    digest = hashlib.sha256(key.encode()).digest()
    db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": int.from_bytes(digest[:8], "big", signed=True)})


def advisory_lock(db: Session, key: str) -> None:
    """A transaction-scoped advisory lock on `key` (Postgres; a no-op elsewhere) — for the
    context's other services (KAN-814: the person's clock lock)."""

    _advisory_lock(db, key)


def lock_order_contacts(db: Session, contact_ids: Iterable[uuid.UUID | None]) -> None:
    """Serialises a write naming these contacts with `aftersales.contact_merged`
    moving them (until the transaction ends). Taken before the contact is read
    and before the order row; in id order, so two writes never wait on each other.
    The consumer takes them down the merge chain instead (duplicate, then survivor;
    ADR-296): a write naming both a merged contact and its survivor, survivor's id first,
    can deadlock with it — Postgres aborts one side, and an aborted consumer is retried."""

    for contact_id in sorted({c for c in contact_ids if c is not None}):
        _advisory_lock(db, f"aftersales.order_contact:{contact_id}")


@dataclass(frozen=True)
class CarRef:
    """The car an order or a stay names (KAN-862, ADR-242 (2)): its record, or — before its VIN —
    the configuration in mode record that identifies it. Exactly one is set."""

    vehicle_id: uuid.UUID | None = None
    configuration_id: uuid.UUID | None = None

    def __post_init__(self) -> None:
        if (self.vehicle_id is None) == (self.configuration_id is None):
            raise ValueError("A car is named by its record or by its configuration, never both or neither.")


def car_of(row: ServiceOrder | ServiceStay) -> CarRef:
    """The car a row names: its record when it has one, else its configuration."""

    if row.vehicle_id is not None:
        return CarRef(vehicle_id=row.vehicle_id)
    return CarRef(configuration_id=row.vehicle_configuration_id)


def planner_car_id(order: ServiceOrder) -> uuid.UUID:
    """The car's id the planner's bookings carry (an opaque reference there): its record's, or —
    before its VIN — its configuration's (KAN-862, ADR-242 amended; PR-3 moves them to the record)."""

    car = car_of(order)
    car_id = car.vehicle_id or car.configuration_id
    assert car_id is not None
    return car_id


def live_planner_car_id(db: Session, order: ServiceOrder) -> uuid.UUID:
    """`planner_car_id` for a booking written now (KAN-972): a record merged into another is
    followed to the record the car lives on (`vehicle.public.resolve_merged_vehicle_id`). The
    order may still name the merged record — `aftersales.vehicle_merged` and Planning's
    `planning.bookings_on_vehicle_merged` consume the merge in no fixed order — and a booking
    written after Planning's consumer ran would otherwise keep the merged record for good."""

    if order.vehicle_id is not None:
        return resolve_merged_vehicle_id(db, order.vehicle_id)
    return planner_car_id(order)


def lock_stay_car(db: Session, *, tenant_id: uuid.UUID, car: CarRef) -> None:
    """KAN-813: serialises everything that begins a stay of this car at this Betrieb or
    joins one (decision 61). Taken before any order row of the car. A car before its VIN is
    keyed on its configuration (KAN-862)."""

    if car.vehicle_id is not None:
        _advisory_lock(db, f"aftersales.stay:{tenant_id}:{car.vehicle_id}")
    else:
        _advisory_lock(db, f"aftersales.stay:{tenant_id}:configuration:{car.configuration_id}")


def running_stay(db: Session, *, tenant_id: uuid.UUID, car: CarRef) -> ServiceStay | None:
    """The car's running stay at this Betrieb (ADR-213: at most one; ADR-242: per configuration
    while the car has no record)."""

    named = (
        ServiceStay.vehicle_id == car.vehicle_id
        if car.vehicle_id is not None
        else and_(ServiceStay.vehicle_configuration_id == car.configuration_id, ServiceStay.vehicle_id.is_(None))
    )
    return db.scalar(
        select(ServiceStay).where(ServiceStay.tenant_id == tenant_id, named, ServiceStay.departed_at.is_(None))
    )


def lock_order_configuration(db: Session, configuration_id: uuid.UUID | None) -> None:
    """KAN-862 (ADR-242 (2)): a car before its VIN — the configuration's lock stands where the
    car's merge lock stands for a car with its record (ADR-237 (2)'s order holds)."""

    if configuration_id is not None:
        _advisory_lock(db, f"aftersales.order_configuration:{configuration_id}")


def lock_car(db: Session, car: CarRef) -> None:
    """The first lock of a write naming the car: its merge lock, or its configuration's."""

    if car.vehicle_id is not None:
        lock_order_vehicle(db, car.vehicle_id)
    else:
        lock_order_configuration(db, car.configuration_id)


def lock_order_vehicle(db: Session, vehicle_id: uuid.UUID | None) -> None:
    """The same for the car and `aftersales.vehicle_merged`."""

    if vehicle_id is not None:
        _advisory_lock(db, f"aftersales.order_vehicle:{vehicle_id}")


@dataclass(frozen=True)
class _Party:
    id: uuid.UUID
    label: str


@dataclass(frozen=True)
class _Car(_Party):
    vin: str | None = None
    # KAN-942: what the desk answered about the plate, as far as the register still needs it.
    plate_answer: PlateAnswer = field(default_factory=PlateAnswer)


def _party(db: Session, *, group_id: uuid.UUID, contact_id: uuid.UUID, role: str, refuse_blocked: bool) -> _Party:
    """A contact of the group for `role` (`contact`, `invoice_recipient`, `driver`).
    Another group's is a 404 (rule 7)."""

    lock_order_contacts(db, [contact_id])
    contact = get_contact_or_404(db, group_id, contact_id)
    _refuse_merged(db, group_id=group_id, contact=contact)
    if refuse_blocked and contact.blocked:
        raise ConflictError(
            f"Contact {contact.contact_number} is blocked ({contact.blocked_reason or 'no reason given'}) "
            "— no service order can be opened or held for them.",
            details={
                "reason": "service_order_contact_blocked",
                "role": role,
                "contactNumber": contact.contact_number,
                "blockedReason": contact.blocked_reason,
            },
        )
    return _Party(id=contact.id, label=contact_display_name(contact)[:200])


def _refuse_merged(db: Session, *, group_id: uuid.UUID, contact: ContactRef) -> None:
    if contact.lifecycle_status is ContactLifecycleStatus.MERGED:
        survivor_id = resolve_live_contact_id(db, group_id=group_id, contact_id=contact.id)
        raise ConflictError(
            f"Contact {contact.contact_number} has been merged into another — choose the contact it was merged into.",
            details={
                "reason": "service_order_contact_merged",
                "mergedIntoContactId": str(survivor_id) if survivor_id else None,
            },
        )


def _vehicle(
    db: Session, *, tenant_id: uuid.UUID, group_id: uuid.UUID, vehicle_id: uuid.UUID | None, plate_answer: PlateAnswer
) -> _Car:
    """The car, identified (ruling 36): a record of the vehicle register, the
    live one when the id names a merged record; named by its plate, the one the
    desk's answer brings it included (KAN-942)."""

    if vehicle_id is None:
        raise UnprocessableEntityError(
            "The car is not identified — choose it among the vehicles or create it first.",
            details={"reason": "service_order_vehicle_not_identified"},
        )
    lock_order_vehicle(db, vehicle_id)
    live_id = resolve_merged_vehicle_id(db, vehicle_id)
    record = get_vehicle_mdm_or_404(db, live_id)
    taken = check_order_plate(
        db, tenant_id=tenant_id, group_id=group_id, answer=plate_answer, vehicle_id=record.id
    )
    name = name_of_recorded_car(db, tenant_id=tenant_id, vehicle_id=record.id, coming_plate=taken.plate)
    return _Car(
        id=record.id, label=name.label if name else record.vin, vin=record.vin, plate_answer=taken.answer
    )


def _configuration(
    db: Session, *, tenant_id: uuid.UUID, group_id: uuid.UUID, configuration_id: uuid.UUID, plate_answer: PlateAnswer
) -> _Car:
    """A car before its VIN (KAN-862, ADR-242 (1)): the configuration in mode record the
    configurator's «find the car» step made — typed (manual) only where the Betrieb has no
    vehicle-data connection (Anto, 2026-12-03), else refused; the plate is required. A configuration that already carries a VIN names a car that has
    or gets its record: it is chosen among the vehicles (its VIN arriving on an order comes with
    PR-3). Another Betrieb's configuration is a 404 (rule 7). A plate that is on another car of the
    group is answered first (Anto, 2026-12-24; KAN-942): 409 `plate_current_on_other_vehicle`."""

    lock_order_configuration(db, configuration_id)
    configuration = get_configuration_for_host(db, tenant_id=tenant_id, configuration_id=configuration_id)
    configuration.require_mode(host="service order", allowed=(CONFIGURATION_MODE_RECORD,))
    if configuration.source == "manual" and has_vehicle_data_connection(db, tenant_id=tenant_id):
        # Ruling 36: the car is identified. A Betrieb without a vehicle-data connection identifies
        # nothing through «find the car», so it may type the car (Anto, 2026-12-03, KAN-862).
        raise UnprocessableEntityError(
            "This business identifies cars through auto-i-dat — identify the car through «find the car» by "
            "Stammnummer, type approval or brand, model and type; it cannot be typed.",
            details={"reason": "service_order_configuration_not_identified"},
        )
    if configuration.vin or configuration.vehicle_id is not None:
        raise UnprocessableEntityError(
            "This car has its VIN — choose it among the vehicles.",
            details={"reason": "service_order_configuration_has_vin"},
        )
    if configuration_held_by_another_host(db, configuration.id):
        # A stock car's, an offer's or a valuation's configuration describes their car: shared, an edit at
        # the desk would change theirs (the fence of «record only», KAN-862).
        raise UnprocessableEntityError(
            "This identification belongs to a stock car, an offer or a valuation — identify the car for this order.",
            details={"reason": "service_order_configuration_held"},
        )
    if not (configuration.licence_plate or "").strip():
        raise UnprocessableEntityError(
            "A car without its VIN needs its plate.",
            details={"reason": "service_order_plate_required", "field": "licencePlate"},
        )
    taken = check_order_plate(
        db, tenant_id=tenant_id, group_id=group_id, answer=plate_answer, configuration_id=configuration.id
    )
    return _Car(
        id=configuration.id,
        label=configuration_car_label(plate=configuration.licence_plate, label=configuration.label),
        plate_answer=taken.answer,
    )


def snapshot(order: ServiceOrder) -> dict:
    return {
        "orderNumber": order.order_number,
        "state": order.state.value,
        "locationId": str(order.location_id),
        "orderDate": order.order_date.isoformat(),
        "contactId": str(order.contact_id),
        "contactLabel": order.contact_label,
        "invoiceRecipientContactId": str(order.invoice_recipient_contact_id),
        "invoiceRecipientLabel": order.invoice_recipient_label,
        "driverContactId": str(order.driver_contact_id) if order.driver_contact_id else None,
        "driverLabel": order.driver_label,
        "vehicleId": str(order.vehicle_id) if order.vehicle_id else None,
        "vehicleConfigurationId": str(order.vehicle_configuration_id) if order.vehicle_configuration_id else None,
        "vehicleLabel": order.vehicle_label,
        "vehicleVin": order.vehicle_vin,
        "advisorUserId": str(order.advisor_user_id) if order.advisor_user_id else None,
        "advisorLabel": order.advisor_label,
    }


def _event_payload(order: ServiceOrder, billing_package: dict | None = None) -> dict:
    """One payload shape for every event of the order (ADR-202). KAN-816: `readyForBillingAt`,
    `readyForBillingBy` and `billingPackage` (the package as it was made) are null until the
    order is ready for billing."""

    return {
        "serviceOrderId": str(order.id),
        "orderNumber": order.order_number,
        "state": order.state.value,
        "locationId": str(order.location_id),
        "orderDate": order.order_date.isoformat(),
        "contactId": str(order.contact_id),
        "invoiceRecipientContactId": str(order.invoice_recipient_contact_id),
        "driverContactId": str(order.driver_contact_id) if order.driver_contact_id else None,
        "vehicleId": str(order.vehicle_id) if order.vehicle_id else None,
        # KAN-862: a car before its VIN; the key vehicle's «configuration taken» consumer reads.
        "configurationId": str(order.vehicle_configuration_id) if order.vehicle_configuration_id else None,
        # KAN-862: the car's name as the order holds it (Planning's bookings follow it when the VIN arrives).
        "vehicleLabel": order.vehicle_label,
        "cancelledAt": order.cancelled_at.isoformat() if order.cancelled_at else None,
        "cancelledBy": str(order.cancelled_by) if order.cancelled_by else None,
        "cancelReason": order.cancel_reason,
        "readyForBillingAt": order.ready_for_billing_at.isoformat() if order.ready_for_billing_at else None,
        "readyForBillingBy": str(order.ready_for_billing_by) if order.ready_for_billing_by else None,
        "billingPackage": billing_package,
        # KAN-939: the car the order named before it took its record — set on `vehicle_identified` only.
        "fromCarId": None,
        # KAN-935: every car the order named before — set when a VIN is corrected only.
        "formerCarIds": None,
        # KAN-942: the desk's answer about the plate — set on `plate_answered` only.
        "plateAnswer": None,
    }


def publish_order_fact(
    db: Session,
    order: ServiceOrder,
    event_type: str,
    billing_package: dict | None = None,
    *,
    from_car_id: uuid.UUID | None = None,
    former_car_ids: Iterable[uuid.UUID] | None = None,
) -> None:
    """`from_car_id` (KAN-939) is given only with `…service_order.vehicle_identified`: the car the
    order named before it took its record (`planner_car_id` then, the id its planner bookings carry),
    so Planning moves those bookings and no others. `former_car_ids` (KAN-935) comes with it when a VIN
    is corrected: every car the order named before, so the bookings follow also when an earlier fact of
    the order is delivered after this one. Both are part of the order's one payload shape (ADR-202),
    null on every other fact, as `billingPackage` is."""

    payload = _event_payload(order, billing_package)
    if from_car_id is not None:
        payload["fromCarId"] = str(from_car_id)
    if former_car_ids is not None:
        payload["formerCarIds"] = sorted(str(car_id) for car_id in former_car_ids)
    _publish(db, order, event_type, payload)


def _publish(db: Session, order: ServiceOrder, event_type: str, payload: dict) -> None:
    publish(
        db,
        OutboxEvent(
            event_type=event_type,
            tenant_id=order.tenant_id,
            producer=PRODUCER,
            aggregate_type=ENTITY_TYPE,
            aggregate_id=order.id,
            payload=payload,
        ),
    )


def _publish_plate_answer(
    db: Session, order: ServiceOrder, answer: PlateAnswer, *, group_id: uuid.UUID, actor_id: uuid.UUID
) -> None:
    """KAN-942 (ADR-441): the order's own fact, from which Vehicle writes its register. The answer
    names the other car's assignments, never the plate (ADR-039)."""

    def named(ref: PlateVersionRef) -> dict:
        return {"plateId": str(ref.plate_id), "version": ref.version}

    joined = answer.wechselschild_with
    payload = _event_payload(order)
    payload["plateAnswer"] = {
        "groupId": str(group_id),
        "answeredBy": str(actor_id),
        "moveFrom": [named(ref) for ref in answer.move_from],
        "wechselschildWith": named(joined) if joined is not None else None,
    }
    _publish(db, order, PLATE_ANSWERED_EVENT, payload)


def record_order_change(
    db: Session,
    order: ServiceOrder,
    *,
    action: str,
    actor_id: uuid.UUID | None,
    before: dict | None = None,
    after: dict | None = None,
    reason: str | None = None,
    refresh: bool = True,
) -> None:
    """Every change of the order, its jobs and its positions: the order's version
    moves (the order is the aggregate), the history gets its audit row, and the
    workshop status is worked out again (KAN-813). `refresh=False`: the caller makes
    further changes in the same write and calls `workshop_status.refresh` once after
    the last of them, before it commits (KAN-1039)."""

    order.version += 1
    order.updated_by = actor_id
    order.updated_at = utcnow()
    record_audit_event(
        db,
        entity_type=ENTITY_TYPE,
        entity_id=order.id,
        tenant_id=order.tenant_id,
        action=action,
        actor_id=actor_id,
        before=before,
        after=after,
        reason=reason,
    )
    if refresh:
        workshop_status.refresh(db, order)


def refuse_frozen(order: ServiceOrder) -> None:
    """Table 3.1: a ready-for-billing or cancelled order is frozen."""

    if order.state not in OPEN_STATES:
        raise ConflictError(
            f"Service order {order.order_number} is {order.state.value.replace('_', ' ')} and can no longer be changed.",
            details={"reason": "service_order_frozen", "state": order.state.value},
        )


# --- the rules of table 3.1 -------------------------------------------------------------------


def create_order(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    group_id: uuid.UUID,
    actor_id: uuid.UUID,
    location_id: uuid.UUID,
    contact_id: uuid.UUID,
    invoice_recipient_contact_id: uuid.UUID | None,
    driver_contact_id: uuid.UUID | None,
    vehicle_id: uuid.UUID | None,
    vehicle_configuration_id: uuid.UUID | None = None,
    plate_answer: PlateAnswer | None = None,
) -> ServiceOrder:
    """A new order: a draft, with its number from the range (check 1). Refused for a
    blocked contact or invoice recipient (check 2) and for a car not identified. An
    order for a car that is here joins its running stay (KAN-813, decision 61, check 23).
    KAN-862 (ADR-242): the car is its record (`vehicle_id`) or, before its VIN, the
    configuration in mode record that identifies it (`vehicle_configuration_id`) — one of the
    two (422 `service_order_car_twice`); such an order is published with its `configurationId`
    (`aftersales.service_order.configuration_attached`, Vehicle keeps the configuration).
    KAN-942 (ADR-441): `plate_answer` is what the desk said about the car(s) the new car's plate is
    on. It is judged before the order is saved and stated with it
    (`aftersales.service_order.plate_answered`): Vehicle's consumer writes the register, so an order
    that is refused changes no plate."""

    # KAN-837: every contact first, in id order (a merge consumer moves what this commits).
    lock_order_contacts(db, [contact_id, invoice_recipient_contact_id, driver_contact_id])
    location = get_location_or_404(db, dealership_id=tenant_id, location_id=location_id)
    contact = _party(db, group_id=group_id, contact_id=contact_id, role="contact", refuse_blocked=True)
    recipient = (
        contact
        if invoice_recipient_contact_id is None or invoice_recipient_contact_id == contact.id
        else _party(
            db, group_id=group_id, contact_id=invoice_recipient_contact_id, role="invoice_recipient",
            refuse_blocked=True,
        )
    )
    driver = (
        _party(db, group_id=group_id, contact_id=driver_contact_id, role="driver", refuse_blocked=False)
        if driver_contact_id is not None
        else None
    )
    if vehicle_id is not None and vehicle_configuration_id is not None:
        raise UnprocessableEntityError(
            "Name the car once: by its record, or before its VIN by its identification.",
            details={"reason": "service_order_car_twice"},
        )
    answer = plate_answer or PlateAnswer()
    if vehicle_configuration_id is not None:
        car = _configuration(
            db, tenant_id=tenant_id, group_id=group_id, configuration_id=vehicle_configuration_id, plate_answer=answer
        )
        car_ref = CarRef(configuration_id=car.id)
    else:
        car = _vehicle(db, tenant_id=tenant_id, group_id=group_id, vehicle_id=vehicle_id, plate_answer=answer)
        car_ref = CarRef(vehicle_id=car.id)
    lock_stay_car(db, tenant_id=tenant_id, car=car_ref)

    now = utcnow()
    order = ServiceOrder(
        tenant_id=tenant_id,
        order_number=allocate_number(
            db, dealership_id=tenant_id, document_type=NumberRangeDocumentType.SERVICE_ORDER, location_id=location.id
        ).number,
        state=ServiceOrderState.DRAFT,
        location_id=location.id,
        location_label=location.name[:200],
        location_label_refreshed_at=now,
        order_date=today_in_session_zone()[0],
        contact_id=contact.id,
        contact_label=contact.label,
        contact_label_refreshed_at=now,
        invoice_recipient_contact_id=recipient.id,
        invoice_recipient_label=recipient.label,
        invoice_recipient_label_refreshed_at=now,
        driver_contact_id=driver.id if driver else None,
        driver_label=driver.label if driver else None,
        driver_label_refreshed_at=now if driver else None,
        vehicle_id=car_ref.vehicle_id,
        vehicle_configuration_id=car_ref.configuration_id,
        vehicle_label=car.label,
        vehicle_label_refreshed_at=now,
        vehicle_vin=car.vin,
        # KAN-866: the creator is the responsible advisor, when they act in the Betrieb.
        **order_advisor.default_advisor(db, tenant_id=tenant_id, actor_id=actor_id),
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(order)
    db.flush()
    record_audit_event(
        db,
        entity_type=ENTITY_TYPE,
        entity_id=order.id,
        tenant_id=tenant_id,
        action="service_order_created",
        actor_id=actor_id,
        after=snapshot(order),
    )
    stay = running_stay(db, tenant_id=tenant_id, car=car_ref)
    if stay is not None:
        db.add(ServiceOrderStay(tenant_id=tenant_id, service_order_id=order.id, stay_id=stay.id, joined_at=now,
                                created_by=actor_id, updated_by=actor_id))
        db.flush()
        record_audit_event(
            db, entity_type=ENTITY_TYPE, entity_id=order.id, tenant_id=tenant_id, action="service_order_joined_stay",
            actor_id=actor_id, after={"stayId": str(stay.id), "arrivedAt": stay.arrived_at.isoformat()},
        )
    workshop_status.refresh(db, order)
    publish_order_fact(db, order, CREATED_EVENT)
    if order.vehicle_configuration_id is not None:
        # The host's own fact (KAN-270): Vehicle stamps the configuration taken and keeps it.
        publish_order_fact(db, order, CONFIGURATION_ATTACHED_EVENT)
    if car.plate_answer.given:
        _publish_plate_answer(db, order, car.plate_answer, group_id=group_id, actor_id=actor_id)
    db.commit()
    db.refresh(order)
    return order


def change_parties(
    db: Session,
    *,
    order: ServiceOrder,
    group_id: uuid.UUID,
    actor_id: uuid.UUID,
    changes: dict[str, uuid.UUID | None],
) -> ServiceOrder:
    """Contact, invoice recipient, driver and the responsible advisor (table 3.1, last
    row; KAN-866). Open orders only; a blocked contact or invoice recipient is refused
    as at creation, an advisor who does not act in the Betrieb with 422. A price already
    entered keeps its price (ruling 178); a rate proposed from now on asks for the new
    invoice recipient's agreement (decision 66)."""

    refuse_frozen(order)
    before = snapshot(order)
    now = utcnow()
    new_contact_id = changes.get("contact_id")
    if new_contact_id is not None:
        party = _party(db, group_id=group_id, contact_id=new_contact_id, role="contact", refuse_blocked=True)
        order.contact_id, order.contact_label, order.contact_label_refreshed_at = party.id, party.label, now
    new_recipient_id = changes.get("invoice_recipient_contact_id")
    if new_recipient_id is not None:
        party = _party(
            db, group_id=group_id, contact_id=new_recipient_id, role="invoice_recipient",
            refuse_blocked=True,
        )
        order.invoice_recipient_contact_id = party.id
        order.invoice_recipient_label = party.label
        order.invoice_recipient_label_refreshed_at = now
    if "driver_contact_id" in changes:
        driver_id = changes["driver_contact_id"]
        if driver_id is None:
            order.driver_contact_id = order.driver_label = order.driver_label_refreshed_at = None
        else:
            party = _party(db, group_id=group_id, contact_id=driver_id, role="driver", refuse_blocked=False)
            order.driver_contact_id, order.driver_label, order.driver_label_refreshed_at = party.id, party.label, now
    if "advisor_user_id" in changes and changes["advisor_user_id"] != order.advisor_user_id:
        order_advisor.apply_advisor(
            order,
            order_advisor.resolve_advisor_change(db, tenant_id=order.tenant_id, advisor_user_id=changes["advisor_user_id"]),
        )
    after = snapshot(order)
    if after != before:
        record_order_change(db, order, action="service_order_parties_changed", actor_id=actor_id, before=before, after=after)
    db.commit()
    db.refresh(order)
    return order


def order_follows_accepted_job(order: ServiceOrder) -> None:
    """Table 3.1, «a job is accepted»: the first accepted job makes a draft order
    accepted (check 4). KAN-811's answer at the desk calls it."""

    if order.state is ServiceOrderState.DRAFT:
        order.state = ServiceOrderState.ACCEPTED


def cancel_order(
    db: Session, *, order: ServiceOrder, actor_id: uuid.UUID, reason: str, session_factory: Callable[[], Session]
) -> ServiceOrder:
    """Cancel, with a reason (check 10: who, when and why are kept). Refused on a
    frozen order, and once a clock has run on it — its jobs are declined instead
    (decision 51, check 9). KAN-812: an open no-show ends (decision 323), and every
    booking of the order is released in the planner after the commit, each on a
    session of its own (check 10, ADR-047)."""


    refuse_frozen(order)
    reason = reason.strip()
    if not reason:
        raise UnprocessableEntityError(
            "A cancellation needs its reason.", details={"reason": "service_order_cancel_reason_required"}
        )
    if work_guard.clock_has_run_on_order(db, tenant_id=order.tenant_id, order_id=order.id):
        raise ConflictError(
            f"Work has been clocked on service order {order.order_number}, so it cannot be cancelled — "
            "decline its jobs instead.",
            details={"reason": "service_order_clock_has_run"},
        )
    before = {"state": order.state.value}
    order.state = ServiceOrderState.CANCELLED
    order.cancelled_at = utcnow()
    order.cancelled_by = actor_id
    order.cancel_reason = reason
    no_shows.end_open(db, order, reason=NoShowEnd.CANCELLATION, actor_id=actor_id)
    decided = booking_releases.decide(
        db, order=order, cause=ReleaseCause.ORDER_CANCELLED, actor_id=actor_id, not_started_only=False
    )
    record_order_change(
        db, order, action="service_order_cancelled", actor_id=actor_id, before=before,
        after={"state": order.state.value, "bookingsReleased": [str(row.booking_id) for row in decided]},
        reason=reason,
    )
    publish_order_fact(db, order, CANCELLED_EVENT)
    db.commit()
    booking_releases.carry_out(session_factory, [row.id for row in decided])
    db.refresh(order)
    return order
