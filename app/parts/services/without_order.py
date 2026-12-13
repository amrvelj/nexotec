"""The list «Teile ohne Auftrag» (KAN-1006 PR-2; Aftersales build slice 2, sections 3.6, 3.11 and
3.19; check 130 for two of its four ways, checks 131, 206 and 223; ruling 193, ruling 202; ADR-273,
ADR-274 (6), ADR-276, ADR-277).

What lies there today is the surplus of an arrival (ruling 93, check 111); a part that lost its
order joins with KAN-1006's «when plans change». Every Betrieb with Aftersales has the list, with
or without the switch «Parts» (section 3.19). Two of its four ways out are built here:

- **`write_off`** — «Abschreiben»: gone, with a reason, a name and a time (ruling 193: the manager
  and the role Parts, the API's matrix row `parts`). A reason is one of the Betrieb's write-off
  reasons; while that list is empty it is typed (ruling 202). Each write-off takes a number from
  Platform's range «Abschreibung» (check 206) and leaves at the value the pieces came with
  (decision 221): their arrival's unit value, exactly.
- **`assign_to_purpose`** — «Für anderen Auftrag»: pieces go to a line of another order, fully or
  in part (section 3.6). A call **of the order** (ADR-273): the order names its line's purpose and
  the line's rising sequence, Parts first, on the session handed in, committing. The pieces become
  a share of the purchase line they were bought on, ordered and arrived at once, at the value they
  came with; the line's article and location are checked against what the order says it needs.
  The order's side (choosing the line, «to order») is the bridge's, KAN-1006 PR-3.

«Ins Lager nehmen» (KAN-1007, the module Parts) and «Zurücksenden» (KAN-966) are not here.

**Locks** (`locks.py`): the master data (a write-off's reason) → the purposes (a call of the order)
→ the purchase line → its shares → the list's row, each `FOR UPDATE`, as `mark_arrived` takes them.

**Facts**, in the transaction of the movement (rule 4): `parts.goods.written_off` for Finance
(ADR-277: location, article, group, quantity, unit value, value, the write-off's number, the
supplier); a part taken for an order states `parts.goods.assigned_to_order` for Finance (the value
moves from the list to that order) and `parts.purchase_share.taken_from_list` for Aftersales, in
the share facts' one shape (ADR-356 (4)).
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError, UnprocessableEntityError
from app.parts.models.article import Article
from app.parts.models.article_location import PartsLocation
from app.parts.models.master_data import PartsReasonKind, Reason, Unit
from app.parts.models.purchase import (
    LABEL_LENGTH,
    MovementKind,
    PartsPurpose,
    PartWithoutOrder,
    PurchaseMovement,
    PurchaseOrder,
    PurchaseOrderLine,
    PurchaseShare,
)
from app.parts.models.supplier import Supplier
from app.parts.services import field_rules, purchase_facts, purchase_reads, purchases
from app.parts.services.article_prices import actor_name
from app.parts.services.locks import lock_master_data, lock_purposes
from app.parts.services.purchase_values import PartWithoutOrderView, Purpose, Superseded, TakenFromList, WrittenOff
from app.platform.public import NumberRangeDocumentType, allocate_number

WRITTEN_OFF_EVENT = "parts.goods.written_off"
ASSIGNED_TO_ORDER_EVENT = "parts.goods.assigned_to_order"
TAKEN_FROM_LIST_EVENT = "parts.purchase_share.taken_from_list"


def _refuse(reason: str, message: str, **details: Any) -> UnprocessableEntityError:
    return UnprocessableEntityError(message, details={"reason": reason, **details})


def _conflict(reason: str, message: str, **details: Any) -> ConflictError:
    return ConflictError(message, details={"reason": reason, **details})


def _not_found() -> NotFoundError:
    return NotFoundError("Not found.")


# --- reading the list -------------------------------------------------------------------------


def _views(db: Session, rows: list[PartWithoutOrder]) -> list[PartWithoutOrderView]:
    if not rows:
        return []
    lines = {
        row.id: row
        for row in db.scalars(
            select(PurchaseOrderLine).where(PurchaseOrderLine.id.in_({r.purchase_order_line_id for r in rows}))
        )
    }
    orders = {
        row.id: row
        for row in db.scalars(
            select(PurchaseOrder).where(PurchaseOrder.id.in_({l.purchase_order_id for l in lines.values()}))
        )
    }
    suppliers = {
        row.id: row
        for row in db.scalars(select(Supplier).where(Supplier.id.in_({o.supplier_id for o in orders.values()})))
    }
    locations = {
        row.id: row
        for row in db.scalars(
            select(PartsLocation).where(PartsLocation.id.in_({o.parts_location_id for o in orders.values()}))
        )
    }
    arrivals = {
        row.id: row
        for row in db.scalars(select(PurchaseMovement).where(PurchaseMovement.id.in_({r.arrival_id for r in rows})))
    }
    shares = {
        row.id: row
        for row in db.scalars(
            select(PurchaseShare).where(PurchaseShare.id.in_({a.share_id for a in arrivals.values() if a.share_id}))
        )
    }
    purposes = {
        row.id: row
        for row in db.scalars(select(PartsPurpose).where(PartsPurpose.id.in_({s.purpose_id for s in shares.values()})))
    }
    found = []
    for row in rows:
        line = lines[row.purchase_order_line_id]
        order = orders[line.purchase_order_id]
        supplier = suppliers[order.supplier_id]
        arrival = arrivals[row.arrival_id]
        share = shares.get(arrival.share_id) if arrival.share_id else None
        purpose = purposes.get(share.purpose_id) if share is not None else None
        found.append(
            PartWithoutOrderView(
                part_without_order_id=row.id,
                cause=row.cause,
                arrival_id=row.arrival_id,
                article_id=line.article_id,
                location_id=locations[order.parts_location_id].location_id,
                location_label=locations[order.parts_location_id].location_label,
                purchase_order_id=order.id,
                purchase_order_number=order.number,
                purchase_order_line_id=line.id,
                supplier_contact_id=supplier.contact_id,
                supplier_label=supplier.contact_label,
                came_with_order_number=purpose.order_number if purpose is not None else None,
                quantity=row.quantity,
                unit_value=arrival.unit_value,
                value=row.value,
                since=row.created_at,
            )
        )
    return found


def parts_without_order(db: Session, *, dealership_id: uuid.UUID) -> list[PartWithoutOrderView]:
    """What lies on the Betrieb's list now, oldest first. A Betrieb's list is short (what is left
    over from packs and lost orders, until it is used, returned or written off): read whole, as T11
    sorts and filters it in the browser (ADR-158, ADR-338)."""

    rows = db.scalars(
        select(PartWithoutOrder)
        .where(PartWithoutOrder.tenant_id == dealership_id, PartWithoutOrder.quantity > 0)
        .order_by(PartWithoutOrder.created_at, PartWithoutOrder.id)
    ).all()
    return _views(db, list(rows))


def part_without_order(
    db: Session, *, dealership_id: uuid.UUID, part_without_order_id: uuid.UUID
) -> PartWithoutOrderView:
    row = db.get(PartWithoutOrder, part_without_order_id)
    if row is None or row.tenant_id != dealership_id:
        raise _not_found()
    return _views(db, [row])[0]


# --- what both ways take ----------------------------------------------------------------------


def _row_for_update(
    db: Session, dealership_id: uuid.UUID, part_without_order_id: uuid.UUID
) -> tuple[PartWithoutOrder, PurchaseOrderLine, PurchaseMovement]:
    """The list's row with its purchase line, each `FOR UPDATE` — the line first, as every writer
    of a purchase takes them (`locks.py`) — and each read again under its lock
    (`populate_existing`): a figure the session read before the lock would let two calls take the
    same pieces (the review of 2026-12-13)."""

    line_id = db.scalar(
        select(PartWithoutOrder.purchase_order_line_id).where(
            PartWithoutOrder.id == part_without_order_id, PartWithoutOrder.tenant_id == dealership_id
        )
    )
    if line_id is None:
        raise _not_found()
    line = db.scalar(
        select(PurchaseOrderLine)
        .where(PurchaseOrderLine.id == line_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    row = db.scalar(
        select(PartWithoutOrder)
        .where(PartWithoutOrder.id == part_without_order_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    assert line is not None and row is not None
    arrival = db.get(PurchaseMovement, row.arrival_id)
    assert arrival is not None
    return row, line, arrival


def _check_quantity(db: Session, row: PartWithoutOrder, line: PurchaseOrderLine, quantity: Decimal) -> None:
    article = db.get(Article, line.article_id)
    assert article is not None
    unit = db.get(Unit, article.unit_id)
    field_rules.check_quantity(
        quantity, takes_decimals=bool(unit is not None and unit.takes_decimals), field="quantity"
    )
    if quantity > row.quantity:
        raise _conflict(
            "parts_without_order_quantity_above_list",
            "Fewer pieces lie on the list than were named.",
            onList=purchase_facts.qty(row.quantity),
            quantity=purchase_facts.qty(quantity),
        )


def _leave_list(
    row: PartWithoutOrder, quantity: Decimal, unit_value: Decimal | None, actor_id: uuid.UUID | None
) -> Decimal | None:
    """Lowers the row by `quantity` at the value the pieces came with; answers that value."""

    value = None if unit_value is None else quantity * unit_value
    row.quantity -= quantity
    if row.value is not None and value is not None:
        row.value -= value
    row.updated_by = actor_id
    return value


# --- «Abschreiben» ------------------------------------------------------------------------------


def _write_off_reason(
    db: Session, dealership_id: uuid.UUID, *, reason_id: uuid.UUID | None, reason_text: str | None
) -> tuple[uuid.UUID | None, str]:
    """Ruling 202: one of the business's write-off reasons; typed only while that list is empty."""

    listed = db.scalar(
        select(Reason.id).where(Reason.tenant_id == dealership_id, Reason.kind == PartsReasonKind.WRITE_OFF).limit(1)
    )
    typed = (reason_text or "").strip()
    if listed is not None:
        if reason_id is None or typed:
            raise _refuse(
                "parts_write_off_reason_from_list",
                "The reason is chosen from the business's write-off reasons.",
                field="reasonId",
            )
        reason = db.get(Reason, reason_id)
        if reason is None or reason.tenant_id != dealership_id or reason.kind is not PartsReasonKind.WRITE_OFF:
            raise _refuse(
                "parts_write_off_reason_unknown",
                "This is not one of the business's write-off reasons.",
                field="reasonId",
            )
        return reason.id, reason.name
    if reason_id is not None:
        raise _refuse(
            "parts_write_off_reason_unknown", "This is not one of the business's write-off reasons.", field="reasonId"
        )
    if not typed:
        raise _refuse("parts_write_off_reason_required", "A write-off needs a reason.", field="reasonText")
    if len(typed) > LABEL_LENGTH:
        raise _refuse(
            "parts_write_off_reason_too_long", "The reason is too long.", field="reasonText", maxLength=LABEL_LENGTH
        )
    return None, typed


