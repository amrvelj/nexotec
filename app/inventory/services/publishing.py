"""Marketplace publishing (WP-7 PR-8, ADR-062). Blocking conditions are
computed and NAMED BEFORE SEND using the marketplace's own field name —
`compute_blocking_conditions` returns (field, message) pairs, never a
generic "cannot publish". A car not yet bought may be published (KAN-1264,
ADR-380 (6)).

Unpublish is a confirmed destructive action (AS24i is a full-delivery
interface — an object no longer transmitted is DELETED at the
marketplace, statistics and URL included), never a plain toggle.
"""

import uuid

from sqlalchemy import Select, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.core.errors import BadRequestError, ConflictError
from app.core.outbox import publish as publish_event
from app.integration.public import get_enabled_connection
from app.inventory.models.stock_item import StockItem
from app.inventory.models.stock_item_publishing import (
    MAX_ADDITIONAL_MEDIA,
    MarketplaceChannel,
    PublishingState,
    StockItemMedia,
    StockItemPublishing,
    TransmissionStatus,
)
from app.inventory.schemas.publishing import ListingTextUpdate
from app.inventory.services import not_for_listing, website_listing
from app.inventory.services.listing_conditions import compute_blocking_conditions
from app.inventory.services.listing_identity import marketplace_blocking_conditions
from app.inventory.services.stock_item_audit import StockItemAuditAction, record_stock_item_audit
from app.inventory.services.stock_item_events import stock_item_event
from app.platform.public import SetupBlockedAction, require_setup_item_for

# Defined elsewhere, named here by their callers: compute_blocking_conditions
# moved to listing_conditions (KAN-225); marketplace_blocking_conditions is
# listing_identity's (KAN-925).
__all__ = ["compute_blocking_conditions", "marketplace_blocking_conditions"]


_UNIQUE_CHANNEL_ROW_CONSTRAINT = "uq_stock_item_publishing_stock_item_id_channel"


def find_publishing(db: Session, item: StockItem, channel: MarketplaceChannel) -> StockItemPublishing | None:
    """KAN-1285: the channel's row as it stands, or None — a read, never a
    write. The GET of a car's publishing state uses this; the row is created
    by the first write that needs it (listing texts, publish, unpublish)."""

    return db.scalar(
        select(StockItemPublishing).where(
            StockItemPublishing.stock_item_id == item.id, StockItemPublishing.channel == channel
        )
    )


def unwritten_publishing(item: StockItem, channel: MarketplaceChannel) -> StockItemPublishing:
    """KAN-1285: what a channel without a row reads as — not published,
    nothing sent, no texts, version 1 (the version the first write's row is
    inserted at, so an If-Match taken from this read is the one that write
    accepts). Transient: never added to the session, so it writes nothing;
    it has no id until a write creates the row."""

    return StockItemPublishing(
        id=None,
        tenant_id=item.tenant_id,
        stock_item_id=item.id,
        channel=channel,
        state=PublishingState.NOT_PUBLISHED,
        transmission_status=TransmissionStatus.PENDING,
        at_marketplace=False,
        version=1,
    )


def get_or_create_publishing(db: Session, item: StockItem, channel: MarketplaceChannel) -> StockItemPublishing:
    stmt = select(StockItemPublishing).where(
        StockItemPublishing.stock_item_id == item.id, StockItemPublishing.channel == channel
    )
    return _get_or_create(db, item, channel, stmt)


def get_or_create_publishing_for_update(
    db: Session, item: StockItem, channel: MarketplaceChannel
) -> StockItemPublishing:
    """KAN-429: an existing row locked until the caller commits, so the
    listing-text PATCH's If-Match check reads the version a concurrent save
    has just committed, not the one before it. The publishing row is the
    only row that route locks; publish and unpublish write that row alone.

    KAN-457: when no row exists yet, a concurrent first writer may be
    inserting it; ours then waits for theirs and the locked re-read takes
    their committed row — so its If-Match check answers 409, never a 500."""

    stmt = (
        select(StockItemPublishing)
        .where(StockItemPublishing.stock_item_id == item.id, StockItemPublishing.channel == channel)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    )
    return _get_or_create(db, item, channel, stmt)


