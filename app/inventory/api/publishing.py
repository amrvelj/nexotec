"""Marketplace publishing endpoints (WP-7 PR-8, ADR-062)."""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.auth import Principal, get_current_principal
from app.core.concurrency import check_version, require_if_match
from app.core.idempotent_route import IdempotentRoute
from app.core.permissions import (
    ModuleCode,
    ReadModule,
    require_entitlement,
    require_module_read,
    require_read,
    require_write,
)
from app.db import get_db
from app.inventory.api.stock_item_read import stock_item_read
from app.inventory.models.stock_item import StockItem
from app.inventory.models.stock_item_publishing import MarketplaceChannel, StockItemPublishing
from app.inventory.schemas.publishing import (
    AddMediaRequest,
    EquipmentRead,
    ListingTextSuggestionRead,
    ListingTextSuggestionRequest,
    ListingTextUpdate,
    MediaRead,
    PublishingRead,
    ReorderMediaRequest,
    UnpublishRequest,
    WebsiteListingRead,
)
from app.inventory.schemas.stock_item import StockItemRead
from app.inventory.services import listing_suggestion, not_for_listing
from app.inventory.services import publishing as publishing_service
from app.inventory.services import stock_item as stock_item_service
from app.inventory.services import website_listing as website_listing_service
from app.inventory.services.listing_conditions import unmet
from app.inventory.services.listing_identity import marketplace_listing_checks
from app.vehicle.public import get_vehicle_equipment

# KAN-198 (D-A-04): the entitlement gate runs before any role check; an
# unlicensed module is 404 for everyone (router-level, so every route).
# KAN-869: every route reads the «marketplace_publishing» row first — every role but the technician (decision 7).
router = APIRouter(tags=["inventory"], route_class=IdempotentRoute, dependencies=[Depends(require_entitlement(ModuleCode.SALES)), Depends(require_read("marketplace_publishing")), Depends(require_module_read(ReadModule.STOCK))])


def _publishing_read(db: Session, item: StockItem, row: StockItemPublishing) -> PublishingRead:
    base = PublishingRead.model_validate(row, from_attributes=True)
    # KAN-925: per channel — a channel may refuse what another takes.
    # KAN-1265 PR 5: one computation, so the blocking list is exactly the unmet checks.
    checks = marketplace_listing_checks(db, item, row.channel)
    return base.model_copy(
        update={"blocking_conditions": unmet(checks), "listing_checks": [check.as_read() for check in checks]}
    )


@router.get("/inventory/stock-items/{stock_item_id}/publishing/{channel}", response_model=PublishingRead)
def get_publishing(
    stock_item_id: uuid.UUID,
    channel: MarketplaceChannel,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    item = stock_item_service.get_stock_item_or_404(db, principal.tenant_id, stock_item_id)
    # KAN-1285: a read writes nothing. A channel without its row reads as not
    # published (version 1); the first write that needs the row creates it.
    row = publishing_service.find_publishing(db, item, channel)
    return _publishing_read(db, item, row or publishing_service.unwritten_publishing(item, channel))


@router.patch("/inventory/stock-items/{stock_item_id}/publishing/{channel}", response_model=PublishingRead)
def update_listing_text(
    stock_item_id: uuid.UUID,
    channel: MarketplaceChannel,
    body: ListingTextUpdate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("marketplace_publishing")),
    db: Session = Depends(get_db),
):
    item = stock_item_service.get_stock_item_or_404(db, principal.tenant_id, stock_item_id)
    # KAN-396: If-Match names the channel's publishing row, the row this PATCH
    # writes and versions. KAN-1285: the GET above no longer creates it; a
    # channel without one reads as version 1, the version this first write
    # inserts the row at, so that If-Match passes here.
    row = publishing_service.get_or_create_publishing_for_update(db, item, channel)
    check_version(row.version, if_match, entity_name="StockItemPublishing")
    row = publishing_service.update_listing_text(db, item=item, channel=channel, data=body, actor_id=principal.user_id)
    return _publishing_read(db, item, row)


@router.post("/inventory/stock-items/{stock_item_id}/publishing/{channel}/publish", response_model=PublishingRead)
def publish_to_channel(
    stock_item_id: uuid.UUID,
    channel: MarketplaceChannel,
    principal: Principal = Depends(require_write("marketplace_publishing")),
    db: Session = Depends(get_db),
):
    # KAN-747: the item's row lock, as «Einkauf stornieren» takes it, so a
    # publish racing a storno judges the car after it (back in pipeline:
    # refused) or the storno sees the car published (refused) — never both.
    item = stock_item_service.get_stock_item_for_update_or_404(db, principal.tenant_id, stock_item_id)
    row = publishing_service.publish(db, item=item, channel=channel, actor_id=principal.user_id)
    return _publishing_read(db, item, row)


