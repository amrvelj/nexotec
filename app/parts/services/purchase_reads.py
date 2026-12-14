"""Reading a part bought for an order back (KAN-1006 PR-1; Aftersales build slice 2, sections
3.5 and 3.11; ADR-275 (2), ADR-274 (6)).

- **`shares_of`**: the shares of the order's lines as the order draws them, with their arrivals.
- **`purchase_places`**: where every bought piece lies, with its value — owed by the supplier (by
  its purchase order), on the order shelf (by the order's line), on the list «Teile ohne Auftrag»
  (by its purchase order). For the tallies (ADR-260, ADR-274 (6)): it reads the whole Betrieb in
  a few queries and no page (written off: the write-off movements, KAN-1006 PR-2).
  A stock list that comes takes its own read, bounded and paged.

A line's arrived figures are read from its journal (`arrived_on_line`), the share's from its row;
the nightly reconciliation of AS2-03's bridge compares the two sides.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Iterable, Sequence
from decimal import Decimal

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.parts.models.article_location import PartsLocation
from app.parts.models.purchase import (
    MovementKind,
    PartsPurpose,
    PartWithoutOrder,
    PurchaseMovement,
    PurchaseOrder,
    PurchaseOrderLine,
    PurchaseShare,
)
from app.parts.models.supplier import Supplier
from app.parts.services.purchase_values import (
    ORDER_SHELF,
    OWED_BY_SUPPLIER,
    WITHOUT_ORDER,
    WRITTEN_OFF,
    Arrival,
    PlacedPieces,
    Share,
)

_ZERO = Decimal(0)


def purposes_by_reference(
    db: Session, dealership_id: uuid.UUID, references: Iterable[uuid.UUID]
) -> dict[uuid.UUID, PartsPurpose]:
    wanted = set(references)
    if not wanted:
        return {}
    rows = db.scalars(
        select(PartsPurpose).where(PartsPurpose.tenant_id == dealership_id, PartsPurpose.reference.in_(wanted))
    ).all()
    return {row.reference: row for row in rows}


def arrived_on_lines(db: Session, line_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, tuple[Decimal, Decimal]]:
    """Per line, (to shares, surplus) that arrived and were not taken back, from the journal —
    one grouped query for every line named; a line nothing arrived on is absent."""

    wanted = set(line_ids)
    if not wanted:
        return {}
    sign = case((PurchaseMovement.kind == MovementKind.ARRIVED, 1), else_=-1)
    rows = db.execute(
        select(
            PurchaseMovement.purchase_order_line_id,
            func.sum(sign * PurchaseMovement.quantity_to_share),
            func.sum(sign * PurchaseMovement.quantity_surplus),
        )
        .where(
            PurchaseMovement.purchase_order_line_id.in_(wanted),
            PurchaseMovement.kind.in_((MovementKind.ARRIVED, MovementKind.ARRIVAL_TAKEN_BACK)),
        )
        .group_by(PurchaseMovement.purchase_order_line_id)
    ).all()
    return {line_id: (Decimal(to_share or 0), Decimal(surplus or 0)) for line_id, to_share, surplus in rows}


def arrived_on_line(db: Session, line_id: uuid.UUID) -> tuple[Decimal, Decimal]:
    """(to shares, surplus) that arrived on one line and were not taken back, from its journal."""

    return arrived_on_lines(db, [line_id]).get(line_id, (_ZERO, _ZERO))


def owed_on_line(db: Session, line_id: uuid.UUID) -> Decimal:
    """What the supplier still owes on one line: ordered minus what arrived and was not taken back."""

    line = db.get(PurchaseOrderLine, line_id)
    assert line is not None
    to_shares, surplus = arrived_on_line(db, line_id)
    return line.quantity_ordered - to_shares - surplus


def open_for_shares_on_line(db: Session, line_id: uuid.UUID) -> Decimal:
    """What the line's shares still wait for, together."""

    return sum(
        db.scalars(
            select(PurchaseShare.quantity_ordered - PurchaseShare.quantity_arrived).where(
                PurchaseShare.purchase_order_line_id == line_id
            )
        ),
        _ZERO,
    )