def _get_or_create(
    db: Session, item: StockItem, channel: MarketplaceChannel, stmt: Select[tuple[StockItemPublishing]]
) -> StockItemPublishing:
    """The channel's row, inserted on first use. Two first users (two first
    PATCHes, a publish or an unpublish beside either; since KAN-1285 a GET
    inserts nothing) both miss the row and
    both insert it: the second insert waits for the first and then violates
    `uq_stock_item_publishing_stock_item_id_channel` (KAN-457). The savepoint
    keeps the caller's transaction alive through that, and the re-read then
    takes the winner's row. The caller's own pending rows are flushed first,
    so the except below can only ever see this row's INSERT."""

    existing = db.scalar(stmt)
    if existing is not None:
        return existing
    db.flush()
    try:
        with db.begin_nested():
            db.add(StockItemPublishing(tenant_id=item.tenant_id, stock_item_id=item.id, channel=channel))
    except IntegrityError as exc:
        # Only the concurrent first user's row is expected here; any other
        # integrity failure stays loud.
        if getattr(getattr(exc.orig, "diag", None), "constraint_name", None) != _UNIQUE_CHANNEL_ROW_CONSTRAINT:
            raise
    row = db.scalar(stmt)
    if row is None:
        raise RuntimeError("StockItemPublishing row missing after its first INSERT or the concurrent winner's")
    return row


def update_listing_text(
    db: Session, *, item: StockItem, channel: MarketplaceChannel, data: ListingTextUpdate, actor_id: uuid.UUID | None
) -> StockItemPublishing:
    row = get_or_create_publishing(db, item, channel)
    changes = data.model_dump(exclude_unset=True)
    for field, value in changes.items():
        setattr(row, field, value)
    row.updated_by = actor_id
    row.version += 1
    if changes and row.state == PublishingState.PUBLISHED:
        # KAN-957: the channel's own texts go out in its next feed.
        _state_listing_changed(db, item, [channel])
    db.commit()
    db.refresh(row)
    return row


LISTING_CHANGED_EVENT = "inventory.stock_item.listing_changed"


def published_channels(db: Session, item: StockItem) -> list[MarketplaceChannel]:
    """The channels the item is published on now, in a stable order."""

    return sorted(
        db.scalars(
            select(StockItemPublishing.channel).where(
                StockItemPublishing.tenant_id == item.tenant_id,
                StockItemPublishing.stock_item_id == item.id,
                StockItemPublishing.state == PublishingState.PUBLISHED,
            )
        ).all(),
        key=lambda channel: channel.value,
    )


def _state_listing_changed(db: Session, item: StockItem, channels: list[MarketplaceChannel]) -> None:
    """KAN-957: what a published listing shows changed (its texts, its
    photos) — one `inventory.stock_item.listing_changed` per channel, in the
    caller's transaction (rule 4), the same `{channel}` payload as
    `published` (ADR-202). The marketplace consumer re-sends that channel's
    full feed; a channel the item is not published on has no feed to change."""

    for channel in channels:
        publish_event(db, stock_item_event(item, LISTING_CHANGED_EVENT, {"channel": channel.value}))


def state_car_changed_on_its_channels(db: Session, item: StockItem) -> None:
    """The photos, and the colour and body that follow the configuration
    (KAN-1310), are shared by every channel: each one the item is published
    on learns of the change (KAN-957)."""

    _state_listing_changed(db, item, published_channels(db, item))


def publish(
    db: Session, *, item: StockItem, channel: MarketplaceChannel, actor_id: uuid.UUID | None
) -> StockItemPublishing:
    # KAN-214 (FR-A-26): a setup-checklist item marketplace publishing needs
    # (a location with opening hours) refuses it, naming the item — 409
    # `setup_checklist_item_missing`, checked before the listing's own rules.
    require_setup_item_for(db, item.tenant_id, SetupBlockedAction.MARKETPLACE_PUBLISHING)
    # KAN-925: what any listing needs, then what this channel's file needs
    # (a make, a model, a vehicle kind the channel takes).
    conditions = marketplace_blocking_conditions(db, item, channel)
    if conditions:
        raise ConflictError(
            "Publication is blocked.",
            details={"blockingConditions": [c.model_dump(by_alias=True) for c in conditions]},
        )

    row = get_or_create_publishing(db, item, channel)
    was_published = row.state == PublishingState.PUBLISHED
    row.state = PublishingState.PUBLISHED
    row.last_published_at = utcnow()
    row.updated_by = actor_id
    row.version += 1
    if not was_published:  # KAN-1265 PR 8b: the Verlauf's «Auf AutoScout24 publiziert»; a re-send is no change
        _audit(db, item, StockItemAuditAction.LISTING_PUBLISHED, actor_id, after={"channel": channel.value})
    # KAN-1265 PR 6 (Anto, 22.12.2026): publishing withdraws «Nicht inserieren», audited, here.
    not_for_listing.clear_by_publishing(db, item=item, channel=channel.value, actor_id=actor_id)
    db.flush()

    publish_event(
        db,
        stock_item_event(item, "inventory.stock_item.published", {"channel": channel.value}),
    )
    db.commit()
    db.refresh(row)
    return row


