"""The car page's «Verlauf» (KAN-1265 PR 7; Anto, 23.12.2026: every entry, oldest first, from what
Stock records today — no backfill from the facts it sent elsewhere).

Read from two of Stock's own records, never the outbox: the car's creation stamp (`created_at`,
`created_by`, `pipeline_ref`) for the intake, and Stock's audit rows of the car
(`entity_type` `stock_item`, the car's Betrieb). The kinds `SHOWN` names show; every other audited
action is left out, each with its reason (`tests/architecture/test_stock_history_shows_every_audited_action.py`:
a new audited write fails there until it is worded or excluded).

- **Names on read, never stored** (as the service order's history, `aftersales/services/
  order_read.py`): `platform.public.get_group_display_labels` — the Betrieb's own users, a sister
  Betrieb's only while the group's read is enabled; an id outside that is unnamed.
- **The supplier as Contact names it now** (Anto, 23.12.2026: an erasure there removes it here):
  every booking, a stornoed one too, names the contact its audit row keeps (`supplierContactId`),
  and every order row the contacts it keeps before and after (`orderedFromContactId`, PR 9a),
  by `contact.public.get_contact_sales_labels`, one read for the car — never the row's copy of the
  name nor the car's; none for a row without a contact id or a contact Contact no longer has. So an
  order's supplier change says whether it cleared the supplier as its own fact (`supplierRemoved`:
  no contact after it), never by a missing name.
- **A day's photo writes fold** (Anto, 23.12.2026: a day's uploads are one row): the rows of one photo kind
  by one user on one Swiss day are one entry, where the first stands, with their count — a fact, so the
  server folds (ADR-411: the client only words it), the same for every client.
- **The cost basis as booked** (KAN-1327, `margin.cost_basis`): the row's purchase price, with its VAT
  where the row's supplier charges it, and its Nebenkosten. The price itself is never sent; the
  basis is a `MARGIN_FIGURE` (withheld «ohne Preise»).
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.contact.public import get_contact_sales_labels, resolve_live_contact_id
from app.core.config import get_settings
from app.inventory.models.stock_item import (
    DeleteBlocker,
    EarlierOdometerSource,
    StockItem,
    StockItemCondition,
    TakeOverTyres,
)
from app.inventory.schemas.stock_history import (
    StockItemHistoryEntryRead,
    StockItemHistoryKind,
    StockItemHistoryParams,
    StockItemHistoryRead,
    StockItemIntakeKind,
)
from app.inventory.services.margin import betrieb_vat_rate, cost_basis
from app.inventory.services.stock_item_audit import list_stock_item_audit
from app.platform.public import get_group_display_labels

Kind = StockItemHistoryKind

# The audited actions the Verlauf shows, each as its kind (the action's own name).
SHOWN: frozenset[str] = frozenset(kind.value for kind in Kind if kind is not Kind.INTAKE)
# A merge's row is the system's (no actor); the VIN it names is the one the car holds after it.
_VIN_CHANGES = frozenset({Kind.VIN_CORRECTED.value, Kind.VIN_CORRECTED_AT_PURCHASE.value, Kind.VEHICLE_MERGED.value})
_PHOTOS = frozenset({Kind.PHOTOS_ADDED.value, Kind.PHOTOS_REMOVED.value, Kind.PHOTOS_REORDERED.value})
# Where each row kind keeps the contacts the Verlauf names now: (`before` | `after`, key).
_CONTACT_KEYS: dict[str, tuple[tuple[str, str], ...]] = {
    Kind.PURCHASE_BOOKED.value: (("after", "supplierContactId"),),
    Kind.ORDER_RECORDED.value: (("after", "orderedFromContactId"),),
    Kind.ORDER_SUPPLIER_CHANGED.value: (("before", "orderedFromContactId"), ("after", "orderedFromContactId")),
}


def _fold_photos(rows: list[Any]) -> tuple[list[Any], dict[uuid.UUID, int]]:
    """The rows to show — a photo kind's first row of each (kind, user, Swiss day) — and each such
    row's count. Other rows pass as they are."""

    zone = ZoneInfo(get_settings().session_timezone)
    first: dict[tuple[str, uuid.UUID | None, dt.date], Any] = {}
    counts: dict[uuid.UUID, int] = {}
    shown: list[Any] = []
    for row in rows:
        if row.action not in _PHOTOS:
            shown.append(row)
            continue
        key = (row.action, row.actor_id, row.created_at.astimezone(zone).date())
        lead = first.setdefault(key, row)
        if lead is row:
            shown.append(row)
        counts[lead.id] = counts.get(lead.id, 0) + 1
    return shown, counts


