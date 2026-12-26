"""A workshop order's references follow their owners (KAN-837, follow-up of
KAN-810; slice section 6).

The order names its customer, invoice recipient and driver (contact), its car
(vehicle) and its location (platform) by id with a label — rule 2's
three-column pattern. Aftersales reads them only through each owner's
`public` and writes only its own rows, in its own transaction (ADR-047).

- **A contact merge** (`repoint_orders_on_contact_merge`, the consumer
  `aftersales.contact_merged`): every order naming the duplicate as
  customer, invoice recipient or driver moves to the end of the survivor's
  merge chain, whatever its state — an order ready for billing still names its
  invoice recipient, and a cancelled one is history that should resolve
  without a hop. The rate proposed from then on asks for the survivor's
  agreement (decision 66); a price already on the order keeps its price
  (ruling 178): nothing here touches a position.
- **A vehicle merge** (`repoint_orders_on_vehicle_merge`, the consumer
  `aftersales.vehicle_merged`): every order naming the merged record moves to
  the record the car lives on now, and so does every stay of the car
  (KAN-813, ADR-213). Two records were one car: when both had a running stay
  at one Betrieb, the car was received twice by mistake, so the stays become
  one — the survivor's running stay holds the duplicate's orders and the
  duplicate's stay row goes (its arrival stays in each order's history), so
  one running stay per car and Betrieb holds after the merge too.
- **Every order takes the new name** — on a merge and nightly, whatever its
  state (the ticket's criterion: «it takes the survivor's label»). Sales keeps
  a signed contract's name (Anto's ruling 1A, for Sales only); a ruling that a
  frozen workshop order keeps its name would change `_CONTACT_ROLES`' callers
  here and in `refresh_order_labels`.
- **The responsible advisor** (KAN-866): the same job re-reads the advisor's
  name through `platform.public.get_user_display_labels`; a deactivated
  user's name is kept and restamped.
- **Nightly** (`refresh_order_labels`, the daily job `aftersales.order_labels`,
  `.claude/rules/events-worker.md`): no `version` bump, a current label only
  restamped, an id naming nothing or a merged record left alone (the merge
  consumers move it), batches `FOR NO KEY UPDATE SKIP LOCKED`.
- **A position's labour category** (KAN-845): the same job re-reads each
  labour position's category name through `platform.public`. An open order's
  positions take a renamed category's name; a frozen order's (ready for
  billing, cancelled — table 3.1) keep the name they were billed under and are
  only restamped, so the gauge stays true. Prices and rate provenance are
  never touched (ruling 178).
- **An article line's article** (KAN-964 PR-4): the same job re-reads each
  article line's number and name through `parts.public.article_labels`, open
  orders taking the current ones, frozen orders restamped only.
- **A write racing a merge** is serialised by a transaction advisory lock on
  the contact's or the car's id (`service_order.lock_order_contacts`, `lock_order_vehicle`),
  which creating an order and changing its people take before they read the
  contact or the car, and the consumers before they read the orders: the
  write commits first and its order is moved, or it waits and reads the
  contact or the car merged.

Every order moved by a merge gets an audit row and a new version (an open
screen then saves as stale), with the system actor. Flushes only; the
consumer's harness commits with the processed-event row.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.aftersales.models.service_clock import ServiceOrderClock
from app.aftersales.models.service_order import LABEL_LENGTH, ServiceOrder, ServiceOrderPosition
from app.aftersales.models.service_stay import ServiceOrderStay, ServiceStay
from app.aftersales.services.car_names import CarName, name_of_recorded_car, names_of_rows
from app.aftersales.services.service_order import (
    OPEN_STATES,
    lock_order_contacts,
    lock_order_vehicle,
    record_order_change,
    snapshot,
)
from app.contact.public import (
    contact_display_name,
    get_contact_or_404,
    get_contact_sales_labels,
    resolve_live_contact_id,
)
from app.core.base import utcnow
from app.core.errors import NotFoundError
from app.core.merge_chain import locked_end_of_chain
from app.core.outbox_model import OutboxMessage
from app.parts.public import article_labels
from app.platform.public import get_location_labels, get_user_display_labels, labour_category_labels
from app.vehicle.public import (
    find_merged_vehicle_ids,
    resolve_merged_vehicle_id,
)

_BATCH = 500

# (id column, label column, stamp column) of each contact the order names.
_CONTACT_ROLES = (
    ("contact_id", "contact_label", "contact_label_refreshed_at"),
    ("invoice_recipient_contact_id", "invoice_recipient_label", "invoice_recipient_label_refreshed_at"),
    ("driver_contact_id", "driver_label", "driver_label_refreshed_at"),
)


# --- merges -------------------------------------------------------------------------------


def repoint_orders_on_contact_merge(
    db: Session, *, duplicate_id: uuid.UUID, target_id: uuid.UUID, target_label: str | None
) -> list[uuid.UUID]:
    """Move every order naming `duplicate_id` in any of its three roles to
    `target_id`, with `target_label` (None: a survivor the
    group cannot read — the id moves, the label waits for the nightly job).
    Returns the ids of the orders moved."""

    if duplicate_id == target_id:
        return []
    orders = list(
        db.scalars(
            select(ServiceOrder)
            .where(
                or_(
                    ServiceOrder.contact_id == duplicate_id,
                    ServiceOrder.invoice_recipient_contact_id == duplicate_id,
                    ServiceOrder.driver_contact_id == duplicate_id,
                )
            )
            .order_by(ServiceOrder.id)
            .with_for_update()
        )
    )
    now = utcnow()
    for order in orders:
        before = snapshot(order)
        for id_column, label_column, stamp_column in _CONTACT_ROLES:
            if getattr(order, id_column) != duplicate_id:
                continue
            setattr(order, id_column, target_id)
            if target_label is not None:
                setattr(order, label_column, target_label[:200])
                setattr(order, stamp_column, now)
        record_order_change(
            db, order, action="service_order_contact_merged", actor_id=None, before=before, after=snapshot(order),
            reason=f"contact {duplicate_id} merged into {target_id}",
        )
    # KAN-817: who took a car follows the merge too; the name stays as D12 showed it (criterion 7).
    for stay in db.scalars(
        select(ServiceStay).where(ServiceStay.taken_by_contact_id == duplicate_id).order_by(ServiceStay.id).with_for_update()
    ):
        stay.taken_by_contact_id = target_id
    db.flush()
    return [order.id for order in orders]


def handle_contact_merged(db: Session, message: OutboxMessage) -> list[uuid.UUID]:
    """`contact.merged` → `aftersales.contact_merged`. Delivery is unordered:
    the survivor is re-read from its owner (the end of its merge chain), as
    Sales' and Stock's consumers do; a chain that leaves the group or does not
    end falls back to the payload's survivor. Idempotent: a redelivery finds
    nothing left on the duplicate."""

    if message.tenant_id is None:
        raise ValueError(f"contact.merged message {message.id} has no tenant_id.")
    payload = message.payload or {}
    duplicate_id = uuid.UUID(payload["contactId"])
    survivor_id = uuid.UUID(payload["duplicateOfContactId"])
    lock_order_contacts(db, [duplicate_id])
    group_id = message.tenant_id
    # KAN-1001: the end of the chain read again under its lock, so a later
    # merge's consumer cannot pass it before this one has moved its orders.
    target_id = locked_end_of_chain(
        survivor_id,
        resolve_end=lambda start: resolve_live_contact_id(db, group_id=group_id, contact_id=start) or start,
        lock=lambda contact_id: lock_order_contacts(db, [contact_id]),
    )
    try:
        label: str | None = contact_display_name(get_contact_or_404(db, message.tenant_id, target_id))
    except NotFoundError:
        label = None
    return repoint_orders_on_contact_merge(db, duplicate_id=duplicate_id, target_id=target_id, target_label=label)


def repoint_orders_on_vehicle_merge(
    db: Session, *, duplicate_vehicle_id: uuid.UUID, survivor_vehicle_id: uuid.UUID
) -> list[uuid.UUID]:
    """Move every order naming the merged record onto the record the car lives
    on now (a merge delivered after a later one lands on the live record), with
    that record's label. The merge moves the duplicate's Kontrollschild too and states
    no plate fact, so the rows already on that record take their name again (KAN-942).
    Returns the ids moved."""

    live_id = resolve_merged_vehicle_id(db, survivor_vehicle_id)
    if live_id == duplicate_vehicle_id:
        return []
    _move_stays(db, duplicate_vehicle_id=duplicate_vehicle_id, live_id=live_id)
    orders = list(
        db.scalars(
            select(ServiceOrder)
            .where(ServiceOrder.vehicle_id == duplicate_vehicle_id)
            .order_by(ServiceOrder.id)
            .with_for_update()
        )
    )
    if not orders:
        _rename_rows_of_car(db, live_id)
        return []
    now = utcnow()
    before_by_order = {order.id: snapshot(order) for order in orders}
    for order in orders:
        order.vehicle_id = live_id
    names = names_of_rows(db, orders)
    for order in orders:
        before = before_by_order[order.id]
        if order.id in names:
            _name_order(order, names[order.id], now=now)
        record_order_change(
            db, order, action="service_order_vehicle_merged", actor_id=None, before=before, after=snapshot(order),
            reason=f"vehicle {duplicate_vehicle_id} merged into {live_id}",
        )
    db.flush()
    _rename_rows_of_car(db, live_id)
    return [order.id for order in orders]


def _name_order(order: ServiceOrder, name: CarName, *, now: dt.datetime) -> None:
    order.vehicle_label, order.vehicle_vin, order.vehicle_label_refreshed_at = name.label, name.vin, now


def _move_stays(db: Session, *, duplicate_vehicle_id: uuid.UUID, live_id: uuid.UUID) -> None:
    """KAN-813: the stays of the merged record follow the car (ADR-213). Flushes only."""

    now = utcnow()
    stays = list(
        db.scalars(
            select(ServiceStay)
            .where(ServiceStay.vehicle_id == duplicate_vehicle_id)
            .order_by(ServiceStay.id)
            .with_for_update()
        )
    )
    for stay in stays:
        kept = None
        if stay.departed_at is None:
            kept = db.scalar(
                select(ServiceStay)
                .where(
                    ServiceStay.tenant_id == stay.tenant_id,
                    ServiceStay.vehicle_id == live_id,
                    ServiceStay.departed_at.is_(None),
                )
                .with_for_update()
            )
        if kept is None:
            stay.vehicle_id = live_id
            name = name_of_recorded_car(
                db, tenant_id=stay.tenant_id, vehicle_id=live_id, configuration_id=stay.vehicle_configuration_id
            )
            if name is not None:
                stay.vehicle_label, stay.vehicle_label_refreshed_at = name.label, now
            continue
        # One car received twice: its orders join the running stay that stays.
        held = set(db.scalars(select(ServiceOrderStay.service_order_id).where(ServiceOrderStay.stay_id == kept.id)))
        for link in db.scalars(select(ServiceOrderStay).where(ServiceOrderStay.stay_id == stay.id)):
            if link.service_order_id in held:
                db.delete(link)
            else:
                link.stay_id = kept.id
        db.flush()
        db.delete(stay)
    db.flush()


def handle_vehicle_merged(db: Session, message: OutboxMessage) -> list[uuid.UUID]:
    """`vehicle.vehicle_mdm.merged` → `aftersales.vehicle_merged`."""

    survivor = (message.payload or {}).get("mergedIntoVehicleId")
    if not survivor:
        raise ValueError(f"vehicle.vehicle_mdm.merged message {message.id} names no mergedIntoVehicleId.")
    lock_order_vehicle(db, message.aggregate_id)
    return repoint_orders_on_vehicle_merge(
        db, duplicate_vehicle_id=message.aggregate_id, survivor_vehicle_id=uuid.UUID(survivor)
    )


# --- a plate recorded or ended (KAN-942) ----------------------------------------------------


def rename_cars_on_plate_fact(db: Session, message: OutboxMessage) -> int:
    """`vehicle.vehicle_plate.recorded` / `.ended` → the orders and stays naming that car take its name
    as the register now gives it (ADR-441). The plate is read from its owner, never from the fact
    (delivery is unordered); a Betrieb of another group reads its own register and so keeps its name.
    A label refresh: no version, no history; a current name is left alone. In id order, the orders
    before the stays. Returns the rows renamed."""

    return _rename_rows_of_car(db, uuid.UUID((message.payload or {})["vehicleId"]))


def _rename_rows_of_car(db: Session, vehicle_id: uuid.UUID) -> int:
    now = utcnow()
    renamed = 0
    orders = list(
        db.scalars(
            select(ServiceOrder)
            .where(ServiceOrder.vehicle_id == vehicle_id)
            .order_by(ServiceOrder.id)
            .with_for_update(key_share=True)
        )
    )
    names = names_of_rows(db, orders)
    for order in orders:
        name = names.get(order.id)
        if name is not None and (name.label, name.vin) != (order.vehicle_label, order.vehicle_vin):
            _name_order(order, name, now=now)
            renamed += 1
    db.flush()
    stays = list(
        db.scalars(
            select(ServiceStay)
            .where(ServiceStay.vehicle_id == vehicle_id)
            .order_by(ServiceStay.id)
            .with_for_update(key_share=True)
        )
    )
    names = names_of_rows(db, stays)
    for stay in stays:
        name = names.get(stay.id)
        if name is not None and name.label != stay.vehicle_label:
            stay.vehicle_label, stay.vehicle_label_refreshed_at = name.label, now
            renamed += 1
    db.flush()
    return renamed


# --- the nightly label refresh ------------------------------------------------------------


@dataclass
class RefreshReport:
    # (order id, column, old label, new label)
    changed: list[tuple[uuid.UUID, str, str | None, str]] = field(default_factory=list)
    restamped: int = 0
    # (order id, column): an id naming nothing, a merged contact or car, another Betrieb's location.
    unresolved: list[tuple[uuid.UUID, str]] = field(default_factory=list)
    # Labour positions' category names (KAN-845): (position id, old label, new label).
    positions_changed: list[tuple[uuid.UUID, str | None, str]] = field(default_factory=list)
    # A frozen order's position whose category was renamed: its name kept, restamped.
    positions_kept: list[uuid.UUID] = field(default_factory=list)
    # A position whose category names nothing in its Betrieb.
    positions_unresolved: list[uuid.UUID] = field(default_factory=list)


def _apply(
    order: ServiceOrder,
    label_column: str,
    stamp_column: str,
    current: str | None,
    *,
    now: dt.datetime,
    restamp: dict[str, list[uuid.UUID]],
    report: RefreshReport,
) -> None:
    """One label of one order: unresolved, restamped (still current), or changed."""

    if current is None:
        report.unresolved.append((order.id, label_column))
        return
    if current == getattr(order, label_column):
        restamp.setdefault(stamp_column, []).append(order.id)
        return
    report.changed.append((order.id, label_column, getattr(order, label_column), current))
    setattr(order, label_column, current)
    setattr(order, stamp_column, now)


def _refresh_position_labels(
    db: Session, batch: list[ServiceOrder], *, now: dt.datetime, report: RefreshReport
) -> None:
    """The labour positions of `batch`'s orders: an open order's take their
    category's current name, a frozen order's keep theirs; both are restamped.
    A position another writer holds is left for the next night."""

    orders = {order.id: order for order in batch}
    positions = list(
        db.scalars(
            select(ServiceOrderPosition)
            .where(
                ServiceOrderPosition.service_order_id.in_(orders),
                ServiceOrderPosition.labour_category_id.is_not(None),
            )
            .order_by(ServiceOrderPosition.id)
            .with_for_update(key_share=True, skip_locked=True)
        )
    )
    if not positions:
        return
    by_tenant: dict[uuid.UUID, set[uuid.UUID]] = {}
    for position in positions:
        assert position.labour_category_id is not None
        by_tenant.setdefault(position.tenant_id, set()).add(position.labour_category_id)
    labels = {
        tenant_id: labour_category_labels(db, dealership_id=tenant_id, category_ids=sorted(ids))
        for tenant_id, ids in by_tenant.items()
    }
    restamp: list[uuid.UUID] = []
    for position in positions:
        assert position.labour_category_id is not None
        found = labels[position.tenant_id].get(position.labour_category_id)
        if found is None:
            report.positions_unresolved.append(position.id)
            continue
        current = found.name[:LABEL_LENGTH]
        if current == position.labour_category_label:
            restamp.append(position.id)
        elif orders[position.service_order_id].state not in OPEN_STATES:
            report.positions_kept.append(position.id)
            restamp.append(position.id)
        else:
            report.positions_changed.append((position.id, position.labour_category_label, current))
            position.labour_category_label = current
            position.labour_category_label_refreshed_at = now
    db.flush()
    if restamp:
        db.execute(
            update(ServiceOrderPosition)
            .where(ServiceOrderPosition.id.in_(restamp))
            .values(labour_category_label_refreshed_at=now, updated_at=ServiceOrderPosition.updated_at)
            .execution_options(synchronize_session=False)
        )
        report.restamped += len(restamp)


def _refresh_article_labels(
    db: Session, batch: list[ServiceOrder], *, now: dt.datetime, report: RefreshReport
) -> None:
    """KAN-964 PR-4 (rule 2): the article lines of `batch`'s orders take their article's current
    number and name on an open order, a frozen order's keep theirs; both are restamped — as a
    labour position's category name (KAN-845). Prices and costs are never touched (decision 107)."""

    orders = {order.id: order for order in batch}
    positions = list(
        db.scalars(
            select(ServiceOrderPosition)
            .where(ServiceOrderPosition.service_order_id.in_(orders), ServiceOrderPosition.article_id.is_not(None))
            .order_by(ServiceOrderPosition.id)
            .with_for_update(key_share=True, skip_locked=True)
        )
    )
    if not positions:
        return
    by_tenant: dict[uuid.UUID, set[uuid.UUID]] = {}
    for position in positions:
        assert position.article_id is not None
        by_tenant.setdefault(position.tenant_id, set()).add(position.article_id)
    labels = {
        tenant_id: article_labels(db, dealership_id=tenant_id, article_ids=ids) for tenant_id, ids in by_tenant.items()
    }
    restamp: list[uuid.UUID] = []
    for position in positions:
        assert position.article_id is not None
        found = labels[position.tenant_id].get(position.article_id)
        if found is None:
            report.positions_unresolved.append(position.id)
            continue
        name = found.name[:LABEL_LENGTH]
        if (found.number, name) == (position.article_number, position.article_label):
            restamp.append(position.id)
        elif orders[position.service_order_id].state not in OPEN_STATES:
            report.positions_kept.append(position.id)
            restamp.append(position.id)
        else:
            report.positions_changed.append((position.id, position.article_label, name))
            position.article_number, position.article_label = found.number, name
            position.article_label_refreshed_at = now
    db.flush()
    if restamp:
        db.execute(
            update(ServiceOrderPosition)
            .where(ServiceOrderPosition.id.in_(restamp))
            .values(article_label_refreshed_at=now, updated_at=ServiceOrderPosition.updated_at)
            .execution_options(synchronize_session=False)
        )
        report.restamped += len(restamp)


