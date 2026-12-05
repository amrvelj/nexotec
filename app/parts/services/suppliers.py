"""What Parts keeps about a supplier (KAN-963; slice 2, section 3.2; ADR-262 (2), ADR-267).

For Parts a supplier is a **business contact holding the role «supplier»** in the Betrieb's
group (decision 113; ruling 199). Contact answers who that is (`contact.public`, plain
values); Parts keeps its own seven fields in `parts_supplier`, one row per Betrieb and
contact, from the first time something is saved.

- **Read** (`get_supplier`, `list_suppliers`): the suppliers list is Contact's list of
  business contacts holding the role, a page at a time, with Parts' rows laid beside each
  page in memory — no join (ADR-267 (3)); the cursor is Contact's and is handed through. A
  supplier nothing was saved about reads as empty, version 0. A contact that lost the role
  keeps its row: it is still read by its id (`is_supplier` false), it is no longer listed,
  and nothing is saved until it holds the role again.
- **Save** (`save_supplier`): the fields named, nothing else; If-Match on the row's version,
  0 while there is none — two people filling in the same new supplier cannot both win. A
  save that changes nothing writes nothing. Refused for a contact that does not hold the
  role (409 `parts_supplier_role_required`) and for a private person holding it (409
  `parts_supplier_business_required`, ruling 199).
- **The label** (`refresh_supplier_labels`, the daily job `parts.supplier_labels`): a contact
  renamed in Kontakte reaches Parts within a day. The shared rules of the label refreshes
  (`.claude/rules/events-worker.md`): no version bump, a current label only restamped, an id
  naming nothing or a merged contact left alone, batches `FOR NO KEY UPDATE SKIP LOCKED`.
- **A contact merge** (`repoint_merged_supplier`, the consumer `parts.contact_merged`): the
  row of every Betrieb that names the duplicate moves to the survivor. Where the Betrieb has
  no row for the survivor the row is re-pointed; where it has one, the survivor's values
  stay, its blanks are filled from the duplicate's row, and the duplicate's row is deleted
  (its last audit row says into which row and contact it went).
  What points at the duplicate's row (an article's supplier number) moves with it
  (`supplier_references.move_to_survivor`).
- **A row for a supplier an article names** (`ensure_supplier_row`): the row comes into being
  the first time Parts stores anything about the contact (ADR-267 (1)) — also when an
  article gets his number before anybody saved his data. Same lock, same two refusals.

The caller checks the role and the Betrieb (the API: matrix row `parts_articles`, ruling
204; tenant match; the `aftersales` module) and commits. Every write is audited.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.contact.public import (
    contact_display_name,
    get_contact_or_404,
    get_contact_sales_labels,
    list_supplier_businesses,
    supplier_contact,
)
from app.core.audit import record_audit_event
from app.core.base import utcnow
from app.core.concurrency import check_version
from app.core.errors import ConflictError, NotFoundError
from app.parts.models.supplier import LABEL_LENGTH, Supplier
from app.parts.services.locks import lock_supplier_contact
from app.parts.services.supplier_references import lock_what_points_at, move_to_survivor

ENTITY_TYPE = "parts_supplier"
# Parts' own fields, in the order T15 shows them.
FIELDS = (
    "account_number",
    "shop_url",
    "order_email",
    "delivery_times",
    "order_cutoff",
    "return_days",
    "old_parts_return_days",
)
_BATCH = 500


@dataclass(frozen=True)
class SupplierView:
    """A supplier as Parts reads it: who Contact says it is, and Parts' row if there is one."""

    contact_id: uuid.UUID
    label: str
    # A business contact holding the role today (ruling 199). False: kept, read-only.
    is_supplier: bool
    row: Supplier | None

    @property
    def version(self) -> int:
        return self.row.version if self.row is not None else 0


def _not_found() -> NotFoundError:
    return NotFoundError("The supplier was not found.")


def _row(db: Session, dealership_id: uuid.UUID, contact_id: uuid.UUID, *, lock: bool = False) -> Supplier | None:
    stmt = select(Supplier).where(Supplier.tenant_id == dealership_id, Supplier.contact_id == contact_id)
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    return db.scalar(stmt)


def _audit(row: Supplier) -> dict[str, Any]:
    snapshot: dict[str, Any] = {"contactId": str(row.contact_id)}
    for name in FIELDS:
        head, *rest = name.split("_")
        snapshot[head + "".join(part.title() for part in rest)] = getattr(row, name)
    return snapshot