def unpublish(
    db: Session, *, item: StockItem, channel: MarketplaceChannel, confirm: bool, actor_id: uuid.UUID | None
) -> StockItemPublishing:
    """AS24i's own full-delivery semantics mean this DELETES the listing,
    its statistics and its URL at the marketplace — a confirmed
    destructive action, never a plain toggle.

    KAN-27 — this used to flip the local flag and emit NOTHING, so the
    marketplace never actually heard about it: full-delivery means the
    item is only removed from AS24's own database once we deliver a feed
    that omits it, which requires a consumer to re-run. Emits the same
    minimal `{channel}` payload as `publish()`; the transmission consumer
    re-derives "who is still published" from the database itself rather
    than trusting either event's payload.
    """

    if not confirm:
        raise BadRequestError("Unpublishing is a confirmed destructive action — resend with confirm=true.")

    refuse_while_connection_off(db, item=item, channel=channel)
    row = record_unpublished(db, item=item, channel=channel, actor_id=actor_id)
    db.commit()
    db.refresh(row)
    return row


def refuse_while_connection_off(db: Session, *, item: StockItem, channel: MarketplaceChannel) -> None:
    """KAN-735 (Anto, 2026-11-15; ADR-062 as amended): the dealer's unpublish
    is refused while the marketplace still holds the listing
    (`at_marketplace`, what the last delivered feed held) and the Betrieb has
    no enabled connection for the channel — no feed could withdraw it, so the
    car would stay live there while the screen said it was gone. 409
    `marketplace_connection_disabled`, nothing written; the way out is
    switching the connection on (Dealer Administration › Integrations). A
    listing the marketplace never received has nothing to withdraw and is
    unpublished as before. Only this dealer's action asks: the offboarding
    withdrawal (`listing_withdrawal.py`) calls `record_unpublished` directly
    and keeps KAN-718's behaviour (recorded as not delivered, reported,
    offboarding held). The storno leaves every listing as it is (KAN-1264)."""

    if not held_without_connection(db, item=item, channel=channel):
        return
    raise ConflictError(
        f"The {channel.value} connection is switched off: the marketplace still shows this listing.",
        details={"reason": "marketplace_connection_disabled", "channel": channel.value},
    )


def held_without_connection(db: Session, *, item: StockItem, channel: MarketplaceChannel) -> bool:
    """The marketplace still holds the listing (`at_marketplace`, what the
    last delivered feed held) and the Betrieb has no enabled connection for
    the channel, so no feed can withdraw it there now."""

    held = db.scalar(
        select(StockItemPublishing.at_marketplace).where(
            StockItemPublishing.stock_item_id == item.id, StockItemPublishing.channel == channel
        )
    )
    if not held:
        return False
    return get_enabled_connection(db, tenant_id=item.tenant_id, provider_code=channel.value) is None


def record_unpublished(
    db: Session, *, item: StockItem, channel: MarketplaceChannel, actor_id: uuid.UUID | None
) -> StockItemPublishing:
    """The unpublish itself — the listing's state and its
    `inventory.stock_item.unpublished` fact in the caller's transaction, not
    committed: `unpublish` above (the dealer's confirmed action) and the
    offboarding withdrawal (`services/listing_withdrawal.py`, KAN-218) share it."""

    row = get_or_create_publishing(db, item, channel)
    was_published = row.state == PublishingState.PUBLISHED
    row.state = PublishingState.NOT_PUBLISHED
    row.updated_by = actor_id
    row.version += 1
    db.flush()
    if was_published:  # KAN-1265 PR 8b: «Inserat … zurückgezogen»; the offboarding's has no user
        _audit(db, item, StockItemAuditAction.LISTING_WITHDRAWN, actor_id, after={"channel": channel.value})

    publish_event(
        db,
        stock_item_event(item, "inventory.stock_item.unpublished", {"channel": channel.value}),
    )
    return row