@router.post("/inventory/stock-items/{stock_item_id}/publishing/{channel}/unpublish", response_model=PublishingRead)
def unpublish_from_channel(
    stock_item_id: uuid.UUID,
    channel: MarketplaceChannel,
    body: UnpublishRequest,
    principal: Principal = Depends(require_write("marketplace_publishing")),
    db: Session = Depends(get_db),
):
    item = stock_item_service.get_stock_item_or_404(db, principal.tenant_id, stock_item_id)
    row = publishing_service.unpublish(db, item=item, channel=channel, confirm=body.confirm, actor_id=principal.user_id)
    return _publishing_read(db, item, row)


@router.post(
    "/inventory/stock-items/{stock_item_id}/listing-text-suggestions", response_model=ListingTextSuggestionRead
)
def suggest_listing_text(
    stock_item_id: uuid.UUID,
    body: ListingTextSuggestionRequest,
    principal: Principal = Depends(require_write("marketplace_publishing")),
    db: Session = Depends(get_db),
):
    """KAN-227 «Text vorschlagen» (FR-A-38): a description suggested by the
    Betrieb's own AI provider. Stores nothing and publishes nothing — the
    answer is for the user to take into the description and edit. Gated like
    the listing texts it fills (`marketplace_publishing`); a Betrieb without an
    AI connection gets 409 `ai_not_connected`."""

    item = stock_item_service.get_stock_item_or_404(db, principal.tenant_id, stock_item_id)
    suggestion = listing_suggestion.suggest_listing_text(
        db, item=item, language=body.language, actor_id=principal.user_id
    )
    return ListingTextSuggestionRead(
        text=suggestion.text,
        language=suggestion.language,
        prompt_adapted=suggestion.prompt_adapted,
        provider_name=suggestion.provider_name,
    )