def _clean(value: Any) -> Any:
    """A text as it is kept: trimmed, and nothing rather than blank."""

    if isinstance(value, str):
        return value.strip() or None
    return value


def _refuse_unless_supplier(contact: Any) -> None:
    if not contact.holds_supplier_role:
        raise ConflictError(
            "Parts keeps data only about a contact that holds the supplier role.",
            details={"reason": "parts_supplier_role_required"},
        )
    if not contact.is_business:
        # Ruling 199: a private person who sold the garage a car is no parts supplier.
        raise ConflictError(
            "Parts keeps data only about a business contact.",
            details={"reason": "parts_supplier_business_required"},
        )


def ensure_supplier_row(
    db: Session, *, dealership_id: uuid.UUID, group_id: uuid.UUID, contact_id: uuid.UUID, actor_id: uuid.UUID | None
) -> Supplier:
    """The Betrieb's row for the supplier `contact_id`, made now if Parts has none — for a
    table that is about to point at it. Takes the contact's lock first, like every write here.
    404 for a contact the group does not have or a merged one; the two 409s of a save for a
    contact that is no business holding the role today — the caller asks only for a supplier
    it names anew."""

    lock_supplier_contact(db, contact_id)
    contact = supplier_contact(db, group_id=group_id, contact_id=contact_id)
    if contact is None or contact.merged:
        raise _not_found()
    # Also where a row exists: a contact that lost the role keeps what names it, and nothing
    # new can name it until it holds the role again (ADR-267 (1)).
    _refuse_unless_supplier(contact)
    row = _row(db, dealership_id, contact_id, lock=True)
    if row is not None:
        return row
    row = Supplier(
        tenant_id=dealership_id,
        contact_id=contact_id,
        contact_label=contact.label[:LABEL_LENGTH],
        contact_label_refreshed_at=utcnow(),
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(row)
    db.flush()
    record_audit_event(
        db,
        entity_type=ENTITY_TYPE,
        entity_id=row.id,
        tenant_id=dealership_id,
        action="create",
        actor_id=actor_id,
        after=_audit(row),
    )
    return row


def get_supplier(db: Session, *, dealership_id: uuid.UUID, group_id: uuid.UUID, contact_id: uuid.UUID) -> SupplierView:
    """The supplier `contact_id` names, or 404: a contact the group does not have, a merged
    one, or one that is no supplier and has no row here."""

    contact = supplier_contact(db, group_id=group_id, contact_id=contact_id)
    if contact is None or contact.merged:
        raise _not_found()
    row = _row(db, dealership_id, contact_id)
    is_supplier = contact.holds_supplier_role and contact.is_business
    if row is None and not is_supplier:
        raise _not_found()
    return SupplierView(contact_id=contact.id, label=contact.label, is_supplier=is_supplier, row=row)


@dataclass(frozen=True)
class SupplierPage:
    items: list[SupplierView]
    next_cursor: str | None
    total: int
    total_is_estimate: bool


def list_suppliers(
    db: Session, *, dealership_id: uuid.UUID, group_id: uuid.UUID, limit: int, cursor: str | None
) -> SupplierPage:
    """A page of the group's business contacts holding the role, by name, each with the
    Betrieb's row. Contact pages and counts (`cursor` is its own, 400 when unreadable);
    Parts reads its rows for the contacts of that one page."""

    page = list_supplier_businesses(db, group_id=group_id, limit=limit, cursor=cursor)
    rows: dict[uuid.UUID, Supplier] = {}
    if page.items:
        rows = {
            row.contact_id: row
            for row in db.scalars(
                select(Supplier).where(
                    Supplier.tenant_id == dealership_id,
                    Supplier.contact_id.in_([business.id for business in page.items]),
                )
            )
        }
    return SupplierPage(
        items=[
            SupplierView(contact_id=business.id, label=business.label, is_supplier=True, row=rows.get(business.id))
            for business in page.items
        ],
        next_cursor=page.next_cursor,
        total=page.total,
        total_is_estimate=page.total_is_estimate,
    )


def save_supplier(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    group_id: uuid.UUID,
    contact_id: uuid.UUID,
    expected_version: int,
    actor_id: uuid.UUID | None,
    changes: dict[str, Any],
) -> SupplierView:
    """Applies the fields in `changes` (the PATCH's fields set); the row is created by the
    first save that keeps something."""

    unknown = set(changes) - set(FIELDS)
    if unknown:
        raise TypeError(f"{ENTITY_TYPE} has no {sorted(unknown)}")
    # Before anything is read: a contact merge in flight commits first or waits (locks.py).
    lock_supplier_contact(db, contact_id)
    contact = supplier_contact(db, group_id=group_id, contact_id=contact_id)
    if contact is None or contact.merged:
        raise _not_found()
    row = _row(db, dealership_id, contact_id, lock=True)
    _refuse_unless_supplier(contact)
    check_version(row.version if row is not None else 0, expected_version, entity_name="Supplier")
    cleaned = {name: _clean(value) for name, value in changes.items()}

    if row is None:
        if all(value is None for value in cleaned.values()):
            return SupplierView(contact_id=contact.id, label=contact.label, is_supplier=True, row=None)
        row = Supplier(
            tenant_id=dealership_id,
            contact_id=contact_id,
            contact_label=contact.label[:LABEL_LENGTH],
            contact_label_refreshed_at=utcnow(),
            created_by=actor_id,
            updated_by=actor_id,
            **cleaned,
        )
        try:
            # Added inside the savepoint: `begin_nested` flushes what is pending before it opens.
            with db.begin_nested():
                db.add(row)
                db.flush()
        except IntegrityError:
            # The unique constraint, for a writer that bypassed the lock: somebody else's row is
            # there now, so this save's «no row yet» is stale — said as every stale save is
            # (`currentVersion`, what the SPA reads), never as an error of its own.
            theirs = _row(db, dealership_id=dealership_id, contact_id=contact_id)
            if theirs is not None:
                check_version(theirs.version, expected_version, entity_name="Supplier")
            raise
        record_audit_event(
            db,
            entity_type=ENTITY_TYPE,
            entity_id=row.id,
            tenant_id=dealership_id,
            action="create",
            actor_id=actor_id,
            after=_audit(row),
        )
        return SupplierView(contact_id=contact.id, label=contact.label, is_supplier=True, row=row)

    before = _audit(row)
    for name, value in cleaned.items():
        setattr(row, name, value)
    if _audit(row) != before:
        row.version += 1
        row.updated_by = actor_id
        db.flush()
        record_audit_event(
            db,
            entity_type=ENTITY_TYPE,
            entity_id=row.id,
            tenant_id=dealership_id,
            action="update",
            actor_id=actor_id,
            before=before,
            after=_audit(row),
        )
    return SupplierView(contact_id=contact.id, label=contact.label, is_supplier=True, row=row)


# --- the label --------------------------------------------------------------------------------


@dataclass
class RefreshReport:
    changed: list[tuple[uuid.UUID, str, str]] = field(default_factory=list)
    restamped: int = 0
    # An id naming no contact, or a merged one: left alone.
    unresolved: list[tuple[uuid.UUID, uuid.UUID]] = field(default_factory=list)


def refresh_supplier_labels(db: Session, *, commit: Callable[[], None] | None = None) -> RefreshReport:
    """Re-read the name of every supplier row's contact, in id order, one `commit()` per batch.
    Each batch is read FOR NO KEY UPDATE SKIP LOCKED: a row another writer holds is left for
    the next night."""

    finish = commit or db.commit
    report = RefreshReport()
    last_id: uuid.UUID | None = None
    while True:
        stmt = select(Supplier).order_by(Supplier.id).limit(_BATCH).with_for_update(key_share=True, skip_locked=True)
        if last_id is not None:
            stmt = stmt.where(Supplier.id > last_id)
        batch = list(db.scalars(stmt).all())
        if not batch:
            return report
        last_id = batch[-1].id

        labels = get_contact_sales_labels(db, {row.contact_id for row in batch})
        now = utcnow()
        stamp_only: list[uuid.UUID] = []
        for row in batch:
            current = labels.get(row.contact_id)
            if current is None or current.merged:
                report.unresolved.append((row.id, row.contact_id))
                continue
            label = current.label[:LABEL_LENGTH]
            if label == row.contact_label:
                stamp_only.append(row.id)
                continue
            report.changed.append((row.id, row.contact_label, label))
            row.contact_label = label
            row.contact_label_refreshed_at = now
        # A copy, refreshed on purpose: no version bump (no client writes it, and a bump would
        # make an open supplier refuse its next save as stale).
        db.flush()
        if stamp_only:
            db.execute(
                update(Supplier)
                .where(Supplier.id.in_(stamp_only))
                .values(contact_label_refreshed_at=now, updated_at=Supplier.updated_at)
                .execution_options(synchronize_session=False)
            )
            report.restamped += len(stamp_only)
        finish()


def oldest_supplier_label_age_seconds(db: Session) -> float | None:
    """Age of the stalest supplier label — what the worker heartbeat records as
    `dms.label.age_seconds{label="parts.supplier"}` (rule 10). None without a row."""

    stamp = db.scalar(select(func.min(Supplier.contact_label_refreshed_at)))
    if stamp is None:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=dt.UTC)
    return (utcnow() - stamp).total_seconds()


