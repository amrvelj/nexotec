"""A part bought for an order: the calls of the order (KAN-1006 PR-1; Aftersales build slice 2,
sections 3.5, 3.11 and 6; decisions 101, 102, 173; rulings 29, 75, 93, 226; ADR-259, ADR-273,
ADR-274 (6), ADR-275, ADR-277, ADR-356).

The order reaches Parts **only by these calls**, through `parts.public` (ADR-273 (1)); Parts never
reads the order (decision 92) and consumes no Aftersales event. They are the first shape of
ADR-273 (2), **Parts first**: the order calls under its own row lock with a session of Parts' own
(ADR-047), each call commits here, and the order then commits its side — or makes the call that
takes it back (`take_back_arrival`).

- **`order_for_purposes`** — «Bestellt» (T9): one purchase order at one supplier and location,
  numbered from Platform's range «Teilebestellung» (decision 101, ADR-109), one line per article
  with the quantity ordered, the purchase price expected (net), a deposit, the expected date, and
  per line the shares of the order's lines it is bought for. A line may hold more than its shares
  (packs, ruling 93): what is left over arrives onto the list «Teile ohne Auftrag» (check 111).
  The supplier's order number is optional and asked about by nobody (ruling 226, check 110); an
  expected date in the past is refused (decision 173). Express is the only kind placed here; the
  refill for the shelf (Stock) comes with KAN-967.
- **`mark_arrived`** — the tick «arrived» (decision 102): for one share, a quantity; the purchase
  price can be corrected for this arrival. What the share still waits for goes to it, the rest —
  never more than the line holds beyond its shares — onto the list. «4 of 10 arrived» is the
  share's own figures (check 112).
- **`take_back_arrival`** — «not here after all» (decision 191): one arrival, whole, as long as
  its pieces still lie where it put them. That they may have moved on (fitted, used for another
  order) comes with the tickets that move them, and with them the partial take-back.
- **`change_expected_date`** — a new expected date for a purchase line, kept with name and time
  (section 3.5); every order the line is bought for is told.
- The reads — the shares as the order draws them, where every bought piece lies with its value —
  are `purchase_reads.py`; the plain values handed in and out are `purchase_values.py`.

**Order per line** (ADR-273 (3)). Every call names each purpose it touches with the order's
sequence for that line, which only rises. Under the purposes' locks (`locks.lock_purposes`) a call
whose idempotency key was seen answers as the first time, without acting again; one whose sequence
is not above the last applied answers `Superseded` and does nothing (check 220). A call naming
several purposes is superseded as a whole when any one of them is.

**Facts** (ADR-273 (4), ADR-277), in the transaction of the movement (rule 4):
`parts.purchase_share.arrived`, `.arrival_taken_back` and `.expected_date_changed` for Aftersales
(one shape: the share as it stands, and what changed); `parts.goods.received` and
`parts.goods.receipt_taken_back` for Finance, one per place the pieces went to — the order or the
list — with location, article and article group, quantity, unit value and value, the document
number (the purchase order's, ADR-356 (4)), the supplier and the order number (check 223).
Nothing consumes them before AS2-03's bridge and Finance.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Sequence
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError, UnprocessableEntityError
from app.core.idempotency import find_cached_response, store_response
from app.core.outbox import OutboxEvent, publish
from app.core.relative_dates import today_in_session_zone
from app.parts.models.article import Article
from app.parts.models.article_location import PartsLocation
from app.parts.models.master_data import Unit
from app.parts.models.purchase import (
    ORDER_NUMBER_LENGTH,
    SUPPLIER_ORDER_NUMBER_LENGTH,
    VALUE_SCALE,
    MovementKind,
    PartsPurpose,
    PartWithoutOrder,
    PlacedVia,
    PurchaseMovement,
    PurchaseOrder,
    PurchaseOrderKind,
    PurchaseOrderLine,
    PurchaseShare,
)
from app.parts.models.supplier import Supplier
from app.parts.services import field_rules, parts_settings, purchase_reads
from app.parts.services.article_prices import actor_name
from app.parts.services.locations import ensure_location_row
from app.parts.services.locks import lock_master_data, lock_purposes
from app.parts.services.purchase_values import (
    ArrivalTakenBack,
    Arrived,
    Ordered,
    PurchaseLineOrder,
    Purpose,
    Share,
    Superseded,
)
from app.parts.services.suppliers import ensure_supplier_row
from app.platform.public import NumberRangeDocumentType, allocate_number

ARRIVED_EVENT = "parts.purchase_share.arrived"
ARRIVAL_TAKEN_BACK_EVENT = "parts.purchase_share.arrival_taken_back"
EXPECTED_DATE_CHANGED_EVENT = "parts.purchase_share.expected_date_changed"
GOODS_RECEIVED_EVENT = "parts.goods.received"
GOODS_RECEIPT_TAKEN_BACK_EVENT = "parts.goods.receipt_taken_back"
_PRODUCER = "parts"
_SHARE_AGGREGATE = "purchase_share"
_MOVEMENT_AGGREGATE = "purchase_movement"
_ZERO = Decimal(0)


# --- refusals -------------------------------------------------------------------------------


def _refuse(reason: str, message: str, **details: Any) -> UnprocessableEntityError:
    return UnprocessableEntityError(message, details={"reason": reason, **details})


def _conflict(reason: str, message: str, **details: Any) -> ConflictError:
    return ConflictError(message, details={"reason": reason, **details})


def _not_found(reason: str) -> NotFoundError:
    return NotFoundError("Not found.", details={"reason": reason})


# --- the replay of a key ---------------------------------------------------------------------


def _replayed(
    db: Session, *, dealership_id: uuid.UUID, idempotency_key: str, call: str, body: dict[str, Any]
) -> dict[str, Any] | None:
    cached = find_cached_response(
        db, tenant_id=dealership_id, key=idempotency_key, path=f"parts.public.{call}", body=body
    )
    return None if cached is None else dict(cached.response_body)


def _remember(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    idempotency_key: str,
    call: str,
    body: dict[str, Any],
    answer: dict[str, Any],
) -> None:
    store_response(
        db,
        tenant_id=dealership_id,
        key=idempotency_key,
        path=f"parts.public.{call}",
        body=body,
        response_status=200,
        response_body=answer,
    )


def _text(value: Decimal | dt.date | uuid.UUID | None) -> str | None:
    if value is None:
        return None
    return value.isoformat() if isinstance(value, dt.date) else str(value)


def _fixed(value: Decimal | None, places: int) -> str | None:
    """A decimal as a plain decimal string at the stored scale (ADR-261: «4» and «4.000» are one
    quantity, and no exponent goes on the wire); a value that cannot be one is passed as written,
    for the field rules to refuse."""

    if value is None:
        return None
    try:
        fixed = value.quantize(Decimal(1).scaleb(-places))
    except InvalidOperation:
        return str(value)
    # More decimals than the scale keeps is no spelling of a stored value: passed as written, so
    # a key reused with it is refused as another call, never replayed as the rounded one.
    return format(fixed, "f") if fixed == value else str(value)


def _qty(value: Decimal | None) -> str | None:
    return _fixed(value, 3)


def _price(value: Decimal | None) -> str | None:
    return _fixed(value, 4)


def _money(value: Decimal | None) -> str | None:
    return _fixed(value, VALUE_SCALE)


# --- purposes and sequences -------------------------------------------------------------------


def _check_sequence(sequence: int) -> None:
    if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1:
        raise _refuse("parts_purchase_sequence_invalid", "A call names a sequence of 1 or more.")


def _superseded(purpose: PartsPurpose | None, sequence: int) -> Superseded | None:
    if purpose is not None and sequence <= purpose.last_sequence:
        return Superseded(purpose_reference=purpose.reference, last_sequence=purpose.last_sequence)
    return None


# --- the line's figures from its journal ------------------------------------------------------


def _line_for_update(db: Session, dealership_id: uuid.UUID, line_id: uuid.UUID) -> PurchaseOrderLine:
    line = db.scalar(
        select(PurchaseOrderLine)
        .where(PurchaseOrderLine.id == line_id, PurchaseOrderLine.tenant_id == dealership_id)
        .with_for_update()
    )
    if line is None:
        raise _not_found("parts_purchase_line_not_found")
    return line


def _share_of(
    db: Session, line: PurchaseOrderLine, purpose: PartsPurpose | None, *, lock: bool = True
) -> PurchaseShare:
    if purpose is None:
        raise _not_found("parts_purchase_share_not_found")
    query = select(PurchaseShare).where(
        PurchaseShare.purchase_order_line_id == line.id, PurchaseShare.purpose_id == purpose.id
    )
    share = db.scalar(query.with_for_update() if lock else query)
    if share is None:
        raise _not_found("parts_purchase_share_not_found")
    return share


def _takes_decimals(db: Session, article: Article) -> bool:
    unit = db.get(Unit, article.unit_id)
    return bool(unit is not None and unit.takes_decimals)


# --- facts ------------------------------------------------------------------------------------


def _share_payload(view: Share, *, change: dict[str, Any]) -> dict[str, Any]:
    return {
        "shareId": str(view.share_id),
        "purposeReference": str(view.purpose_reference),
        "orderNumber": view.order_number,
        "purchaseOrderId": str(view.purchase_order_id),
        "purchaseOrderNumber": view.purchase_order_number,
        "purchaseOrderLineId": str(view.purchase_order_line_id),
        "articleId": str(view.article_id),
        "supplierContactId": str(view.supplier_contact_id),
        "shareVersion": view.version,
        "quantityOrdered": _qty(view.quantity_ordered),
        "quantityArrived": _qty(view.quantity_arrived),
        "valueArrived": _money(view.value_arrived),
        "quantityCostUnknown": _qty(view.quantity_cost_unknown),
        "expectedDate": view.expected_date.isoformat(),
        "state": view.state.value,
        "change": change,
    }


def _publish_share(
    db: Session, *, event_type: str, dealership_id: uuid.UUID, view: Share, change: dict[str, Any]
) -> None:
    publish(
        db,
        OutboxEvent(
            event_type=event_type,
            tenant_id=dealership_id,
            producer=_PRODUCER,
            aggregate_type=_SHARE_AGGREGATE,
            aggregate_id=view.share_id,
            payload=_share_payload(view, change=change),
        ),
    )


def _publish_goods(
    db: Session,
    *,
    event_type: str,
    movement: PurchaseMovement,
    line: PurchaseOrderLine,
    order: PurchaseOrder,
    article: Article,
    quantity: Decimal,
    order_number: str | None,
    purpose_reference: uuid.UUID | None,
) -> None:
    """ADR-277: one movement of goods and value, for Finance."""

    location = db.get(PartsLocation, order.parts_location_id)
    supplier = db.get(Supplier, order.supplier_id)
    assert location is not None and supplier is not None
    value = None if movement.unit_value is None else quantity * movement.unit_value
    publish(
        db,
        OutboxEvent(
            event_type=event_type,
            tenant_id=movement.tenant_id,
            producer=_PRODUCER,
            aggregate_type=_MOVEMENT_AGGREGATE,
            aggregate_id=movement.id,
            payload={
                "movementId": str(movement.id),
                "locationId": str(location.location_id),
                "articleId": str(article.id),
                "articleGroupId": str(article.article_group_id),
                "quantity": _qty(quantity),
                "unitValue": _price(movement.unit_value),
                "value": _money(value),
                "documentNumber": order.number,
                "purchaseOrderLineId": str(line.id),
                "supplierContactId": str(supplier.contact_id),
                "forOrder": order_number is not None,
                "orderNumber": order_number,
                "purposeReference": _text(purpose_reference),
                "recordedAt": movement.recorded_at.isoformat(),
            },
        ),
    )


# --- «Bestellt» -------------------------------------------------------------------------------


def _order_body(
    *,
    supplier_contact_id: uuid.UUID,
    location_id: uuid.UUID,
    placed_via: PlacedVia,
    supplier_order_number: str | None,
    lines: Sequence[PurchaseLineOrder],
) -> dict[str, Any]:
    return {
        "supplierContactId": str(supplier_contact_id),
        "locationId": str(location_id),
        "placedVia": placed_via.value,
        "supplierOrderNumber": supplier_order_number,
        "lines": [
            {
                "articleId": str(line.article_id),
                "quantity": _qty(line.quantity),
                "unitPrice": _price(line.unit_price),
                "depositPerUnit": _price(line.deposit_per_unit),
                "expectedDate": line.expected_date.isoformat(),
                "shares": [
                    {
                        "reference": str(share.purpose.reference),
                        "sequence": share.purpose.sequence,
                        "orderNumber": share.purpose.order_number,
                        "vehicleId": _text(share.purpose.vehicle_id),
                        "quantity": _qty(share.quantity),
                    }
                    for share in line.shares
                ],
            }
            for line in lines
        ],
    }


def _clean_supplier_order_number(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    value = value.strip()
    if len(value) > SUPPLIER_ORDER_NUMBER_LENGTH:
        raise _refuse(
            "parts_purchase_supplier_order_number_too_long",
            "The supplier's order number is too long.",
            maxLength=SUPPLIER_ORDER_NUMBER_LENGTH,
        )
    return value


def _check_purpose_shape(purpose: Purpose) -> None:
    _check_sequence(purpose.sequence)
    if not purpose.order_number.strip() or len(purpose.order_number) > ORDER_NUMBER_LENGTH:
        raise _refuse("parts_purchase_order_number_invalid", "A share names the order's number.")


def _orderable_article(db: Session, dealership_id: uuid.UUID, article_id: uuid.UUID) -> Article:
    article = db.get(Article, article_id)
    if article is None or article.tenant_id != dealership_id:
        raise _refuse(
            "parts_purchase_article_unknown", "The article is not one of this business's.", articleId=str(article_id)
        )
    if article.merged_into_article_id is not None or not article.is_active:
        raise _conflict(
            "parts_purchase_article_inactive", "This article is no longer active.", articleId=str(article_id)
        )
    if article.in_house:
        # Ruling 192: neither ordered nor ticked «arrived».
        raise _conflict(
            "parts_purchase_article_in_house",
            "This article is in the house and is not ordered.",
            articleId=str(article_id),
        )
    return article


def order_for_purposes(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    group_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    supplier_contact_id: uuid.UUID,
    location_id: uuid.UUID,
    placed_via: PlacedVia,
    supplier_order_number: str | None,
    lines: Sequence[PurchaseLineOrder],
    idempotency_key: str,
) -> Ordered | Superseded:
    """«Bestellt»: one purchase order for the order's lines named in `lines`. Commits."""

    supplier_order_number = _clean_supplier_order_number(supplier_order_number)
    if not lines:
        raise _refuse("parts_purchase_without_lines", "A purchase order has at least one line.")
    named: list[Purpose] = []
    for line in lines:
        if not line.shares:
            raise _refuse("parts_purchase_line_without_share", "Each line is bought for at least one line of an order.")
        named.extend(share.purpose for share in line.shares)
    for purpose in named:
        _check_purpose_shape(purpose)
    by_reference: dict[uuid.UUID, Purpose] = {}
    for purpose in named:
        if purpose.reference in by_reference:
            # A line of an order is one article: it lies on one line of one purchase order.
            raise _refuse(
                "parts_purchase_purpose_named_twice",
                "A line of an order is named twice in one purchase order.",
                reference=str(purpose.reference),
            )
        by_reference[purpose.reference] = purpose
    body = _order_body(
        supplier_contact_id=supplier_contact_id,
        location_id=location_id,
        placed_via=placed_via,
        supplier_order_number=supplier_order_number,
        lines=lines,
    )

    # A call seen before answers as it did, before anything is asked of the supplier again: a
    # replay after the supplier lost its role is still the first call's answer. Read again under
    # the locks below, where two at once are decided.
    answer = _replayed(
        db, dealership_id=dealership_id, idempotency_key=idempotency_key, call="order_for_purposes", body=body
    )
    if answer is not None:
        found = _ordered_from(db, dealership_id=dealership_id, answer=answer)
        db.rollback()  # a replay reads what it answers, then leaves no transaction open
        return found
    # Lock order (locks.py): the supplier's contact → the master data → the purposes → rows.
    supplier = ensure_supplier_row(
        db, dealership_id=dealership_id, group_id=group_id, contact_id=supplier_contact_id, actor_id=actor_id
    )
    lock_master_data(db, dealership_id)
    lock_purposes(db, dealership_id, by_reference)
    answer = _replayed(
        db, dealership_id=dealership_id, idempotency_key=idempotency_key, call="order_for_purposes", body=body
    )
    if answer is not None:
        found = _ordered_from(db, dealership_id=dealership_id, answer=answer)
        db.rollback()
        return found
    purposes = purchase_reads.purposes_by_reference(db, dealership_id, by_reference)
    for reference, purpose in by_reference.items():
        superseded = _superseded(purposes.get(reference), purpose.sequence)
        if superseded is not None:
            db.rollback()
            return superseded
        known = purposes.get(reference)
        if (
            known is not None
            and None not in (known.vehicle_id, purpose.vehicle_id)
            and known.vehicle_id != purpose.vehicle_id
        ):
            # Refused before anything is written or a number taken.
            db.rollback()
            raise _conflict(
                "parts_purchase_purpose_car_changed",
                "This line of the order was bought for another car.",
                reference=str(reference),
            )

    location = ensure_location_row(
        db, dealership_id=dealership_id, location_id=location_id, actor_id=actor_id, field="locationId"
    )
    today, _zone = today_in_session_zone()
    days_ahead = parts_settings.date_ahead_days(db, dealership_id=dealership_id, location_id=location_id)
    articles: list[Article] = []
    for index, line in enumerate(lines):
        article = _orderable_article(db, dealership_id, line.article_id)
        decimals = _takes_decimals(db, article)
        field_rules.check_quantity(line.quantity, takes_decimals=decimals, field=f"lines[{index}].quantity")
        for share in line.shares:
            field_rules.check_quantity(share.quantity, takes_decimals=decimals, field=f"lines[{index}].shares.quantity")
        if sum((share.quantity for share in line.shares), _ZERO) > line.quantity:
            # «A quantity below what the line needs» (section 3.5).
            raise _refuse(
                "parts_purchase_quantity_below_shares",
                "The quantity ordered is below what the lines it is bought for need.",
                field=f"lines[{index}].quantity",
            )
        if line.unit_price is not None:
            field_rules.check_price(line.unit_price, field=f"lines[{index}].unitPrice")
        if line.deposit_per_unit is not None:
            field_rules.check_price(line.deposit_per_unit, field=f"lines[{index}].depositPerUnit")
        field_rules.check_coming_date(
            line.expected_date, today=today, days_ahead=days_ahead, field=f"lines[{index}].expectedDate"
        )
        articles.append(article)

    number = allocate_number(
        db, dealership_id=dealership_id, document_type=NumberRangeDocumentType.PARTS_ORDER, location_id=location_id
    ).number
    actor_label = actor_name(db, dealership_id=dealership_id, user_id=actor_id)
    order = PurchaseOrder(
        tenant_id=dealership_id,
        number=number,
        supplier_id=supplier.id,
        parts_location_id=location.id,
        kind=PurchaseOrderKind.EXPRESS,
        placed_via=placed_via,
        supplier_order_number=supplier_order_number,
        placed_by_label=actor_label,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(order)
    db.flush()
    for reference, purpose in by_reference.items():
        row = purposes.get(reference)
        if row is None:
            row = PartsPurpose(
                tenant_id=dealership_id,
                reference=reference,
                order_number=purpose.order_number.strip(),
                last_sequence=purpose.sequence,
                created_by=actor_id,
                updated_by=actor_id,
            )
            db.add(row)
            purposes[reference] = row
        else:
            row.last_sequence = purpose.sequence
            row.updated_by = actor_id
        if purpose.vehicle_id is not None and row.vehicle_id is None:
            # The plate itself is read with plan step 8 (check 222); nothing is stamped before.
            row.vehicle_id = purpose.vehicle_id
    db.flush()
    made: list[PurchaseShare] = []
    for line, article in zip(lines, articles, strict=True):
        row_line = PurchaseOrderLine(
            tenant_id=dealership_id,
            purchase_order_id=order.id,
            article_id=article.id,
            quantity_ordered=line.quantity,
            unit_price=line.unit_price,
            deposit_per_unit=line.deposit_per_unit,
            expected_date=line.expected_date,
            created_by=actor_id,
            updated_by=actor_id,
        )
        db.add(row_line)
        db.flush()
        for share_order in line.shares:
            row_share = PurchaseShare(
                tenant_id=dealership_id,
                purchase_order_line_id=row_line.id,
                purpose_id=purposes[share_order.purpose.reference].id,
                quantity_ordered=share_order.quantity,
                created_by=actor_id,
                updated_by=actor_id,
            )
            db.add(row_share)
            db.flush()
            made.append(row_share)
            db.add(
                PurchaseMovement(
                    tenant_id=dealership_id,
                    purchase_order_line_id=row_line.id,
                    share_id=row_share.id,
                    kind=MovementKind.ORDERED,
                    quantity_to_share=share_order.quantity,
                    unit_value=line.unit_price,
                    sequence=share_order.purpose.sequence,
                    actor_id=actor_id,
                    actor_label=actor_label,
                    recorded_at=order.placed_at,
                )
            )
        beyond = line.quantity - sum((share.quantity for share in line.shares), _ZERO)
        if beyond:
            db.add(
                PurchaseMovement(
                    tenant_id=dealership_id,
                    purchase_order_line_id=row_line.id,
                    kind=MovementKind.ORDERED,
                    quantity_surplus=beyond,
                    unit_value=line.unit_price,
                    actor_id=actor_id,
                    actor_label=actor_label,
                    recorded_at=order.placed_at,
                )
            )
    db.flush()
    views = tuple(purchase_reads.views(db, made))
    _remember(
        db,
        dealership_id=dealership_id,
        idempotency_key=idempotency_key,
        call="order_for_purposes",
        body=body,
        answer={"purchaseOrderId": str(order.id), "shareIds": [str(share.id) for share in made]},
    )
    placed = Ordered(purchase_order_id=order.id, purchase_order_number=order.number, shares=views)
    db.commit()
    return placed


def _ordered_from(db: Session, *, dealership_id: uuid.UUID, answer: dict[str, Any]) -> Ordered:
    order = db.get(PurchaseOrder, uuid.UUID(answer["purchaseOrderId"]))
    assert order is not None and order.tenant_id == dealership_id
    ids = [uuid.UUID(value) for value in answer["shareIds"]]
    shares = {row.id: row for row in db.scalars(select(PurchaseShare).where(PurchaseShare.id.in_(ids)))}
    return Ordered(
        purchase_order_id=order.id,
        purchase_order_number=order.number,
        shares=tuple(purchase_reads.views(db, [shares[share_id] for share_id in ids])),
    )


# --- «arrived» --------------------------------------------------------------------------------


def mark_arrived(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    purpose_reference: uuid.UUID,
    sequence: int,
    purchase_order_line_id: uuid.UUID,
    quantity: Decimal,
    unit_price: Decimal | None = None,
    idempotency_key: str,
) -> Arrived | Superseded:
    """The tick «arrived» for one share. `unit_price` corrects the purchase price for this arrival
    (net); without it the line's. What the share no longer waits for goes onto the list «Teile ohne
    Auftrag», never more than the line holds beyond its shares. Commits."""

    _check_sequence(sequence)
    body = {
        "purposeReference": str(purpose_reference),
        "sequence": sequence,
        "purchaseOrderLineId": str(purchase_order_line_id),
        "quantity": _qty(quantity),
        "unitPrice": _price(unit_price),
    }
    lock_purposes(db, dealership_id, [purpose_reference])
    answer = _replayed(db, dealership_id=dealership_id, idempotency_key=idempotency_key, call="mark_arrived", body=body)
    if answer is not None:
        arrival = db.get(PurchaseMovement, uuid.UUID(answer["arrivalId"]))
        assert arrival is not None and arrival.share_id is not None
        share = db.get(PurchaseShare, arrival.share_id)
        assert share is not None
        replayed = Arrived(
            arrival_id=arrival.id, share=purchase_reads.view(db, share), quantity_surplus=arrival.quantity_surplus
        )
        db.rollback()
        return replayed
    purpose = purchase_reads.purposes_by_reference(db, dealership_id, [purpose_reference]).get(purpose_reference)
    superseded = _superseded(purpose, sequence)
    if superseded is not None:
        db.rollback()
        return superseded
    line = _line_for_update(db, dealership_id, purchase_order_line_id)
    share = _share_of(db, line, purpose)
    assert purpose is not None
    article = db.get(Article, line.article_id)
    assert article is not None
    field_rules.check_quantity(quantity, takes_decimals=_takes_decimals(db, article), field="quantity")
    if unit_price is not None:
        field_rules.check_price(unit_price, field="unitPrice")
    unit_value = unit_price if unit_price is not None else line.unit_price

    open_for_share = share.quantity_ordered - share.quantity_arrived
    _to_shares, surplus_arrived = purchase_reads.arrived_on_line(db, line.id)
    open_beyond = line.quantity_ordered - purchase_reads.shares_ordered_on_line(db, line.id) - surplus_arrived
    to_share = min(quantity, open_for_share)
    surplus = quantity - to_share
    if surplus > open_beyond:
        # More than was ordered: «delivered too many» is AS2-08's (KAN-1008).
        raise _conflict(
            "parts_purchase_more_than_ordered",
            "More arrived than is still on its way for this line.",
            onTheWay=str(open_for_share + open_beyond),
            quantity=str(quantity),
        )

    actor_label = actor_name(db, dealership_id=dealership_id, user_id=actor_id)
    arrival = PurchaseMovement(
        tenant_id=dealership_id,
        purchase_order_line_id=line.id,
        share_id=share.id,
        kind=MovementKind.ARRIVED,
        quantity_to_share=to_share,
        quantity_surplus=surplus,
        unit_value=unit_value,
        sequence=sequence,
        actor_id=actor_id,
        actor_label=actor_label,
    )
    db.add(arrival)
    db.flush()
    share.quantity_arrived += to_share
    if unit_value is None:
        share.quantity_cost_unknown += to_share
    else:
        share.value_arrived += to_share * unit_value
    share.updated_by = actor_id
    share.version += 1
    if surplus:
        db.add(
            PartWithoutOrder(
                tenant_id=dealership_id,
                purchase_order_line_id=line.id,
                arrival_id=arrival.id,
                quantity=surplus,
                value=None if unit_value is None else surplus * unit_value,
                created_by=actor_id,
                updated_by=actor_id,
            )
        )
    purpose.last_sequence = sequence
    purpose.updated_by = actor_id
    db.flush()
    view = purchase_reads.view(db, share)
    order = db.get(PurchaseOrder, line.purchase_order_id)
    assert order is not None
    _publish_share(
        db,
        event_type=ARRIVED_EVENT,
        dealership_id=dealership_id,
        view=view,
        change={
            "arrivalId": str(arrival.id),
            "quantity": _qty(to_share),
            "quantitySurplus": _qty(surplus),
            "byUserId": _text(actor_id),
            "at": arrival.recorded_at.isoformat(),
        },
    )
    for portion, order_number, reference in (
        (to_share, purpose.order_number, purpose.reference),
        (surplus, None, None),
    ):
        if portion:
            _publish_goods(
                db,
                event_type=GOODS_RECEIVED_EVENT,
                movement=arrival,
                line=line,
                order=order,
                article=article,
                quantity=portion,
                order_number=order_number,
                purpose_reference=reference,
            )
    _remember(
        db,
        dealership_id=dealership_id,
        idempotency_key=idempotency_key,
        call="mark_arrived",
        body=body,
        answer={"arrivalId": str(arrival.id)},
    )
    db.commit()
    return Arrived(arrival_id=arrival.id, share=view, quantity_surplus=surplus)


# --- «not here after all» ---------------------------------------------------------------------


def take_back_arrival(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    purpose_reference: uuid.UUID,
    sequence: int,
    arrival_id: uuid.UUID,
    idempotency_key: str,
) -> ArrivalTakenBack | Superseded:
    """«Not here after all»: one arrival of this line's share, whole — the pieces it put on the
    order shelf and onto the list go back to «owed by the supplier». Also the compensating call
    when the order's own write after `mark_arrived` fails (ADR-047). Commits."""

    _check_sequence(sequence)
    body = {"purposeReference": str(purpose_reference), "sequence": sequence, "arrivalId": str(arrival_id)}
    lock_purposes(db, dealership_id, [purpose_reference])
    answer = _replayed(
        db, dealership_id=dealership_id, idempotency_key=idempotency_key, call="take_back_arrival", body=body
    )
    if answer is not None:
        replayed = db.get(PurchaseMovement, arrival_id)
        assert replayed is not None and replayed.share_id is not None
        share = db.get(PurchaseShare, replayed.share_id)
        assert share is not None
        taken_back = ArrivalTakenBack(arrival_id=arrival_id, share=purchase_reads.view(db, share))
        db.rollback()
        return taken_back
    purpose = purchase_reads.purposes_by_reference(db, dealership_id, [purpose_reference]).get(purpose_reference)
    superseded = _superseded(purpose, sequence)
    if superseded is not None:
        db.rollback()
        return superseded
    arrival = db.get(PurchaseMovement, arrival_id)
    if (
        purpose is None
        or arrival is None
        or arrival.tenant_id != dealership_id
        or arrival.kind is not MovementKind.ARRIVED
        or arrival.share_id is None
    ):
        raise _not_found("parts_purchase_arrival_not_found")
    line = _line_for_update(db, dealership_id, arrival.purchase_order_line_id)
    share = _share_of(db, line, purpose)
    if share.id != arrival.share_id:
        raise _not_found("parts_purchase_arrival_not_found")
    if db.scalar(select(PurchaseMovement.id).where(PurchaseMovement.reverses_id == arrival.id)) is not None:
        raise _conflict("parts_purchase_arrival_already_taken_back", "This arrival was already taken back.")
    surplus_row = db.scalar(select(PartWithoutOrder).where(PartWithoutOrder.arrival_id == arrival.id).with_for_update())
    if (arrival.quantity_surplus and (surplus_row is None or surplus_row.quantity < arrival.quantity_surplus)) or (
        share.quantity_arrived < arrival.quantity_to_share
    ):
        # Decision 191's partial take-back comes with the tickets that move pieces on.
        raise _conflict(
            "parts_purchase_arrival_moved_on", "Pieces of this arrival have moved on; it cannot be taken back whole."
        )

    actor_label = actor_name(db, dealership_id=dealership_id, user_id=actor_id)
    back = PurchaseMovement(
        tenant_id=dealership_id,
        purchase_order_line_id=line.id,
        share_id=share.id,
        kind=MovementKind.ARRIVAL_TAKEN_BACK,
        reverses_id=arrival.id,
        quantity_to_share=arrival.quantity_to_share,
        quantity_surplus=arrival.quantity_surplus,
        unit_value=arrival.unit_value,
        sequence=sequence,
        actor_id=actor_id,
        actor_label=actor_label,
    )
    db.add(back)
    db.flush()
    share.quantity_arrived -= arrival.quantity_to_share
    if arrival.unit_value is None:
        share.quantity_cost_unknown -= arrival.quantity_to_share
    else:
        share.value_arrived -= arrival.quantity_to_share * arrival.unit_value
    share.updated_by = actor_id
    share.version += 1
    if surplus_row is not None and arrival.quantity_surplus:
        surplus_row.quantity -= arrival.quantity_surplus
        if surplus_row.value is not None and arrival.unit_value is not None:
            surplus_row.value -= arrival.quantity_surplus * arrival.unit_value
        surplus_row.updated_by = actor_id
    purpose.last_sequence = sequence
    purpose.updated_by = actor_id
    db.flush()
    view = purchase_reads.view(db, share)
    order = db.get(PurchaseOrder, line.purchase_order_id)
    article = db.get(Article, line.article_id)
    assert order is not None and article is not None
    _publish_share(
        db,
        event_type=ARRIVAL_TAKEN_BACK_EVENT,
        dealership_id=dealership_id,
        view=view,
        change={
            "arrivalId": str(arrival.id),
            "quantity": _qty(arrival.quantity_to_share),
            "quantitySurplus": _qty(arrival.quantity_surplus),
            "byUserId": _text(actor_id),
            "at": back.recorded_at.isoformat(),
        },
    )
    for portion, order_number, reference in (
        (arrival.quantity_to_share, purpose.order_number, purpose.reference),
        (arrival.quantity_surplus, None, None),
    ):
        if portion:
            _publish_goods(
                db,
                event_type=GOODS_RECEIPT_TAKEN_BACK_EVENT,
                movement=back,
                line=line,
                order=order,
                article=article,
                quantity=portion,
                order_number=order_number,
                purpose_reference=reference,
            )
    _remember(
        db,
        dealership_id=dealership_id,
        idempotency_key=idempotency_key,
        call="take_back_arrival",
        body=body,
        answer={"takenBackId": str(back.id)},
    )
    db.commit()
    return ArrivalTakenBack(arrival_id=arrival.id, share=view)


# --- a new expected date ----------------------------------------------------------------------


def change_expected_date(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    purpose_reference: uuid.UUID,
    sequence: int,
    purchase_order_line_id: uuid.UUID,
    expected_date: dt.date,
    idempotency_key: str,
) -> Share | Superseded:
    """A new expected date for the purchase line this line's share lies on, with name and time
    (section 3.5). Every order the purchase line is bought for is told. Commits."""

    _check_sequence(sequence)
    body = {
        "purposeReference": str(purpose_reference),
        "sequence": sequence,
        "purchaseOrderLineId": str(purchase_order_line_id),
        "expectedDate": expected_date.isoformat(),
    }
    lock_purposes(db, dealership_id, [purpose_reference])
    answer = _replayed(
        db, dealership_id=dealership_id, idempotency_key=idempotency_key, call="change_expected_date", body=body
    )
    if answer is not None:
        share = db.get(PurchaseShare, uuid.UUID(answer["shareId"]))
        assert share is not None
        found_share = purchase_reads.view(db, share)
        db.rollback()
        return found_share
    purpose = purchase_reads.purposes_by_reference(db, dealership_id, [purpose_reference]).get(purpose_reference)
    superseded = _superseded(purpose, sequence)
    if superseded is not None:
        db.rollback()
        return superseded
    line = _line_for_update(db, dealership_id, purchase_order_line_id)
    share = _share_of(db, line, purpose, lock=False)
    assert purpose is not None
    order = db.get(PurchaseOrder, line.purchase_order_id)
    assert order is not None
    location = db.get(PartsLocation, order.parts_location_id)
    assert location is not None
    today, _zone = today_in_session_zone()
    field_rules.check_coming_date(
        expected_date,
        today=today,
        days_ahead=parts_settings.date_ahead_days(db, dealership_id=dealership_id, location_id=location.location_id),
        field="expectedDate",
    )
    to_shares, surplus = purchase_reads.arrived_on_line(db, line.id)
    if to_shares + surplus >= line.quantity_ordered:
        raise _conflict("parts_purchase_nothing_on_the_way", "Everything of this line has arrived.")

    if expected_date != line.expected_date:
        actor_label = actor_name(db, dealership_id=dealership_id, user_id=actor_id)
        movement = PurchaseMovement(
            tenant_id=dealership_id,
            purchase_order_line_id=line.id,
            share_id=share.id,
            kind=MovementKind.EXPECTED_DATE_CHANGED,
            expected_date=expected_date,
            sequence=sequence,
            actor_id=actor_id,
            actor_label=actor_label,
        )
        db.add(movement)
        previous = line.expected_date
        line.expected_date = expected_date
        line.version += 1
        line.updated_by = actor_id
        # Every share of the line changed its date: each one's version rises, so its fact is
        # newer than the one before (ADR-356 (4a)). The line's lock, held, guards them all.
        every_share = db.scalars(
            select(PurchaseShare)
            .where(PurchaseShare.purchase_order_line_id == line.id)
            .order_by(PurchaseShare.id)
            .with_for_update()
        ).all()
        for one in every_share:
            one.version += 1
            one.updated_by = actor_id
        db.flush()
        for view in purchase_reads.views(db, every_share):
            _publish_share(
                db,
                event_type=EXPECTED_DATE_CHANGED_EVENT,
                dealership_id=dealership_id,
                view=view,
                change={
                    "previousExpectedDate": previous.isoformat(),
                    "byUserId": _text(actor_id),
                    "at": movement.recorded_at.isoformat(),
                },
            )
    purpose.last_sequence = sequence
    purpose.updated_by = actor_id
    db.flush()
    _remember(
        db,
        dealership_id=dealership_id,
        idempotency_key=idempotency_key,
        call="change_expected_date",
        body=body,
        answer={"shareId": str(share.id)},
    )
    answer_share = purchase_reads.view(db, share)
    db.commit()
    return answer_share
