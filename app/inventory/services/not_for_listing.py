"""«Nicht inserieren» (KAN-1265 PR 6; Anto, 22.12.2026): the dealer's choice
not to list a car — ONE choice per car, covering EVERY listing (AutoScout24
and the Betrieb's website). Stock owns the fact (`stock_item.not_for_listing_*`).

Rules held here:
- **Marking** a car published on a marketplace or listed on the website is
  refused — on a marketplace also while its last delivered feed still holds
  the car (`at_marketplace`: an unpublish not yet delivered leaves the
  listing live there; ADR-062 as amended judges «still listed» by it) (409 `not_for_listing_while_listed`, naming the channels): the
  choice would contradict what the buyers see. Marking a marked car, and
  undoing an unmarked one, change nothing and answer the car as it stands
  (no version step, no audit row) — a second press of the same link is a no-op.
- **Publishing clears it** (Anto: «publishing clears it, and the history says
  so»): `clear_by_publishing` runs inside the publish's own transaction (the
  marketplace's `publishing.publish`, the website's `list_on_website`).
- Every change is audited on the stock item (`not_for_listing_marked`,
  `not_for_listing_undone`, `not_for_listing_cleared` with the
  channel). Who marked it is the user id and the name as it stood (never
  refreshed: a record of its moment, ADR-386's pattern), read once through
  `platform.public.get_user_display_labels`.
- No outbox event: no other context reads the choice today (the public
  website projection reads only the listing it is told about, and a marked
  car is never listed).

The module reads the publishing and website rows itself, so the two writers
that clear the mark can import it without a cycle.
"""

import uuid
from collections import defaultdict
from collections.abc import Collection

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.core.errors import ConflictError
from app.inventory.models.stock_item import StockItem
from app.inventory.models.stock_item_publishing import PublishingState, StockItemPublishing
from app.inventory.models.website_listing import StockItemWebsiteListing
from app.inventory.services.stock_item_audit import StockItemAuditAction, record_stock_item_audit
from app.platform.public import get_user_display_labels

WEBSITE_CHANNEL = "website"


def listed_channels(db: Session, item: StockItem) -> list[str]:
    """The channels the car is on now (`listed_channels_of`)."""

    return listed_channels_of(db, tenant_id=item.tenant_id, stock_item_ids=[item.id]).get(item.id, [])


def listed_channels_of(
    db: Session, *, tenant_id: uuid.UUID, stock_item_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, list[str]]:
    """The channels each listed car of the Betrieb is on now: each marketplace
    it is published on or whose last delivered feed still holds it (by value,
    sorted), then «website» when the Betrieb's website lists it (stated, never
    transmitted: `is_listed` is what the public projection shows). A car on
    none is absent. Two queries for a page of cars."""

    if not stock_item_ids:
        return {}
    on: dict[uuid.UUID, list[str]] = defaultdict(list)
    published = db.execute(
        select(StockItemPublishing.stock_item_id, StockItemPublishing.channel).where(
            StockItemPublishing.tenant_id == tenant_id,
            StockItemPublishing.stock_item_id.in_(stock_item_ids),
            or_(StockItemPublishing.state == PublishingState.PUBLISHED, StockItemPublishing.at_marketplace),
        )
    ).all()
    for stock_item_id, channel in sorted(published, key=lambda row: row.channel.value):
        on[stock_item_id].append(channel.value)
    on_website = db.scalars(
        select(StockItemWebsiteListing.stock_item_id).where(
            StockItemWebsiteListing.tenant_id == tenant_id,
            StockItemWebsiteListing.stock_item_id.in_(stock_item_ids),
            StockItemWebsiteListing.is_listed.is_(True),
        )
    )
    for stock_item_id in on_website:
        on[stock_item_id].append(WEBSITE_CHANNEL)
    return dict(on)


def actor_label(db: Session, actor_id: uuid.UUID | None) -> str | None:
    """Who acts, by the name as it stands now; none for the system."""

    if actor_id is None:
        return None
    found = get_user_display_labels(db, [actor_id]).get(actor_id)
    return found.label if found is not None else None


def mark_not_for_listing(db: Session, *, item: StockItem, actor_id: uuid.UUID | None) -> StockItem:
    """The caller holds the item's row lock and checked If-Match."""

    if item.not_for_listing_at is not None:
        return item
    channels = listed_channels(db, item)
    if channels:
        raise ConflictError(
            "The car is listed; take it off every listing before choosing not to list it.",
            details={"reason": "not_for_listing_while_listed", "channels": channels},
        )
    item.not_for_listing_at = utcnow()
    item.not_for_listing_by = actor_id
    item.not_for_listing_by_label = actor_label(db, actor_id)
    item.updated_by = actor_id
    item.version += 1
    db.flush()
    record_stock_item_audit(
        db,
        item_id=item.id,
        tenant_id=item.tenant_id,
        action=StockItemAuditAction.NOT_FOR_LISTING_MARKED,
        actor_id=actor_id,
        before={"notForListing": False},
        after={"notForListing": True},
    )
    db.commit()
    db.refresh(item)
    return item


def undo_not_for_listing(db: Session, *, item: StockItem, actor_id: uuid.UUID | None) -> StockItem:
    """«Rückgängig». The caller holds the item's row lock and checked If-Match."""

    if item.not_for_listing_at is None:
        return item
    _clear(db, item=item, actor_id=actor_id, action=StockItemAuditAction.NOT_FOR_LISTING_UNDONE, channel=None)
    db.commit()
    db.refresh(item)
    return item


def clear_by_publishing(db: Session, *, item: StockItem, channel: str, actor_id: uuid.UUID | None) -> None:
    """Publishing the car on `channel` withdraws «Nicht inserieren», in the
    publish's transaction (never commits). Nothing when the car is not marked."""

    if item.not_for_listing_at is None:
        return
    _clear(db, item=item, actor_id=actor_id, action=StockItemAuditAction.NOT_FOR_LISTING_CLEARED, channel=channel)


def _clear(
    db: Session, *, item: StockItem, actor_id: uuid.UUID | None, action: StockItemAuditAction, channel: str | None
) -> None:
    before = {
        "notForListing": True,
        "notForListingAt": item.not_for_listing_at.isoformat() if item.not_for_listing_at else None,
        "notForListingBy": str(item.not_for_listing_by) if item.not_for_listing_by else None,
    }
    item.not_for_listing_at = None
    item.not_for_listing_by = None
    item.not_for_listing_by_label = None
    item.updated_by = actor_id
    item.version += 1
    db.flush()
    after: dict[str, object] = {"notForListing": False}
    if channel is not None:
        after["channel"] = channel
    record_stock_item_audit(
        db,
        item_id=item.id,
        tenant_id=item.tenant_id,
        action=action,
        actor_id=actor_id,
        before=before,
        after=after,
    )