# --- a contact merge --------------------------------------------------------------------------


def repoint_merged_supplier(db: Session, *, group_id: uuid.UUID, duplicate_id: uuid.UUID, target_id: uuid.UUID) -> int:
    """Move every Betrieb's row naming the merged `duplicate_id` to `target_id` (the end of its
    merge chain, which the caller resolved), with the survivor's name read from its owner now —
    never from the payload. A survivor the group cannot read moves the id and keeps the label
    (the nightly job relabels it once it can). Flushes only; the consumer's harness commits.
    Returns how many rows moved or were folded into the survivor's."""

    if duplicate_id == target_id:
        return 0
    rows = list(
        db.scalars(select(Supplier).where(Supplier.contact_id == duplicate_id).order_by(Supplier.id).with_for_update())
    )
    if not rows:
        return 0
    # The survivor's row in each of those Betriebe, where it has one: there the two rows fold.
    # Nobody makes or removes one meanwhile — the caller holds the survivor's contact lock.
    survivors = {
        survivor.tenant_id: survivor
        for survivor in db.scalars(
            select(Supplier)
            .where(Supplier.contact_id == target_id, Supplier.tenant_id.in_([row.tenant_id for row in rows]))
            .order_by(Supplier.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    }
    # Every article a fold below will touch, in one order across the Betriebe — before the
    # first. A row that is only re-pointed changes no article and locks none.
    lock_what_points_at(db, [row.id for row in rows if row.tenant_id in survivors])
    try:
        label: str | None = contact_display_name(get_contact_or_404(db, group_id, target_id))[:LABEL_LENGTH]
    except NotFoundError:
        label = None
    now = utcnow()
    for row in rows:
        survivor = survivors.get(row.tenant_id)
        before = _audit(row)
        if survivor is None:
            row.contact_id = target_id
            if label is not None:
                row.contact_label = label
                row.contact_label_refreshed_at = now
            row.version += 1
            db.flush()
            record_audit_event(
                db,
                entity_type=ENTITY_TYPE,
                entity_id=row.id,
                tenant_id=row.tenant_id,
                action="contact_merged",
                actor_id=None,
                before=before,
                after=_audit(row),
            )
            continue
        survivor_before = _audit(survivor)
        for name in FIELDS:
            if getattr(survivor, name) is None and getattr(row, name) is not None:
                setattr(survivor, name, getattr(row, name))
        if _audit(survivor) != survivor_before:
            survivor.version += 1
            record_audit_event(
                db,
                entity_type=ENTITY_TYPE,
                entity_id=survivor.id,
                tenant_id=survivor.tenant_id,
                action="contact_merged",
                actor_id=None,
                before=survivor_before,
                after=_audit(survivor),
            )
        # What points at the duplicate's row moves first: the row could not go while named.
        move_to_survivor(db, from_supplier_id=row.id, to_supplier_id=survivor.id)
        db.delete(row)
        db.flush()
        # Where it went: the survivor's row and contact, so the deleted row's history leads on.
        record_audit_event(
            db,
            entity_type=ENTITY_TYPE,
            entity_id=row.id,
            tenant_id=row.tenant_id,
            action="delete",
            actor_id=None,
            before=before,
            after={"mergedIntoSupplierId": str(survivor.id), "mergedIntoContactId": str(target_id)},
            reason="contact_merged",
        )
    return len(rows)


__all__ = [
    "ENTITY_TYPE",
    "FIELDS",
    "RefreshReport",
    "SupplierPage",
    "SupplierView",
    "ensure_supplier_row",
    "get_supplier",
    "list_suppliers",
    "oldest_supplier_label_age_seconds",
    "refresh_supplier_labels",
    "repoint_merged_supplier",
    "save_supplier",
]