def _intake_kind(pipeline_ref: str | None) -> StockItemIntakeKind:
    # `contract:<id>:trade_in` / `contract:<id>:manual` (services/pipeline.py); none for a car taken in
    # at the Stock list — whether through the configurator, the hand-typed form before KAN-463, or
    # with a configuration attached later: the row does not tell them apart.
    if not pipeline_ref:
        return StockItemIntakeKind.MANUAL
    return StockItemIntakeKind.TRADE_IN if pipeline_ref.endswith(":trade_in") else StockItemIntakeKind.CONTRACT


def _amount(raw: Any) -> Decimal | None:
    # A value the audit log redacted (ADR-121) or never had reads as none.
    if raw is None:
        return None
    try:
        return Decimal(str(raw))
    except InvalidOperation:
        return None


def _text(raw: Any) -> str | None:
    return raw if isinstance(raw, str) and raw != "" else None


def _condition(raw: Any) -> StockItemCondition | None:
    try:
        return StockItemCondition(raw)
    except ValueError:
        return None


def _tyres(raw: Any) -> TakeOverTyres | None:
    try:
        return TakeOverTyres(raw)
    except ValueError:
        return None


def _count(raw: Any) -> int | None:
    return raw if isinstance(raw, int) and not isinstance(raw, bool) else None


_SOURCES = frozenset(source.value for source in EarlierOdometerSource)
_BLOCKERS = frozenset(blocker.value for blocker in DeleteBlocker)


