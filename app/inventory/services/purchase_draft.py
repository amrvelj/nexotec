"""The purchase draft (KAN-1265 PR 13a; Anto, 26.12.2026, rulings oo, pp, qq, rr): the purchase a dealer
began on a car not yet bought and left with «Später weitermachen» (`stock_item_purchase_draft`).

Rules held here:
- **It belongs to the car** (oo): any user of the Betrieb allowed to book (`stock_acquisition`) saves,
  continues or discards it. The first save records who began it and when, the name as it stood
  (rr; ADR-386's pattern); later saves change only the fields and `updated_by`.
- **A whole-state save** (`PUT`): the body is the form as it stands, a field left out empty. `If-Match` is
  the draft's own version, 0 while there is none (the handover's precedent, KAN-1375); the car's version
  never moves, so a draft save never makes a price or field edit stale. A save that changes nothing
  steps no version.
- **Only a car not yet bought** takes one: 409 `purchase_draft_purchase_booked` once the purchase is
  booked, `purchase_draft_left_stock` once the car left stock. The supplier, when one is picked, must
  be a contact of the group (422 `supplier_contact_unknown`, `supplier_contact_merged`, the booking's
  refusals; no supplier role is needed until the booking): the draft never names, nor reads back the
  name of, a contact outside the group. Everything else is kept as typed — the booking judges it.
- **It lives until booked or discarded** (pp): the booking removes it in its own transaction
  (`drop`, from `services/purchase.py::record_purchase`; leaving stock too, from
  `services/invoicing_gate.py`); a refused booking keeps it. «Entwurf verwerfen» (`DELETE`) removes
  it and is audited `purchase_draft_discarded` — the one trace in the «Verlauf» (qq). A save is not
  audited: the row says who began it and who saved last.
- **Removed means emptied, never deleted** (ADR-456): the row keeps the car's draft counter — the
  form's fields cleared (`started_*` stay until the next draft takes the row), `removed_at` set, the version stepped on — and the next draft takes it, counting on.
  So an `If-Match` a colleague still holds from a removed draft never matches a new one.
- No outbox event: no other context reads it.

Locks: every caller holds the car's row lock first (`get_stock_item_for_update_or_404`), so a save, a
discard and the booking run one after the other on the car; then the draft row.
"""

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.contact.public import resolve_live_contact_id, supplier_contact
from app.core.base import utcnow
from app.core.concurrency import check_version
from app.core.errors import ConflictError, NotFoundError
from app.inventory.models.stock_item import StockItem
from app.inventory.models.stock_item_purchase_draft import StockItemPurchaseDraft
from app.inventory.schemas.purchase import PurchaseDraftRead, PurchaseDraftWrite
from app.inventory.services.stock_item_audit import StockItemAuditAction, record_stock_item_audit
from app.inventory.services.supplier_contact import supplier_contact_or_422
from app.platform.public import get_dealership_or_404, get_user_display_labels

# The draft's fields, as the write schema and the row name them.
_FIELDS: tuple[str, ...] = tuple(PurchaseDraftWrite.model_fields)


def _row_of(db: Session, item: StockItem, *, for_update: bool = False) -> StockItemPurchaseDraft | None:
    """The car's draft row, held or removed."""

    stmt = select(StockItemPurchaseDraft).where(
        StockItemPurchaseDraft.tenant_id == item.tenant_id, StockItemPurchaseDraft.stock_item_id == item.id
    )
    if for_update:
        stmt = stmt.with_for_update()
    return db.scalar(stmt)


def draft_of(db: Session, item: StockItem, *, for_update: bool = False) -> StockItemPurchaseDraft | None:
    """The draft the car holds, none once removed."""

    row = _row_of(db, item, for_update=for_update)
    return row if row is not None and row.removed_at is None else None


def drafts_for_items(db: Session, items: list[StockItem]) -> dict[uuid.UUID, StockItemPurchaseDraft]:
    """The drafts of a page's cars, one query (the stock read's summary)."""

    if not items:
        return {}
    rows = db.scalars(
        select(StockItemPurchaseDraft).where(
            StockItemPurchaseDraft.tenant_id == items[0].tenant_id,
            StockItemPurchaseDraft.stock_item_id.in_([item.id for item in items]),
            StockItemPurchaseDraft.removed_at.is_(None),
        )
    )
    return {row.stock_item_id: row for row in rows}


def _refuse_bought(item: StockItem) -> None:
    if item.left_stock_at is not None:
        raise ConflictError(
            "The car has left stock; it takes no purchase draft.",
            details={"reason": "purchase_draft_left_stock"},
        )
    if item.purchase_price is not None:
        raise ConflictError(
            "The purchase is booked; it takes no draft.",
            details={"reason": "purchase_draft_purchase_booked"},
        )


def _refuse_supplier(db: Session, *, item: StockItem, contact_id: uuid.UUID) -> None:
    """The booking's refusals of a contact, without the role: another group's contact is one that does not
    exist (rule 7)."""

    supplier_contact_or_422(
        db,
        dealership=get_dealership_or_404(db, item.tenant_id),
        contact_id=contact_id,
        role_required=False,
        field="supplierContactId",
    )


