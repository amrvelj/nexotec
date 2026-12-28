"""SalesOffer endpoints (WP-8 PR-1, PATCH autosave added PR-2)."""

import uuid
from collections.abc import Sequence

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.auth import Principal, get_current_principal
from app.core.concurrency import check_version, require_if_match
from app.core.config import get_settings
from app.core.idempotent_route import IdempotentRoute
from app.core.pagination import SortPageParams
from app.core.permissions import (
    ModuleCode,
    ReadModule,
    require_entitlement,
    require_module_read,
    require_read,
    require_write,
)
from app.core.sorting import SortField, decode_cursor_for_sort, parse_sort
from app.core.updated_since import UpdatedSince
from app.db import get_db
from app.sales.models.offer import SalesOffer
from app.sales.schemas.line_item import LineItemPage, LineItemRead, LineItemsReplaceRequest
from app.sales.schemas.offer import (
    AttachValuationRequest,
    OfferCancelRequest,
    OfferCreateRequest,
    OfferPage,
    OfferRead,
    OfferUpdate,
    RecentDraftList,
    RecentDraftRead,
    TradeInRequest,
)
from app.sales.services import empty_offer, recent_drafts, vehicle_change
from app.sales.services import line_items as line_items_service
from app.sales.services import offer as offer_service
from app.sales.services import trade_in as trade_in_service
from app.sales.services.contact_attach_lock import lock_contact_for_attach
from app.sales.services.deal_projection import live_contracts_of
from app.sales.services.priced_deal import compute_containers, vehicle_condition

# KAN-198 (D-A-04): the entitlement gate runs before any role check; an
# unlicensed module is 404 for everyone (router-level, so every route).
# KAN-869: every route reads the «sales_offers» row first — every role but the technician (decision 7).
router = APIRouter(tags=["sales"], route_class=IdempotentRoute, dependencies=[Depends(require_entitlement(ModuleCode.SALES)), Depends(require_read("sales_offers")), Depends(require_module_read(ReadModule.SALES))])
settings = get_settings()

OFFER_SORT_FIELDS: dict[str, object] = {
    "offerNumber": SalesOffer.offer_number,
    "updatedAt": SalesOffer.updated_at,
    "createdAt": SalesOffer.created_at,
}
_DEFAULT_OFFER_SORT = [SortField(api_name="updatedAt", column=SalesOffer.updated_at, direction="desc", nullable=False)]


def _offer_reads(db: Session, offers: Sequence[SalesOffer]) -> list[OfferRead]:
    """containers is computed here (PR-2), never stored — every endpoint
    that returns an OfferRead goes through this one place, matching
    app.inventory's own ageingBucket convention. So is the live contract
    (KAN-492), read for the whole page in one query.
    """

    live = live_contracts_of(db, offers)
    reads = []
    for offer in offers:
        contract = live.get(offer.id)
        base = OfferRead.model_validate(offer, from_attributes=True)
        reads.append(
            base.model_copy(
                update={
                    "containers": compute_containers(offer),
                    "vehicle_condition": vehicle_condition(offer),
                    "live_contract_id": contract.id if contract else None,
                    "live_contract_number": contract.contract_number if contract else None,
                }
            )
        )
    return reads


def _offer_read(db: Session, offer: SalesOffer) -> OfferRead:
    return _offer_reads(db, [offer])[0]


@router.post("/sales/offers", response_model=OfferRead, status_code=201)
def create_offer(
    body: OfferCreateRequest | None = None,
    principal: Principal = Depends(require_write("sales_offers")),
    db: Session = Depends(get_db),
):
    """An empty offer to fill in. With `reuseEmpty` (KAN-1816) it is the user's own offer in which nothing was
    ever entered, if there is one; else, and without it, a new one."""

    offer = None
    if body is not None and body.reuse_empty:
        offer = empty_offer.take_empty_offer(db, tenant_id=principal.tenant_id, user_id=principal.user_id)
    if offer is None:
        offer = offer_service.create_offer(db, tenant_id=principal.tenant_id, actor_id=principal.user_id)
    return _offer_read(db, offer)


