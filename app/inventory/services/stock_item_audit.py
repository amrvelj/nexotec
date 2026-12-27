"""The one writer of a stock car's audit rows (KAN-1265 PR 8a; ADR-411, addendum).

Every row Stock writes on a car (`entity_type="stock_item"`) goes through `record_stock_item_audit`,
its action a member of `StockItemAuditAction`, and the car's «Verlauf» reads them through
`list_stock_item_audit`. So the enum is the complete list of what Stock audits on a car: the
«Verlauf» shows each member or excludes it with its reason
(`tests/architecture/test_stock_history_shows_every_audited_action.py`), and inventory reaches the
core audit log only through this module.
"""

from __future__ import annotations

import uuid
from enum import StrEnum
from typing import Any

from sqlalchemy.orm import Session

from app.core.audit import list_audit_events, record_audit_event
from app.core.audit_model import AuditEvent

ENTITY_TYPE = "stock_item"


class StockItemAuditAction(StrEnum):
    """Each value is the row's `action`, as stored."""

    PURCHASE_BOOKED = "purchase_booked"
    PURCHASE_STORNO = "purchase_storno"
    CONDITION_CHANGED = "condition_changed"
    NOT_FOR_LISTING_MARKED = "not_for_listing_marked"
    NOT_FOR_LISTING_UNDONE = "not_for_listing_undone"
    NOT_FOR_LISTING_CLEARED = "not_for_listing_cleared"
    VIN_CORRECTED = "vin_corrected"
    VIN_CORRECTED_AT_PURCHASE = "vin_corrected_at_purchase"
    CONFIGURATION_ATTACHED = "configuration_attached"
    SUPPLIER_VAT_STATUS_OVERRIDDEN = "supplier_vat_status_overridden"
    NOTIONAL_INPUT_TAX_OVERRIDE = "notional_input_tax_override"
    VEHICLE_MERGED = "vehicle_merged"
    INVOICING_GATE_ALARM = "invoicing_gate_alarm"
    SALE_PRICE_CHANGED = "sale_price_changed"
    LISTING_PUBLISHED = "listing_published"
    LISTING_WITHDRAWN = "listing_withdrawn"
    WEBSITE_LISTED = "website_listed"
    WEBSITE_UNLISTED = "website_unlisted"
    PHOTOS_ADDED = "photos_added"
    PHOTOS_REMOVED = "photos_removed"
    PHOTOS_REORDERED = "photos_reordered"
    ORDER_RECORDED = "order_recorded"
    ORDER_SUPPLIER_CHANGED = "order_supplier_changed"
    ORDER_DATE_CHANGED = "order_date_changed"
    ORDER_DELIVERY_CHANGED = "order_delivery_changed"
    # KAN-1265 PR 12 (Anto, 25.12.2026, rulings cc, dd): a booking below the km known before, and
    # each later change of a take-over fact (`services/take_over.py`).
    ODOMETER_BELOW_AT_PURCHASE = "odometer_below_at_purchase"
    KEY_COUNT_CHANGED = "key_count_changed"
    TYRES_CHANGED = "tyres_changed"
    TAKE_OVER_CONDITION_CHANGED = "take_over_condition_changed"
    # KAN-1265 PR 13a (Anto, 26.12.2026, ruling qq): «Entwurf verwerfen» — the one trace a purchase draft
    # leaves (a save is not audited; `services/purchase_draft.py`).
    PURCHASE_DRAFT_DISCARDED = "purchase_draft_discarded"
    # KAN-1694 (FR-I-02b): the contract a trade-in's car came from was cancelled and the car stays, with what
    # keeps it (`services/cancelled_trade_in.py`).
    ORIGIN_CONTRACT_CANCELLED = "origin_contract_cancelled"
    # KAN-926 (FR-I-04): the car's last row; its page and «Verlauf» are 404 from then on.
    DELETED = "deleted"


def record_stock_item_audit(
    db: Session,
    *,
    item_id: uuid.UUID,
    tenant_id: uuid.UUID,
    action: StockItemAuditAction,
    actor_id: uuid.UUID | None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    reason: str | None = None,
) -> None:
    record_audit_event(
        db,
        entity_type=ENTITY_TYPE,
        entity_id=item_id,
        tenant_id=tenant_id,
        action=StockItemAuditAction(action).value,
        actor_id=actor_id,
        before=before,
        after=after,
        reason=reason,
    )


def list_stock_item_audit(db: Session, *, item_id: uuid.UUID, tenant_id: uuid.UUID) -> list[AuditEvent]:
    """The car's audit rows, oldest first."""

    return list_audit_events(db, entity_type=ENTITY_TYPE, entity_id=item_id, tenant_id=tenant_id)