# --- reading shares back ----------------------------------------------------------------------


def arrivals_of(db: Session, share_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, list[Arrival]]:
    if not share_ids:
        return {}
    movements = db.scalars(
        select(PurchaseMovement)
        .where(
            PurchaseMovement.share_id.in_(share_ids),
            PurchaseMovement.kind.in_((MovementKind.ARRIVED, MovementKind.ARRIVAL_TAKEN_BACK)),
        )
        .order_by(PurchaseMovement.recorded_at, PurchaseMovement.id)
    ).all()
    reversed_ids = {m.reverses_id for m in movements if m.kind is MovementKind.ARRIVAL_TAKEN_BACK}
    found: dict[uuid.UUID, list[Arrival]] = defaultdict(list)
    for movement in movements:
        if movement.kind is not MovementKind.ARRIVED or movement.share_id is None:
            continue
        found[movement.share_id].append(
            Arrival(
                arrival_id=movement.id,
                quantity_to_share=movement.quantity_to_share,
                quantity_surplus=movement.quantity_surplus,
                unit_value=movement.unit_value,
                by_id=movement.actor_id,
                by_label=movement.actor_label,
                at=movement.recorded_at,
                taken_back=movement.id in reversed_ids,
            )
        )
    return found


def views(db: Session, shares: Sequence[PurchaseShare]) -> list[Share]:
    if not shares:
        return []
    lines = {
        row.id: row
        for row in db.scalars(
            select(PurchaseOrderLine).where(PurchaseOrderLine.id.in_({s.purchase_order_line_id for s in shares}))
        )
    }
    orders = {
        row.id: row
        for row in db.scalars(
            select(PurchaseOrder).where(PurchaseOrder.id.in_({line.purchase_order_id for line in lines.values()}))
        )
    }
    suppliers = {
        row.id: row
        for row in db.scalars(select(Supplier).where(Supplier.id.in_({o.supplier_id for o in orders.values()})))
    }
    purposes = {
        row.id: row
        for row in db.scalars(select(PartsPurpose).where(PartsPurpose.id.in_({s.purpose_id for s in shares})))
    }
    arrivals = arrivals_of(db, [s.id for s in shares])
    views = []
    for share in shares:
        line = lines[share.purchase_order_line_id]
        order = orders[line.purchase_order_id]
        supplier = suppliers[order.supplier_id]
        purpose = purposes[share.purpose_id]
        views.append(
            Share(
                share_id=share.id,
                purpose_reference=purpose.reference,
                order_number=purpose.order_number,
                purchase_order_id=order.id,
                purchase_order_number=order.number,
                purchase_order_line_id=line.id,
                article_id=line.article_id,
                supplier_contact_id=supplier.contact_id,
                supplier_label=supplier.contact_label,
                quantity_ordered=share.quantity_ordered,
                quantity_arrived=share.quantity_arrived,
                value_arrived=share.value_arrived,
                quantity_cost_unknown=share.quantity_cost_unknown,
                expected_date=line.expected_date,
                version=share.version,
                arrivals=tuple(arrivals.get(share.id, ())),
            )
        )
    return views


def view(db: Session, share: PurchaseShare) -> Share:
    db.flush()
    return views(db, [share])[0]


def shares_of(
    db: Session, *, dealership_id: uuid.UUID, references: Iterable[uuid.UUID]
) -> dict[uuid.UUID, tuple[Share, ...]]:
    """The shares bought for each of the order's lines named, oldest first; a line with none is
    absent. Another Betrieb's reference finds nothing (rule 7)."""

    purposes = purposes_by_reference(db, dealership_id, references)
    if not purposes:
        return {}
    shares = db.scalars(
        select(PurchaseShare)
        .where(
            PurchaseShare.tenant_id == dealership_id, PurchaseShare.purpose_id.in_({p.id for p in purposes.values()})
        )
        .order_by(PurchaseShare.created_at, PurchaseShare.id)
    ).all()
    found: dict[uuid.UUID, list[Share]] = defaultdict(list)
    for view in views(db, shares):
        found[view.purpose_reference].append(view)
    return {reference: tuple(views) for reference, views in found.items()}