@router.get("/sales/offers", response_model=OfferPage)
def list_offers(
    sort: str | None = Query(default=None),
    limit: int = Query(default=settings.pagination_default_limit, ge=1, le=settings.pagination_max_limit),
    cursor: str | None = Query(default=None),
    contact_id: uuid.UUID | None = Query(default=None, alias="contactId"),  # KAN-464 PR-3: renamed, so camelCase
    # KAN-927: the deals on one stock car, for its detail's «Offerten & Verträge» tab.
    stock_item_id: uuid.UUID | None = Query(default=None, alias="stockItemId"),
    updated_since: UpdatedSince = None,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    sort_fields = parse_sort(sort, allowed=OFFER_SORT_FIELDS) or _DEFAULT_OFFER_SORT
    params = SortPageParams(
        limit=limit, cursor=decode_cursor_for_sort(cursor, sort_fields), sort_fields=sort_fields
    )
    rows, next_cursor, total, total_is_estimate = offer_service.list_offers(
        db, tenant_id=principal.tenant_id, contact_id=contact_id, stock_item_id=stock_item_id, updated_since=updated_since, params=params
    )
    return OfferPage(
        items=_offer_reads(db, rows),
        next_cursor=next_cursor,
        total=total,
        total_is_estimate=total_is_estimate,
    )


@router.get("/sales/offers/recent-drafts", response_model=RecentDraftList)
def list_recent_drafts(
    except_offer_id: uuid.UUID | None = Query(
        default=None, alias="exceptOfferId", description="The offer that is open: never suggested to itself."
    ),
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    """KAN-1695 — «Zuletzt begonnen»: the drafts the signed-in user started or is responsible for (KAN-1842) in
    this Betrieb, changed within the last 30 days, with a contact or a car, the newest first, at most five. No
    other read lists a draft."""

    rows = recent_drafts.list_recent_drafts(
        db, tenant_id=principal.tenant_id, user_id=principal.user_id, except_offer_id=except_offer_id
    )
    return RecentDraftList(items=[RecentDraftRead.model_validate(row, from_attributes=True) for row in rows])


@router.get("/sales/offers/{offer_id}", response_model=OfferRead)
def get_offer(
    offer_id: uuid.UUID,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    offer = offer_service.get_offer_or_404(db, principal.tenant_id, offer_id)
    return _offer_read(db, offer)


@router.patch("/sales/offers/{offer_id}", response_model=OfferRead)
def update_offer(
    offer_id: uuid.UUID,
    body: OfferUpdate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("sales_offers")),
    db: Session = Depends(get_db),
):
    # KAN-657: a new buyer's attach lock comes before the offer's row lock.
    lock_contact_for_attach(db, body.contact_id)
    offer = offer_service.get_offer_or_404(db, principal.tenant_id, offer_id, for_update=True)
    check_version(offer.version, if_match, entity_name="SalesOffer")
    offer = offer_service.update_offer(
        db, offer=offer, group_id=principal.group_id, data=body, actor_id=principal.user_id
    )
    return _offer_read(db, offer)


@router.post("/sales/offers/{offer_id}/trade-in", response_model=OfferRead)
def set_trade_in(
    offer_id: uuid.UUID,
    body: TradeInRequest,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("sales_offers")),
    db: Session = Depends(get_db),
):
    offer = offer_service.get_offer_or_404(db, principal.tenant_id, offer_id, for_update=True)
    check_version(offer.version, if_match, entity_name="SalesOffer")
    offer = trade_in_service.set_trade_in(
        db,
        deal=offer,
        group_id=principal.group_id,
        vin=body.vin,
        plate=body.plate,
        canton=body.canton,
        vehicle_label=body.vehicle_label,
        contact_id=body.contact_id,
        final_offer=body.final_offer,
        final_offer_sent="final_offer" in body.model_fields_set,
        actor_id=principal.user_id,
    )
    return _offer_read(db, offer)


@router.delete("/sales/offers/{offer_id}/trade-in", response_model=OfferRead)
def remove_trade_in(
    offer_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("sales_offers")),
    db: Session = Depends(get_db),
):
    """KAN-1331 — takes the trade-in off a draft offer: its car, its valuation reference and its
    figure. Answers with the offer re-priced; one without a trade-in is returned as it is."""

    offer = offer_service.get_offer_or_404(db, principal.tenant_id, offer_id, for_update=True)
    check_version(offer.version, if_match, entity_name="SalesOffer")
    offer = trade_in_service.remove_trade_in(db, deal=offer, actor_id=principal.user_id)
    return _offer_read(db, offer)


@router.post("/sales/offers/{offer_id}/trade-in/valuation", response_model=OfferRead)
def attach_trade_in_valuation(
    offer_id: uuid.UUID,
    body: AttachValuationRequest,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("sales_offers")),
    db: Session = Depends(get_db),
):
    offer = offer_service.get_offer_or_404(db, principal.tenant_id, offer_id, for_update=True)
    check_version(offer.version, if_match, entity_name="SalesOffer")
    offer = trade_in_service.attach_trade_in_valuation(
        db, deal=offer, valuation_id=body.valuation_id, actor_id=principal.user_id
    )
    return _offer_read(db, offer)


@router.post("/sales/offers/{offer_id}/finalize", response_model=OfferRead)
def finalize_offer(
    offer_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("sales_offers")),
    db: Session = Depends(get_db),
):
    offer = offer_service.get_offer_or_404(db, principal.tenant_id, offer_id, for_update=True)
    check_version(offer.version, if_match, entity_name="SalesOffer")
    offer = offer_service.finalize_offer(db, offer=offer, actor_id=principal.user_id)
    return _offer_read(db, offer)