@router.get("/inventory/stock-items/{stock_item_id}/equipment", response_model=EquipmentRead)
def get_equipment(
    stock_item_id: uuid.UUID,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    """§ ADR-062 — equipment is a fact about the car, owned and edited in
    app.vehicle; the publishing tab only reads it, via the same
    cross-context public surface promotion (PR-2) already established.
    Empty for a pipeline item with no vehicle_id yet.
    """

    item = stock_item_service.get_stock_item_or_404(db, principal.tenant_id, stock_item_id)
    if item.vehicle_id is None:
        return EquipmentRead(ausstattung_codes=[], extras=[], eigenschaften=[], provider_ausstattung={})
    return EquipmentRead.model_validate(get_vehicle_equipment(db, item.vehicle_id))


@router.get("/inventory/stock-items/{stock_item_id}/media", response_model=list[MediaRead])
def list_media(
    stock_item_id: uuid.UUID,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    stock_item_service.get_stock_item_or_404(db, principal.tenant_id, stock_item_id)
    media = publishing_service.list_media(db, tenant_id=principal.tenant_id, stock_item_id=stock_item_id)
    return [MediaRead.model_validate(m, from_attributes=True) for m in media]


@router.post("/inventory/stock-items/{stock_item_id}/media", response_model=MediaRead, status_code=201)
def add_media(
    stock_item_id: uuid.UUID,
    body: AddMediaRequest,
    principal: Principal = Depends(require_write("marketplace_publishing")),
    db: Session = Depends(get_db),
):
    item = stock_item_service.get_stock_item_or_404(db, principal.tenant_id, stock_item_id)
    media = publishing_service.add_media(db, item=item, url=body.url, actor_id=principal.user_id)
    return MediaRead.model_validate(media, from_attributes=True)


@router.post("/inventory/stock-items/{stock_item_id}/media/reorder", response_model=list[MediaRead])
def reorder_media(
    stock_item_id: uuid.UUID,
    body: ReorderMediaRequest,
    principal: Principal = Depends(require_write("marketplace_publishing")),
    db: Session = Depends(get_db),
):
    item = stock_item_service.get_stock_item_or_404(db, principal.tenant_id, stock_item_id)
    media = publishing_service.reorder_media(
        db, item=item, ordered_media_ids=body.ordered_media_ids, actor_id=principal.user_id
    )
    return [MediaRead.model_validate(m, from_attributes=True) for m in media]


@router.delete("/inventory/stock-items/{stock_item_id}/media/{media_id}", status_code=204)
def remove_media(
    stock_item_id: uuid.UUID,
    media_id: uuid.UUID,
    principal: Principal = Depends(require_write("marketplace_publishing")),
    db: Session = Depends(get_db),
):
    item = stock_item_service.get_stock_item_or_404(db, principal.tenant_id, stock_item_id)
    publishing_service.remove_media(db, item=item, media_id=media_id, actor_id=principal.user_id)


# --- The Betrieb's own website (KAN-225, D-A-26) ------------------------------------------------


def _website_read(db: Session, item: StockItem) -> WebsiteListingRead:
    row = website_listing_service.read_listing(db, item)
    checks = website_listing_service.listing_checks(db, item)
    return WebsiteListingRead(
        stock_item_id=item.id,
        is_listed=row.is_listed,
        listed_at=row.listed_at,
        unlisted_at=row.unlisted_at,
        blocking_conditions=unmet(checks),
        listing_checks=[check.as_read() for check in checks],
        version=row.version,
    )


@router.get("/inventory/stock-items/{stock_item_id}/website-listing", response_model=WebsiteListingRead)
def get_website_listing(
    stock_item_id: uuid.UUID,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    """Whether the car is on the Betrieb's website, and what would refuse
    it there — the publishing profile's missing items included (FR-A-05)."""

    item = stock_item_service.get_stock_item_or_404(db, principal.tenant_id, stock_item_id)
    return _website_read(db, item)


@router.post("/inventory/stock-items/{stock_item_id}/website-listing/publish", response_model=WebsiteListingRead)
def publish_to_website(
    stock_item_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("marketplace_publishing")),
    db: Session = Depends(get_db),
):
    item = stock_item_service.get_stock_item_for_update_or_404(db, principal.tenant_id, stock_item_id)
    check_version(website_listing_service.read_listing(db, item).version, if_match, entity_name="WebsiteListing")
    website_listing_service.list_on_website(db, item=item, actor_id=principal.user_id)
    return _website_read(db, item)


@router.post("/inventory/stock-items/{stock_item_id}/website-listing/unpublish", response_model=WebsiteListingRead)
def unpublish_from_website(
    stock_item_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("marketplace_publishing")),
    db: Session = Depends(get_db),
):
    """Takes the car off the website. Nothing is deleted at a third party, so
    no confirmation is asked (unlike a marketplace's full delivery)."""

    item = stock_item_service.get_stock_item_for_update_or_404(db, principal.tenant_id, stock_item_id)
    check_version(website_listing_service.read_listing(db, item).version, if_match, entity_name="WebsiteListing")
    website_listing_service.unlist_from_website(db, item=item, actor_id=principal.user_id)
    return _website_read(db, item)


# --- «Nicht inserieren» (KAN-1265 PR 6) ----------------------------------------------------------


@router.post(
    "/inventory/stock-items/{stock_item_id}/not-for-listing",
    response_model=StockItemRead,
    description=(
        "KAN-1265 PR 6 «Nicht inserieren» (Anto, 22.12.2026): one choice per car covering every listing "
        "(AutoScout24 and the Betrieb's website); publishing the car on any channel clears it. If-Match on the "
        "stock item. 409 `not_for_listing_while_listed` (`details.channels`) while the car is on a listing. "
        "A car already marked is answered as it stands."
    ),
)
def mark_not_for_listing(
    stock_item_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("marketplace_publishing")),
    db: Session = Depends(get_db),
):
    item = stock_item_service.get_stock_item_for_update_or_404(db, principal.tenant_id, stock_item_id)
    check_version(item.version, if_match, entity_name="StockItem")
    item = not_for_listing.mark_not_for_listing(db, item=item, actor_id=principal.user_id)
    return stock_item_read(db, item, group_id=principal.group_id)


@router.delete(
    "/inventory/stock-items/{stock_item_id}/not-for-listing",
    response_model=StockItemRead,
    description=(
        "KAN-1265 PR 6 «Rückgängig»: the car may be listed again. If-Match on the stock item; answers the car "
        "(200). A car not marked is answered as it stands."
    ),
)
def undo_not_for_listing(
    stock_item_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("marketplace_publishing")),
    db: Session = Depends(get_db),
):
    item = stock_item_service.get_stock_item_for_update_or_404(db, principal.tenant_id, stock_item_id)
    check_version(item.version, if_match, entity_name="StockItem")
    item = not_for_listing.undo_not_for_listing(db, item=item, actor_id=principal.user_id)
    return stock_item_read(db, item, group_id=principal.group_id)