def refresh_order_labels(db: Session, *, commit: Callable[[], None] | None = None) -> RefreshReport:
    """Re-read every order's labels — its three contacts, its car and its
    location — and its labour positions' category names, in id order, one
    `commit()` per batch read FOR NO KEY UPDATE SKIP LOCKED: an order another
    writer holds is left for the next night."""

    finish = commit or db.commit
    report = RefreshReport()
    last_id: uuid.UUID | None = None
    while True:
        stmt = (
            select(ServiceOrder).order_by(ServiceOrder.id).limit(_BATCH).with_for_update(key_share=True, skip_locked=True)
        )
        if last_id is not None:
            stmt = stmt.where(ServiceOrder.id > last_id)
        batch = list(db.scalars(stmt))
        if not batch:
            return report
        last_id = batch[-1].id
        contacts = get_contact_sales_labels(
            db, {getattr(o, column) for o in batch for column, _, _ in _CONTACT_ROLES if getattr(o, column)}
        )
        vehicle_ids = {o.vehicle_id for o in batch if o.vehicle_id is not None}
        merged_vehicles = find_merged_vehicle_ids(db, vehicle_ids)
        cars = names_of_rows(db, batch, merged_vehicle_ids=merged_vehicles)
        locations = get_location_labels(db, {o.location_id for o in batch})
        advisors = get_user_display_labels(db, {o.advisor_user_id for o in batch if o.advisor_user_id is not None})
        now = utcnow()
        restamp: dict[str, list[uuid.UUID]] = {}

        for order in batch:
            for id_column, label_column, stamp_column in _CONTACT_ROLES:
                contact_id = getattr(order, id_column)
                if contact_id is None:
                    continue
                found = contacts.get(contact_id)
                current = None if found is None or found.merged else found.label[:200]
                _apply(order, label_column, stamp_column, current, now=now, restamp=restamp, report=report)
            car = cars.get(order.id)
            if car is not None and car.vin != order.vehicle_vin:
                order.vehicle_vin = car.vin  # KAN-942: a copy written with the name, under its stamp
            _apply(
                order, "vehicle_label", "vehicle_label_refreshed_at", car.label if car is not None else None,
                now=now, restamp=restamp, report=report,
            )
            location = locations.get(order.location_id)
            _apply(
                order, "location_label", "location_label_refreshed_at",
                location.label[:200] if location and location.dealership_id == order.tenant_id else None,
                now=now, restamp=restamp, report=report,
            )
            # KAN-866: the advisor's name follows a rename; a deactivated user's name is kept
            # (only restamped), as every user label's (events-worker.md).
            if order.advisor_user_id is not None:
                user = advisors.get(order.advisor_user_id)
                _apply(
                    order, "advisor_label", "advisor_label_refreshed_at",
                    None if user is None else (order.advisor_label if user.deactivated else user.label[:200]),
                    now=now, restamp=restamp, report=report,
                )
        # A copy, refreshed on purpose: no version bump (an open screen would refuse its next save).
        db.flush()
        for stamp_column, order_ids in restamp.items():
            db.execute(
                update(ServiceOrder)
                .where(ServiceOrder.id.in_(order_ids))
                .values({stamp_column: now, "updated_at": ServiceOrder.updated_at})
                .execution_options(synchronize_session=False)
            )
            report.restamped += len(order_ids)
        _refresh_position_labels(db, batch, now=now, report=report)
        _refresh_article_labels(db, batch, now=now, report=report)
        _refresh_stay_labels(db, batch, now=now, report=report)
        _refresh_clock_labels(db, batch, now=now, report=report)
        finish()


