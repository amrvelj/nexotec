"""The stock item's events share one envelope (ADR-PH926, KAN-926; ADR-202).

Every `inventory.stock_item.*` fact names the car it is about in its payload —
`stockItemId` (the envelope's aggregate id, as a string) and `stockNumber`
(the Betrieb's «S-000123») — so a consumer, a reconciliation report or a
person reading the outbox never looks the car up to know which one it is.
This module is the one constructor of a stock item's OutboxEvent
(`tests/cross_context/test_kan926_event_envelope.py` refuses another); each
fact adds its own keys on top. Additive only: no key an earlier message
carried changes meaning.
"""

from typing import Any

from app.core.outbox import OutboxEvent
from app.inventory.models.stock_item import StockItem

STOCK_ITEM_EVENT_PREFIX = "inventory.stock_item."
_PRODUCER = "inventory"


def stock_item_envelope(item: StockItem) -> dict[str, Any]:
    """The keys every stock item fact carries."""

    return {"stockItemId": str(item.id), "stockNumber": item.stock_number}


def stock_item_event(item: StockItem, event_type: str, payload: dict[str, Any]) -> OutboxEvent:
    """The OutboxEvent of one stock item fact: the envelope, then the fact's own keys."""

    if not event_type.startswith(STOCK_ITEM_EVENT_PREFIX):
        raise ValueError(f"{event_type!r} is not a stock item event")
    return OutboxEvent(
        event_type=event_type,
        tenant_id=item.tenant_id,
        producer=_PRODUCER,
        aggregate_type="stock_item",
        aggregate_id=item.id,
        payload={**stock_item_envelope(item), **payload},
    )