@router.post("/sales/offers/{offer_id}/vehicle-refresh", response_model=OfferRead)
def refresh_offer_vehicle(
    offer_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("sales_offers")),
    db: Session = Depends(get_db),
):
    """KAN-553 (ADR-115) — «Aktualisieren»: the stock car changed since the
    offer was priced; re-freeze it and re-price, a new version. A draft
    only (409 otherwise, `require_editable`); 409 `vehicle_not_changed`
    when nothing is flagged."""

    offer = offer_service.get_offer_or_404(db, principal.tenant_id, offer_id, for_update=True)
    check_version(offer.version, if_match, entity_name="SalesOffer")
    offer = vehicle_change.refresh_vehicle(db, deal=offer, version_seen=if_match, actor_id=principal.user_id)
    return _offer_read(db, offer)


@router.post("/sales/offers/{offer_id}/vehicle-refresh/dismiss", response_model=OfferRead)
def dismiss_offer_vehicle_change(
    offer_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("sales_offers")),
    db: Session = Depends(get_db),
):
    """KAN-553 (ADR-115) — «Ignorieren»: the offer keeps its frozen car."""

    offer = offer_service.get_offer_or_404(db, principal.tenant_id, offer_id, for_update=True)
    check_version(offer.version, if_match, entity_name="SalesOffer")
    offer = vehicle_change.dismiss_vehicle_change(db, deal=offer, version_seen=if_match, actor_id=principal.user_id)
    return _offer_read(db, offer)


@router.post("/sales/offers/{offer_id}/copy", response_model=OfferRead, status_code=201)
def copy_offer(
    offer_id: uuid.UUID,
    principal: Principal = Depends(require_write("sales_offers")),
    db: Session = Depends(get_db),
):
    """KAN-12 / PRD-Sales v2 — "Copy Offer (new offerId, prefilled)". No
    `If-Match` here: the source offer is only read, never mutated —
    unlike finalize/cancel above, which change the object this endpoint
    is called on.
    """

    source = offer_service.get_offer_or_404(db, principal.tenant_id, offer_id)
    copy = offer_service.copy_offer(db, source=source, actor_id=principal.user_id)
    return _offer_read(db, copy)


@router.post("/sales/offers/{offer_id}/cancel", response_model=OfferRead)
def cancel_offer(
    offer_id: uuid.UUID,
    body: OfferCancelRequest,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("sales_offers")),
    db: Session = Depends(get_db),
):
    offer = offer_service.get_offer_or_404(db, principal.tenant_id, offer_id, for_update=True)
    check_version(offer.version, if_match, entity_name="SalesOffer")
    offer = offer_service.cancel_offer(db, offer=offer, reason=body.reason, actor_id=principal.user_id)
    return _offer_read(db, offer)


@router.post("/sales/offers/{offer_id}/reopen", response_model=OfferRead)
def reopen_offer(
    offer_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("sales_offers")),
    db: Session = Depends(get_db),
):
    """KAN-928 PR-2 (FR-S-10, «Wieder öffnen»): a cancelled offer becomes
    work again, in the status it was cancelled from. 409 `offer_not_cancelled`
    for any other status; the buyer is held to the attach rules again
    (`contact_do_not_contact`, `contact_merged`)."""

    offer = offer_service.get_offer_or_404(db, principal.tenant_id, offer_id, for_update=True)
    check_version(offer.version, if_match, entity_name="SalesOffer")
    offer = offer_service.reopen_offer(db, offer=offer, group_id=principal.group_id, actor_id=principal.user_id)
    return _offer_read(db, offer)


@router.delete("/sales/offers/{offer_id}", status_code=204)
def delete_offer(
    offer_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("sales_offers")),
    db: Session = Depends(get_db),
) -> None:
    """KAN-928 PR-2 (FR-S-10, «Löschen»): a soft delete of a cancelled offer
    no contract was made from (409 `offer_not_cancelled`,
    `offer_has_contract_record`). Afterwards every read is a 404."""

    offer = offer_service.get_offer_or_404(db, principal.tenant_id, offer_id, for_update=True)
    check_version(offer.version, if_match, entity_name="SalesOffer")
    offer_service.delete_offer(db, offer=offer, actor_id=principal.user_id)


@router.get("/sales/offers/{offer_id}/line-items", response_model=LineItemPage)
def list_offer_line_items(
    offer_id: uuid.UUID,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    offer = offer_service.get_offer_or_404(db, principal.tenant_id, offer_id)  # 404-not-403, tenant scoping
    items = line_items_service.list_line_items(db, deal=offer)
    return LineItemPage(items=[LineItemRead.model_validate(i, from_attributes=True) for i in items])


@router.put("/sales/offers/{offer_id}/line-items", response_model=OfferRead)
def replace_offer_line_items(
    offer_id: uuid.UUID,
    body: LineItemsReplaceRequest,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("sales_offers")),
    db: Session = Depends(get_db),
):
    """S-D14 — accessories are a full replace; factory options are a
    per-id patch only (see app.sales.services.line_items's own module
    docstring). Returns the offer itself (recomputed pricing) — the
    caller re-fetches GET .../line-items for the itemised list.
    """

    offer = offer_service.get_offer_or_404(db, principal.tenant_id, offer_id, for_update=True)
    check_version(offer.version, if_match, entity_name="SalesOffer")
    offer = line_items_service.replace_line_items(db, deal=offer, data=body, actor_id=principal.user_id)
    return _offer_read(db, offer)