def write_off(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    part_without_order_id: uuid.UUID,
    quantity: Decimal,
    reason_id: uuid.UUID | None = None,
    reason_text: str | None = None,
) -> WrittenOff:
    """«Abschreiben» for `quantity` pieces of one row of the list. Flushes; the caller commits
    (the route, under its idempotency key)."""

    lock_master_data(db, dealership_id)
    row, line, arrival = _row_for_update(db, dealership_id, part_without_order_id)
    _check_quantity(db, row, line, quantity)
    chosen_id, label = _write_off_reason(db, dealership_id, reason_id=reason_id, reason_text=reason_text)
    order = db.get(PurchaseOrder, line.purchase_order_id)
    location = db.get(PartsLocation, order.parts_location_id) if order is not None else None
    assert order is not None and location is not None
    number = allocate_number(
        db,
        dealership_id=dealership_id,
        document_type=NumberRangeDocumentType.PARTS_WRITE_OFF,
        location_id=location.location_id,
    ).number
    movement = PurchaseMovement(
        tenant_id=dealership_id,
        purchase_order_line_id=line.id,
        kind=MovementKind.WRITTEN_OFF,
        part_without_order_id=row.id,
        quantity_surplus=quantity,
        unit_value=arrival.unit_value,
        document_number=number,
        reason_id=chosen_id,
        reason_label=label,
        actor_id=actor_id,
        actor_label=actor_name(db, dealership_id=dealership_id, user_id=actor_id),
    )
    db.add(movement)
    value = _leave_list(row, quantity, arrival.unit_value, actor_id)
    db.flush()
    article = db.get(Article, line.article_id)
    assert article is not None
    purchase_facts.publish_goods(
        db,
        event_type=WRITTEN_OFF_EVENT,
        movement=movement,
        line=line,
        order=order,
        article=article,
        quantity=quantity,
        order_number=None,
        purpose_reference=None,
        document_number=number,
        part_without_order_id=row.id,
        write_off_reason=label,
        write_off_reason_id=chosen_id,
    )
    return WrittenOff(
        write_off_id=movement.id,
        document_number=number,
        quantity=quantity,
        value=value,
        reason=label,
        remaining=_views(db, [row])[0],
    )