def _refresh_stay_labels(db: Session, batch: list[ServiceOrder], *, now: dt.datetime, report: RefreshReport) -> None:
    """KAN-813: the stays of the batch's orders take their car's and location's name, as the
    order does (rule 2's copies; no version, a current label only restamped)."""

    stays = list(
        db.scalars(
            select(ServiceStay)
            .where(
                ServiceStay.id.in_(
                    select(ServiceOrderStay.stay_id).where(ServiceOrderStay.service_order_id.in_([o.id for o in batch]))
                )
            )
            .order_by(ServiceStay.id)
            .with_for_update(key_share=True, skip_locked=True)
        )
    )
    if not stays:
        return
    vehicle_ids = {stay.vehicle_id for stay in stays if stay.vehicle_id is not None}
    cars = names_of_rows(db, stays, merged_vehicle_ids=find_merged_vehicle_ids(db, vehicle_ids))
    locations = get_location_labels(db, {stay.location_id for stay in stays})
    for stay in stays:
        location = locations.get(stay.location_id)
        car = cars.get(stay.id)
        for label_column, stamp_column, current in (
            ("vehicle_label", "vehicle_label_refreshed_at", car.label if car is not None else None),
            (
                "location_label", "location_label_refreshed_at",
                location.label[:200] if location and location.dealership_id == stay.tenant_id else None,
            ),
        ):
            if current is None:
                report.unresolved.append((stay.id, label_column))
                continue
            if current != getattr(stay, label_column):
                report.changed.append((stay.id, label_column, getattr(stay, label_column), current))
                setattr(stay, label_column, current)
            else:
                report.restamped += 1
            setattr(stay, stamp_column, now)
    db.flush()