def _uuid(raw: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(raw) if isinstance(raw, str) else None
    except ValueError:
        return None


def _date(raw: Any) -> dt.date | None:
    try:
        return dt.date.fromisoformat(raw) if isinstance(raw, str) else None
    except ValueError:
        return None


def _supplier_labels(db: Session, *, group_id: uuid.UUID, contact_ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    """Each booking contact's name as Contact names it now, by the id the booking keeps. A merged
    contact is named by the contact its merge chain ends at in the group (`resolve_live_contact_id`,
    the path Stock's merge consumer moves the car's supplier along), so the Verlauf names whom the
    purchase card names; a chain that leaves the group or ends nowhere names nobody."""

    if not contact_ids:
        return {}
    found = get_contact_sales_labels(db, contact_ids)
    live: dict[uuid.UUID, uuid.UUID] = {}
    for contact_id in contact_ids:
        label = found.get(contact_id)
        if label is not None and label.merged:
            end = resolve_live_contact_id(db, group_id=group_id, contact_id=contact_id)
            if end is not None:
                live[contact_id] = end
    survivors = get_contact_sales_labels(db, set(live.values())) if live else {}
    names: dict[uuid.UUID, str] = {}
    for contact_id in contact_ids:
        label = found.get(contact_id)
        if label is None:
            continue
        if not label.merged:
            names[contact_id] = label.label
            continue
        end_id = live.get(contact_id)
        end_label = survivors.get(end_id) if end_id is not None else None
        if end_label is not None:
            names[contact_id] = end_label.label
    return names


def read_history(db: Session, *, item: StockItem, group_id: uuid.UUID) -> StockItemHistoryRead:
    """The car's Verlauf. The caller read `item` under the token's tenant (404 otherwise)."""

    rows = [
        row
        for row in list_stock_item_audit(db, item_id=item.id, tenant_id=item.tenant_id)
        if row.action in SHOWN
    ]
    rows, photo_counts = _fold_photos(rows)
    suppliers = _supplier_labels(
        db,
        group_id=group_id,
        contact_ids={
            contact
            for row in rows
            for snapshot, key in _CONTACT_KEYS.get(row.action, ())
            if (contact := _uuid((getattr(row, snapshot) or {}).get(key)))
        },
    )

    booked = any(row.action == Kind.PURCHASE_BOOKED.value for row in rows)
    vat_rate = betrieb_vat_rate(db, item.tenant_id) if booked else None

    def supplier(snapshot: dict[str, Any], key: str = "supplierContactId") -> str | None:
        contact = _uuid(snapshot.get(key))
        return suppliers.get(contact) if contact is not None else None

    def params(row: Any) -> StockItemHistoryParams | None:
        """The row's facts; None for a row its writer cannot have written, which is left out."""

        after: dict[str, Any] = row.after or {}
        before: dict[str, Any] = row.before or {}
        if row.action == Kind.PURCHASE_BOOKED.value:
            price = _amount(after.get("purchasePrice"))
            charges_vat = after.get("supplierIsVatRegistered") is True
            return StockItemHistoryParams(
                purchase_date=_date(after.get("purchaseDate")),
                supplier_label=supplier(after),
                cost_basis=cost_basis(
                    purchase_price=price,
                    supplier_charges_vat=charges_vat,
                    landed_cost_total=_amount(after.get("additionalCosts")) or Decimal(0),
                    vat_rate=vat_rate,
                ),
            )
        if row.action == Kind.PURCHASE_STORNO.value:
            return StockItemHistoryParams(reason=_text(row.reason))
        if row.action == Kind.CONDITION_CHANGED.value:
            return StockItemHistoryParams(
                from_condition=_condition(before.get("condition")),
                to_condition=_condition(after.get("condition")),
                reason=_text(row.reason),
            )
        if row.action == Kind.VEHICLE_MERGED.value and _text(after.get("vin")) is None:
            # Cannot occur: a merge moves only items with a record, and an item gets one only at promotion,
            # which gives it the record's VIN (or chassis number); nothing clears it. Anto words no sentence
            # for a merge without one, so such a row is not shown.
            return None
        if row.action in _VIN_CHANGES:
            # Only «VIN korrigieren»'s reason is a person's (Anto, 23.12.2026: shown); the booking's
            # (`configuration_vin_wins`) and the merge's (`vehicle_merged`) are system codes, never sent.
            return StockItemHistoryParams(
                from_vin=_text(before.get("vin")),
                to_vin=_text(after.get("vin")),
                reason=_text(row.reason) if row.action == Kind.VIN_CORRECTED.value else None,
            )
        if row.action == Kind.CONFIGURATION_ATTACHED.value:
            return StockItemHistoryParams(configuration_label=_text(after.get("configurationLabel")))
        if row.action == Kind.SUPPLIER_VAT_STATUS_OVERRIDDEN.value:
            # A row whose value is not a bool is not shown. It cannot occur: the booking's
            # `supplierIsVatRegistered` is a required bool and `purchase.record_purchase` records it as sent.
            registered = after.get("supplierIsVatRegistered")
            return StockItemHistoryParams(supplier_is_vat_registered=registered) if isinstance(registered, bool) else None
        if row.action == Kind.SALE_PRICE_CHANGED.value:
            published_on = after.get("publishedOn")
            return StockItemHistoryParams(
                from_price=_amount(before.get("effectivePrice")),
                to_price=_amount(after.get("effectivePrice")),
                published_on=[c for c in published_on if isinstance(c, str)] if isinstance(published_on, list) else [],
            )
        if row.action in {Kind.LISTING_PUBLISHED.value, Kind.LISTING_WITHDRAWN.value}:
            return StockItemHistoryParams(channel=_text(after.get("channel")))
        if row.action == Kind.ORDER_RECORDED.value:
            return StockItemHistoryParams(
                supplier_label=supplier(after, "orderedFromContactId"),
                order_date=_date(after.get("orderDate")),
                expected_delivery=_date(after.get("expectedDelivery")),
            )
        if row.action == Kind.ORDER_SUPPLIER_CHANGED.value:
            return StockItemHistoryParams(
                supplier_label=supplier(after, "orderedFromContactId"),
                from_supplier_label=supplier(before, "orderedFromContactId"),
                supplier_removed=_uuid(after.get("orderedFromContactId")) is None,
            )
        if row.action == Kind.ORDER_DATE_CHANGED.value:
            return StockItemHistoryParams(
                order_date=_date(after.get("orderDate")), from_order_date=_date(before.get("orderDate"))
            )
        if row.action == Kind.ORDER_DELIVERY_CHANGED.value:
            return StockItemHistoryParams(
                expected_delivery=_date(after.get("expectedDelivery")),
                from_expected_delivery=_date(before.get("expectedDelivery")),
            )
        if row.action == Kind.ODOMETER_BELOW_AT_PURCHASE.value:
            source = before.get("source")
            return StockItemHistoryParams(
                odometer_km=_count(after.get("odometerKm")),
                earlier_odometer_km=_count(before.get("odometerKm")),
                earlier_odometer_source=EarlierOdometerSource(source) if source in _SOURCES else None,
            )
        if row.action == Kind.KEY_COUNT_CHANGED.value:
            return StockItemHistoryParams(
                key_count=_count(after.get("keyCount")), from_key_count=_count(before.get("keyCount"))
            )
        if row.action == Kind.TYRES_CHANGED.value:
            return StockItemHistoryParams(tyres=_tyres(after.get("tyres")), from_tyres=_tyres(before.get("tyres")))
        if row.action == Kind.TAKE_OVER_CONDITION_CHANGED.value:
            # The text is the car's internal note of its condition: the entry says only that it changed.
            return StockItemHistoryParams()
        if row.action == Kind.PURCHASE_DRAFT_DISCARDED.value:
            # Only who discarded it (the entry's actor): the draft's figures never reach the Verlauf.
            return StockItemHistoryParams()
        if row.action == Kind.ORIGIN_CONTRACT_CANCELLED.value:
            kept_because = after.get("keptBecause")
            return StockItemHistoryParams(
                contract_number=_text(after.get("contractNumber")),
                kept_because=[DeleteBlocker(code) for code in kept_because if code in _BLOCKERS]
                if isinstance(kept_because, list)
                else [],
            )
        if row.action in _PHOTOS:
            return StockItemHistoryParams(photo_count=photo_counts.get(row.id, 1))
        if row.action == Kind.NOTIONAL_INPUT_TAX_OVERRIDE.value:
            applicable = after.get("notionalInputTaxApplicable")
            return StockItemHistoryParams(
                notional_input_tax_applicable=applicable if isinstance(applicable, bool) else None,
                notional_input_tax_amount=_amount(after.get("notionalInputTaxAmount")),
                reason=_text(row.reason),
            )
        return StockItemHistoryParams(channel=_text(after.get("channel")))

    actors = {row.actor_id for row in rows if row.actor_id is not None}
    if item.created_by is not None:
        actors.add(item.created_by)
    _, labels = (
        get_group_display_labels(
            db, group_id=group_id, dealership_id=item.tenant_id, dealership_ids=set(), user_ids=actors
        )
        if actors
        else ({}, {})
    )

    entries = [
        StockItemHistoryEntryRead(
            id=item.id,
            occurred_at=item.created_at,
            kind=Kind.INTAKE,
            actor_id=item.created_by,
            actor_label=labels.get(item.created_by) if item.created_by is not None else None,
            params=StockItemHistoryParams(intake_kind=_intake_kind(item.pipeline_ref)),
        ),
        *(
            StockItemHistoryEntryRead(
                id=row.id,
                occurred_at=row.created_at,
                kind=Kind(row.action),
                actor_id=row.actor_id,
                actor_label=labels.get(row.actor_id) if row.actor_id is not None else None,
                params=shown,
            )
            for row in rows
            if (shown := params(row)) is not None
        ),
    ]
    # Oldest first; the intake leads a write made in the same instant (a stable sort).
    entries.sort(key=lambda entry: entry.occurred_at)
    return StockItemHistoryRead(items=entries)