# --- «Für anderen Auftrag» ------------------------------------------------------------------------


def assign_to_purpose(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    part_without_order_id: uuid.UUID,
    purpose: Purpose,
    article_id: uuid.UUID,
    location_id: uuid.UUID,
    quantity: Decimal,
    idempotency_key: str,
) -> TakenFromList | Superseded:
    """A call of the order: `quantity` pieces of one row of the list go to the order's line named
    by `purpose`, which needs `article_id` at `location_id`. Commits on the session handed in; a
    refusal leaves the rollback to the caller, as the order's other calls do."""

    purchases.check_purpose_shape(purpose)
    body = {
        "partWithoutOrderId": str(part_without_order_id),
        "reference": str(purpose.reference),
        "sequence": purpose.sequence,
        "orderNumber": purpose.order_number,
        "vehicleId": purchase_facts.text(purpose.vehicle_id),
        "articleId": str(article_id),
        "locationId": str(location_id),
        "quantity": purchase_facts.qty(quantity),
    }
    lock_purposes(db, dealership_id, [purpose.reference])
    answer = purchases.replayed_answer(
        db, dealership_id=dealership_id, idempotency_key=idempotency_key, call="assign_to_purpose", body=body
    )
    if answer is not None:
        movement = db.get(PurchaseMovement, uuid.UUID(answer["movementId"]))
        assert movement is not None and movement.share_id is not None and movement.part_without_order_id is not None
        share_row = db.get(PurchaseShare, movement.share_id)
        assert share_row is not None
        replay = TakenFromList(
            movement_id=movement.id,
            part_without_order_id=movement.part_without_order_id,
            quantity=movement.quantity_to_share,
            share=purchase_reads.view(db, share_row),
        )
        db.rollback()
        return replay
    known = purchase_reads.purposes_by_reference(db, dealership_id, [purpose.reference]).get(purpose.reference)
    if known is not None and purpose.sequence <= known.last_sequence:
        db.rollback()
        return Superseded(purpose_reference=known.reference, last_sequence=known.last_sequence)
    if (
        known is not None
        and None not in (known.vehicle_id, purpose.vehicle_id)
        and known.vehicle_id != purpose.vehicle_id
    ):
        # Refused before anything is written, and rolled back here, as «Bestellt» does.
        db.rollback()
        raise _conflict(
            "parts_purchase_purpose_car_changed",
            "This line of the order was bought for another car.",
            reference=str(purpose.reference),
        )
    row, line, arrival = _row_for_update(db, dealership_id, part_without_order_id)
    order = db.get(PurchaseOrder, line.purchase_order_id)
    location = db.get(PartsLocation, order.parts_location_id) if order is not None else None
    assert order is not None and location is not None
    if line.article_id != article_id:
        raise _conflict(
            "parts_without_order_other_article",
            "The part on the list is another article than the line needs.",
            articleId=str(line.article_id),
        )
    if location.location_id != location_id:
        raise _conflict(
            "parts_without_order_other_location",
            "The part on the list lies at another location than the order's.",
            locationId=str(location.location_id),
        )
    _check_quantity(db, row, line, quantity)

    if known is None:
        known = PartsPurpose(
            tenant_id=dealership_id,
            reference=purpose.reference,
            order_number=purpose.order_number.strip(),
            last_sequence=purpose.sequence,
            created_by=actor_id,
            updated_by=actor_id,
        )
        db.add(known)
        db.flush()
    known.last_sequence = purpose.sequence
    known.updated_by = actor_id
    if purpose.vehicle_id is not None and known.vehicle_id is None:
        known.vehicle_id = purpose.vehicle_id
    share = db.scalar(
        select(PurchaseShare)
        .where(PurchaseShare.purchase_order_line_id == line.id, PurchaseShare.purpose_id == known.id)
        .with_for_update()
    )
    if share is None:
        share = PurchaseShare(
            tenant_id=dealership_id,
            purchase_order_line_id=line.id,
            purpose_id=known.id,
            quantity_ordered=quantity,
            quantity_arrived=quantity,
            created_by=actor_id,
            updated_by=actor_id,
        )
        db.add(share)
    else:
        share.quantity_ordered += quantity
        share.quantity_arrived += quantity
        share.version += 1
        share.updated_by = actor_id
    value = _leave_list(row, quantity, arrival.unit_value, actor_id)
    if value is None:
        share.quantity_cost_unknown = (share.quantity_cost_unknown or Decimal(0)) + quantity
    else:
        share.value_arrived = (share.value_arrived or Decimal(0)) + value
    db.flush()
    movement = PurchaseMovement(
        tenant_id=dealership_id,
        purchase_order_line_id=line.id,
        share_id=share.id,
        kind=MovementKind.TAKEN_FROM_LIST,
        part_without_order_id=row.id,
        quantity_to_share=quantity,
        unit_value=arrival.unit_value,
        sequence=purpose.sequence,
        actor_id=actor_id,
        actor_label=actor_name(db, dealership_id=dealership_id, user_id=actor_id),
    )
    db.add(movement)
    db.flush()
    view = purchase_reads.view(db, share)
    article = db.get(Article, line.article_id)
    assert article is not None
    purchase_facts.publish_share(
        db,
        event_type=TAKEN_FROM_LIST_EVENT,
        dealership_id=dealership_id,
        view=view,
        change={
            "movementId": str(movement.id),
            "partWithoutOrderId": str(row.id),
            "quantity": purchase_facts.qty(quantity),
            "byUserId": purchase_facts.text(actor_id),
            "at": movement.recorded_at.isoformat(),
        },
    )
    purchase_facts.publish_goods(
        db,
        event_type=ASSIGNED_TO_ORDER_EVENT,
        movement=movement,
        line=line,
        order=order,
        article=article,
        quantity=quantity,
        order_number=known.order_number,
        purpose_reference=known.reference,
        part_without_order_id=row.id,
    )
    purchases.remember(
        db,
        dealership_id=dealership_id,
        idempotency_key=idempotency_key,
        call="assign_to_purpose",
        body=body,
        answer={"movementId": str(movement.id)},
    )
    taken = TakenFromList(movement_id=movement.id, part_without_order_id=row.id, quantity=quantity, share=view)
    db.commit()
    return taken