def list_media(db: Session, *, tenant_id: uuid.UUID, stock_item_id: uuid.UUID) -> list[StockItemMedia]:
    return list(
        db.scalars(
            select(StockItemMedia)
            .where(StockItemMedia.tenant_id == tenant_id, StockItemMedia.stock_item_id == stock_item_id)
            .order_by(StockItemMedia.position.asc())
        ).all()
    )


def _audit(
    db: Session, item: StockItem, action: StockItemAuditAction, actor_id: uuid.UUID | None, *,
    before: dict[str, object] | None = None, after: dict[str, object] | None = None,
) -> None:
    """KAN-1265 PR 8b: a listing or photo write as the car's «Verlauf» shows it, in the write's transaction."""

    record_stock_item_audit(
        db, item_id=item.id, tenant_id=item.tenant_id, action=action, actor_id=actor_id, before=before, after=after
    )


def add_media(db: Session, *, item: StockItem, url: str, actor_id: uuid.UUID | None) -> StockItemMedia:
    existing = list_media(db, tenant_id=item.tenant_id, stock_item_id=item.id)
    if len(existing) >= 1 + MAX_ADDITIONAL_MEDIA:
        raise ConflictError(
            f"A stock item may carry at most {1 + MAX_ADDITIONAL_MEDIA} images (1 main + {MAX_ADDITIONAL_MEDIA} additional).",
            details={"reason": "too_many_images", "stockItemId": str(item.id), "maxImages": 1 + MAX_ADDITIONAL_MEDIA},
        )
    next_position = len(existing) + 1
    media = StockItemMedia(tenant_id=item.tenant_id, stock_item_id=item.id, position=next_position, url=url)
    db.add(media)
    db.flush()
    _audit(db, item, StockItemAuditAction.PHOTOS_ADDED, actor_id, after={"mediaId": str(media.id), "position": next_position})
    website_listing.restate_if_listed(db, item)  # KAN-225: the website shows the photos
    state_car_changed_on_its_channels(db, item)  # KAN-957: so does each marketplace feed
    db.commit()
    db.refresh(media)
    return media


def reorder_media(
    db: Session, *, item: StockItem, ordered_media_ids: list[uuid.UUID], actor_id: uuid.UUID | None
) -> list[StockItemMedia]:
    """Picture order IS the product — main image is simply position 1.
    Reassigns 1..N in the given order; every existing media row must be
    named exactly once."""

    existing = {m.id: m for m in list_media(db, tenant_id=item.tenant_id, stock_item_id=item.id)}
    if set(existing.keys()) != set(ordered_media_ids):
        raise BadRequestError("ordered_media_ids must name every existing image exactly once.")
    previous_order = [str(media_id) for media_id in existing]  # list_media's order: by position
    if previous_order != [str(media_id) for media_id in ordered_media_ids]:
        _audit(
            db, item, StockItemAuditAction.PHOTOS_REORDERED, actor_id,
            before={"mediaIds": previous_order}, after={"mediaIds": [str(media_id) for media_id in ordered_media_ids]},
        )

    # Two-pass reassignment avoids a transient unique(stock_item_id,
    # position) collision when the new order isn't a pure rotation.
    for media in existing.values():
        media.position += 1000
    db.flush()
    for new_position, media_id in enumerate(ordered_media_ids, start=1):
        existing[media_id].position = new_position
    website_listing.restate_if_listed(db, item)
    state_car_changed_on_its_channels(db, item)
    db.commit()
    return list_media(db, tenant_id=item.tenant_id, stock_item_id=item.id)


def remove_media(db: Session, *, item: StockItem, media_id: uuid.UUID, actor_id: uuid.UUID | None) -> None:
    media = db.get(StockItemMedia, media_id)
    if media is None or media.stock_item_id != item.id:
        return
    removed_position = media.position
    db.delete(media)
    db.flush()
    _audit(db, item, StockItemAuditAction.PHOTOS_REMOVED, actor_id, before={"mediaId": str(media_id), "position": removed_position})
    # Close the gap so positions stay a dense 1..N sequence.
    for m in list_media(db, tenant_id=item.tenant_id, stock_item_id=item.id):
        if m.position > removed_position:
            m.position -= 1
    website_listing.restate_if_listed(db, item)
    state_car_changed_on_its_channels(db, item)
    db.commit()