# --- where every bought piece lies (section 3.11) ---------------------------------------------


def purchase_places(db: Session, *, dealership_id: uuid.UUID) -> tuple[PlacedPieces, ...]:
    """Every piece bought for an order and not gone, by article, location, place and reference,
    from the rows that hold them — owed by the supplier, on the order shelf, on the list. A read
    for the tallies (ADR-260, ADR-274 (6)) and for the stock lists that come; of the journal it
    reads what a line has arrived and the write-offs (KAN-1006 PR-2)."""

    orders = {row.id: row for row in db.scalars(select(PurchaseOrder).where(PurchaseOrder.tenant_id == dealership_id))}
    if not orders:
        return ()
    locations = {
        row.id: row.location_id
        for row in db.scalars(select(PartsLocation).where(PartsLocation.tenant_id == dealership_id))
    }
    lines = db.scalars(select(PurchaseOrderLine).where(PurchaseOrderLine.tenant_id == dealership_id)).all()
    totals: dict[tuple[uuid.UUID, uuid.UUID, str, uuid.UUID], list[Decimal]] = defaultdict(
        lambda: [_ZERO, _ZERO, _ZERO]
    )

    def add(
        key: tuple[uuid.UUID, uuid.UUID, str, uuid.UUID], quantity: Decimal, value: Decimal, unknown: Decimal
    ) -> None:
        held = totals[key]
        held[0] += quantity
        held[1] += value
        held[2] += unknown

    line_by_id = {line.id: line for line in lines}
    arrived = arrived_on_lines(db, (line.id for line in lines))
    for line in lines:
        order = orders[line.purchase_order_id]
        to_shares, surplus = arrived.get(line.id, (_ZERO, _ZERO))
        owed = line.quantity_ordered - to_shares - surplus
        if owed:
            add((line.article_id, locations[order.parts_location_id], OWED_BY_SUPPLIER, order.id), owed, _ZERO, _ZERO)
    purposes = {
        row.id: row.reference for row in db.scalars(select(PartsPurpose).where(PartsPurpose.tenant_id == dealership_id))
    }
    for share in db.scalars(select(PurchaseShare).where(PurchaseShare.tenant_id == dealership_id)):
        if share.quantity_arrived:
            line = line_by_id[share.purchase_order_line_id]
            order = orders[line.purchase_order_id]
            add(
                (line.article_id, locations[order.parts_location_id], ORDER_SHELF, purposes[share.purpose_id]),
                share.quantity_arrived,
                share.value_arrived,
                share.quantity_cost_unknown,
            )
    for row in db.scalars(select(PartWithoutOrder).where(PartWithoutOrder.tenant_id == dealership_id)):
        if row.quantity:
            line = line_by_id[row.purchase_order_line_id]
            order = orders[line.purchase_order_id]
            add(
                (line.article_id, locations[order.parts_location_id], WITHOUT_ORDER, order.id),
                row.quantity,
                row.value if row.value is not None else _ZERO,
                row.quantity if row.value is None else _ZERO,
            )
    # Written off (KAN-1006 PR-2): gone from the house's use, kept as a place with its value
    # (section 3.11) — by the write-off, read from the journal's write-off movements.
    for movement in db.scalars(
        select(PurchaseMovement).where(
            PurchaseMovement.tenant_id == dealership_id, PurchaseMovement.kind == MovementKind.WRITTEN_OFF
        )
    ):
        line = line_by_id[movement.purchase_order_line_id]
        order = orders[line.purchase_order_id]
        quantity = movement.quantity_surplus
        add(
            (line.article_id, locations[order.parts_location_id], WRITTEN_OFF, movement.id),
            quantity,
            _ZERO if movement.unit_value is None else quantity * movement.unit_value,
            quantity if movement.unit_value is None else _ZERO,
        )
    return tuple(
        PlacedPieces(
            article_id=article_id,
            location_id=location_id,
            place=place,
            reference=reference,
            quantity=quantity,
            value=value,
            quantity_cost_unknown=unknown,
        )
        for (article_id, location_id, place, reference), (quantity, value, unknown) in totals.items()
        if quantity
    )