def _actor_label(db: Session, actor_id: uuid.UUID | None) -> str | None:
    if actor_id is None:
        return None
    found = get_user_display_labels(db, [actor_id]).get(actor_id)
    return found.label if found is not None else None


def save_draft(
    db: Session, *, item: StockItem, if_match: int, data: PurchaseDraftWrite, actor_id: uuid.UUID | None
) -> StockItemPurchaseDraft:
    """`item` is locked by the caller. `if_match` is the draft's version, 0 while the car has none."""

    _refuse_bought(item)
    draft = _row_of(db, item, for_update=True)
    held = draft is not None and draft.removed_at is None
    check_version(draft.version if draft is not None and held else 0, if_match, entity_name="StockItemPurchaseDraft")
    if data.supplier_contact_id is not None:
        _refuse_supplier(db, item=item, contact_id=data.supplier_contact_id)
    values: dict[str, Any] = {name: getattr(data, name) for name in _FIELDS}
    if draft is None:
        draft = StockItemPurchaseDraft(tenant_id=item.tenant_id, stock_item_id=item.id, created_by=actor_id, version=0)
        db.add(draft)
    elif held and all(getattr(draft, name) == value for name, value in values.items()):
        db.commit()
        return draft
    if not held:
        # A new draft: on a new row, or on a removed draft's, its version counting on (ADR-456).
        draft.removed_at = None
        draft.started_at = utcnow()
        draft.started_by = actor_id
        draft.started_by_label = _actor_label(db, actor_id)
    for name, value in values.items():
        setattr(draft, name, value)
    draft.updated_by = actor_id
    draft.version += 1
    db.commit()
    db.refresh(draft)
    return draft


def discard_draft(db: Session, *, item: StockItem, if_match: int, actor_id: uuid.UUID | None) -> None:
    """«Entwurf verwerfen». `item` is locked by the caller. 404 when the car
    holds none (discarded already, or the booking took it)."""

    draft = draft_of(db, item, for_update=True)
    if draft is None:
        raise NotFoundError(f"Stock item {item.id} holds no purchase draft.")
    check_version(draft.version, if_match, entity_name="StockItemPurchaseDraft")
    before = {
        "startedAt": draft.started_at.isoformat(),
        "startedBy": str(draft.started_by) if draft.started_by is not None else None,
    }
    _empty(draft)
    draft.updated_by = actor_id
    record_stock_item_audit(
        db,
        item_id=item.id,
        tenant_id=item.tenant_id,
        action=StockItemAuditAction.PURCHASE_DRAFT_DISCARDED,
        actor_id=actor_id,
        before=before,
    )
    db.commit()


def _empty(draft: StockItemPurchaseDraft) -> None:
    """Removes the draft, keeping its row and counter (ADR-456)."""

    for name in _FIELDS:
        setattr(draft, name, None)
    draft.removed_at = utcnow()
    draft.version += 1


def drop(db: Session, item: StockItem) -> None:
    """The booking (or leaving stock) took the draft's place (pp): removed in the caller's transaction,
    never committed here, not audited (`purchase_booked` is the record)."""

    db.execute(
        update(StockItemPurchaseDraft)
        .where(
            StockItemPurchaseDraft.tenant_id == item.tenant_id,
            StockItemPurchaseDraft.stock_item_id == item.id,
            StockItemPurchaseDraft.removed_at.is_(None),
        )
        .values(
            {**dict.fromkeys(_FIELDS), "removed_at": utcnow(), "version": StockItemPurchaseDraft.version + 1},
        )
        .execution_options(synchronize_session="fetch")
    )


@dataclass(frozen=True)
class _Supplier:
    contact_id: uuid.UUID | None
    label: str | None


def _supplier_now(db: Session, *, group_id: uuid.UUID, contact_id: uuid.UUID | None) -> _Supplier:
    """The draft's supplier as Contact names it now, in the group: a merged one as the contact its merge
    chain ends at; one no longer found (or outside the group) as none."""

    if contact_id is None:
        return _Supplier(None, None)
    contact = supplier_contact(db, group_id=group_id, contact_id=contact_id)
    if contact is not None and contact.merged:
        end = resolve_live_contact_id(db, group_id=group_id, contact_id=contact_id)
        contact = supplier_contact(db, group_id=group_id, contact_id=end) if end is not None else None
    if contact is None:
        return _Supplier(None, None)
    return _Supplier(contact.id, contact.label)


def draft_read(db: Session, *, item: StockItem, group_id: uuid.UUID) -> PurchaseDraftRead:
    """`GET …/purchase-draft`. 404 when the car holds none."""

    draft = draft_of(db, item)
    if draft is None:
        raise NotFoundError(f"Stock item {item.id} holds no purchase draft.")
    supplier = _supplier_now(db, group_id=group_id, contact_id=draft.supplier_contact_id)
    return PurchaseDraftRead(
        version=draft.version,
        started_at=draft.started_at,
        started_by=draft.started_by,
        started_by_label=draft.started_by_label,
        updated_at=draft.updated_at,
        updated_by=draft.updated_by,
        **{name: getattr(draft, name) for name in _FIELDS},
        supplier_label=supplier.label,
    ).model_copy(update={"supplier_contact_id": supplier.contact_id})
