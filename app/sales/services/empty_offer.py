"""«Offerte erstellen» takes the user's own empty offer again instead of making another (KAN-1816; Anto,
28.12.2026). `/sales/offers/new` creates its offer before anything is chosen, so every «Weiterfahren» on
«Zuletzt begonnen» left one behind that nobody ever saw again."""

import uuid

from sqlalchemy import exists, select, update
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.sales.models.deal import SalesDeal
from app.sales.models.document import DocumentOwnerType, SalesDocument
from app.sales.models.line_item import SalesLineItem
from app.sales.models.offer import OfferStatus, SalesOffer

# All that a new offer has. Every other column holds an entry, or what follows from one, and is null until
# then; one added later counts as an entry until it is named here.
_HAS_FROM_THE_START = {
    "id", "tenant_id", "status", "version", "created_at", "updated_at", "edited_at", "created_by", "updated_by",
    "owner_user_id", "owner_label", "owner_label_refreshed_at",
}
_ENTRIES = [column for column in SalesOffer.__table__.columns if column.name not in _HAS_FROM_THE_START]


def take_empty_offer(db: Session, *, tenant_id: uuid.UUID, user_id: uuid.UUID) -> SalesOffer | None:
    """The user's newest empty draft in this Betrieb, starting now, or None.

    Empty: nobody ever changed it (`version` 1) and it holds nothing. The version alone does not say it: a copy
    starts at 1 with its source's content (and loses the link to a source that was deleted), and a printed
    document raises none.

    It begins today: `created_at` («Erstellt am») and `edited_at` (its 30 days, ADR-508) say so, and it stays
    at `version` 1. No second `sales.offer.created`: that event named this offer when it was made.

    One being saved this very moment is passed over, so the caller makes a new one. One that only stands open,
    empty, in another tab is taken: of the two tabs, the second to save is refused by its `If-Match`."""

    offer = db.scalar(
        select(SalesOffer)
        .where(
            SalesOffer.tenant_id == tenant_id,
            SalesOffer.created_by == user_id,
            SalesOffer.status == OfferStatus.DRAFT,
            SalesOffer.version == 1,
            *(column.is_(None) for column in _ENTRIES),
            ~exists().where(SalesLineItem.offer_id == SalesOffer.id),
            ~exists().where(SalesDocument.owner_type == DocumentOwnerType.OFFER, SalesDocument.owner_id == SalesOffer.id),
        )
        .order_by(SalesOffer.edited_at.desc(), SalesOffer.id.desc())
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if offer is None:
        return None
    offer.created_at = offer.edited_at = utcnow()
    db.execute(update(SalesDeal).where(SalesDeal.offer_id == offer.id).values(created_at=offer.created_at))
    db.commit()
    db.refresh(offer)
    return offer