def _refresh_clock_labels(db: Session, batch: list[ServiceOrder], *, now: dt.datetime, report: RefreshReport) -> None:
    """KAN-814: the clocks of the batch's orders take their person's name as it now stands
    (rule 2's copy; a deactivated user's name is kept, an id naming nothing is reported)."""

    entries = list(
        db.scalars(
            select(ServiceOrderClock)
            .where(ServiceOrderClock.service_order_id.in_([o.id for o in batch]))
            .order_by(ServiceOrderClock.id)
            .with_for_update(key_share=True, skip_locked=True)
        )
    )
    if not entries:
        return
    users = get_user_display_labels(db, {entry.user_id for entry in entries})
    for entry in entries:
        found = users.get(entry.user_id)
        if found is None:
            report.unresolved.append((entry.id, "user_label"))
            continue
        current = found.label[:LABEL_LENGTH]
        if found.deactivated or current == entry.user_label:
            report.restamped += 1
        else:
            report.changed.append((entry.id, "user_label", entry.user_label, current))
            entry.user_label = current
        entry.user_label_refreshed_at = now
    db.flush()


_STAMP_COLUMNS = (
    ServiceOrder.contact_label_refreshed_at,
    ServiceOrder.invoice_recipient_label_refreshed_at,
    ServiceOrder.driver_label_refreshed_at,
    ServiceOrder.vehicle_label_refreshed_at,
    ServiceOrder.location_label_refreshed_at,
    # KAN-866: the responsible advisor's name.
    ServiceOrder.advisor_label_refreshed_at,
    ServiceOrderPosition.labour_category_label_refreshed_at,
    # KAN-964 PR-4: an article line's copy of its article's number and name.
    ServiceOrderPosition.article_label_refreshed_at,
    # KAN-813: the stay's copies of its car and location.
    ServiceStay.vehicle_label_refreshed_at,
    ServiceStay.location_label_refreshed_at,
    # KAN-814: a clock's copy of its person's name.
    ServiceOrderClock.user_label_refreshed_at,
)


def oldest_order_label_age_seconds(db: Session) -> float | None:
    """Age of the stalest label on a workshop order (any of its five, or a
    labour position's category name, KAN-845) — what
    the worker heartbeat records as `dms.label.age_seconds{label="aftersales.order"}`
    (CLAUDE.md rule 10). None when there is no order."""

    stamps = [db.scalar(select(func.min(column)).where(column.is_not(None))) for column in _STAMP_COLUMNS]
    present = [stamp for stamp in stamps if stamp is not None]
    if not present:
        return None
    stamp = min(present)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=dt.UTC)
    return (utcnow() - stamp).total_seconds()

