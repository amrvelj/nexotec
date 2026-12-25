"""`inventory.stock_item.commercial_changed` (KAN-553, ADR-115).

An open offer or a pending contract freezes its car's commercial data at
generation (ADR-041) and keeps it; Sales is told when the car in stock
changed under it, so the seller can refresh or ignore it. This module is the
one writer of that fact: every write path that can change one of the fields
below takes `commercial_state` before its change and calls
`publish_if_changed` after it, in the same transaction (rule 4).

Fields: `listPrice`, `effectivePrice`, the factory-option set (`options`),
`exteriorColour`, `odometerKm`, `configurationLabel`. Not emitted by a
storno, nor by a purchase booking except when its take-over km changes the
car's (KAN-1265 PR 12, ADR-432) — they have their own facts.

KAN-1265 PR 8b: the sale price («Verkaufspreis», `effectivePrice`) is audited
here too, for the car's «Verlauf» — every write after the create that can
change it passes this function, so none is missed. Before, after, and the
channels the car was published on then (the board's «…, Inserat
aktualisiert»). A price sent with the create (`StockItemCreate.effective_price`,
`services/stock_item.py::create_stock_item`) writes no row, and no Verlauf
entry shows it (the intake entry names only how the car came in); only the
API takes one there, the SPA's intake sends none.
"""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any, NamedTuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.core.outbox import publish
from app.core.outbox_model import OutboxMessage
from app.inventory.models.stock_item import StockItem
from app.inventory.models.stock_item_option import StockItemOption
from app.inventory.services.publishing import published_channels
from app.inventory.services.stock_item_audit import StockItemAuditAction, record_stock_item_audit
from app.inventory.services.stock_item_events import stock_item_event

EVENT_TYPE = "inventory.stock_item.commercial_changed"
_PRICE_FIELDS = ("listPrice", "effectivePrice")


def _money(value: Decimal | None) -> str | None:
    return None if value is None else str(Decimal(value).quantize(Decimal("0.01")))


def commercial_state(db: Session, item: StockItem) -> dict[str, Any]:
    """The fields an open offer cares about, as they stand (flushed)."""

    options = db.execute(
        select(StockItemOption.code, StockItemOption.label, StockItemOption.price).where(
            StockItemOption.tenant_id == item.tenant_id, StockItemOption.stock_item_id == item.id
        )
    ).all()
    return {
        "listPrice": _money(item.list_price),
        "effectivePrice": _money(item.effective_price),
        "options": sorted((code, label, _money(price)) for code, label, price in options),
        "exteriorColour": item.exterior_colour,
        "odometerKm": item.odometer_km,
        "configurationLabel": item.configuration_label,
    }


def publish_if_changed(
    db: Session, *, item: StockItem, before: dict[str, Any], actor_id: uuid.UUID | None
) -> list[str]:
    """Publishes the fact when anything in `before` moved; returns the names
    of the fields that changed (none: nothing published). Flushes first, so
    the option rows a caller added are read."""

    db.flush()
    after = commercial_state(db, item)
    changed = [field for field in after if after[field] != before.get(field)]
    if not changed:
        return []
    if "effectivePrice" in changed:
        record_stock_item_audit(
            db,
            item_id=item.id,
            tenant_id=item.tenant_id,
            action=StockItemAuditAction.SALE_PRICE_CHANGED,
            actor_id=actor_id,
            before={"effectivePrice": before.get("effectivePrice")},
            after={
                "effectivePrice": after["effectivePrice"],
                "publishedOn": [channel.value for channel in published_channels(db, item)],
            },
        )
    publish(
        db,
        stock_item_event(
            item,
            EVENT_TYPE,
            {
                "stockNumber": item.stock_number,
                "vehicleLabel": item.vehicle_label,
                "changedFields": changed,
                "prices": {
                    field: {"old": before.get(field), "new": after[field]}
                    for field in _PRICE_FIELDS
                    if field in changed
                },
                "changedAt": utcnow().isoformat(),
                "changedBy": str(actor_id) if actor_id is not None else None,
            },
        ),
    )
    return changed


class CommercialChanges(NamedTuple):
    """What changed on a stock item after a point in time: the field names in
    `publish_if_changed`'s order of first appearance, and the latest change."""

    fields: list[str]
    changed_at: dt.datetime


def commercial_changes_since(
    db: Session, *, tenant_id: uuid.UUID, stock_item_id: uuid.UUID, since: dt.datetime
) -> CommercialChanges | None:
    """KAN-928 PR-2: the commercial changes this context stated about one of
    its cars after `since`, read from its own published facts: these
    `commercial_changed` outbox rows are history, and a prune must keep them
    (ADR-271). Sales asks it when a deal that was closed — a cancelled
    offer — comes back to work and missed the facts meanwhile. None when
    nothing changed. A SELECT only."""

    fields: list[str] = []
    latest: dt.datetime | None = None
    for payload, occurred_at in db.execute(
        select(OutboxMessage.payload, OutboxMessage.occurred_at)
        .where(
            OutboxMessage.event_type == EVENT_TYPE,
            OutboxMessage.aggregate_id == stock_item_id,
            OutboxMessage.tenant_id == tenant_id,
        )
        .order_by(OutboxMessage.occurred_at)
    ):
        # As the Sales consumer reads it: `changedAt`, else the message's own time.
        payload = payload or {}
        changed_at = dt.datetime.fromisoformat(payload["changedAt"]) if payload.get("changedAt") else occurred_at
        if changed_at <= since:
            continue
        fields.extend(field for field in payload.get("changedFields") or [] if field not in fields)
        latest = changed_at if latest is None else max(latest, changed_at)
    if latest is None:
        return None
    return CommercialChanges(fields=fields, changed_at=latest)
