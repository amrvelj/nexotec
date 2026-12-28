"""«Offerte erstellen» takes the user's own empty offer again instead of making another (KAN-1816; Anto,
28.12.2026). `/sales/offers/new` creates its offer before anything is chosen, so every «Weiterfahren» on
«Zuletzt begonnen» left one behind that nobody ever saw again."""

import uuid

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.sales.models.deal import SalesDeal
from app.sales.models.offer import OfferStatus, SalesOffer


def take_empty_offer(db: Session, *, tenant_id: uuid.UUID, user_id: uuid.UUID) -> SalesOffer | None:
    """The user's newest empty draft in this Betrieb, starting now, or None.

    Empty is what the screen calls untouched (`isUntouchedOffer.ts`): `version` 1, because every write a
    person makes to the offer, its lines or its trade-in raises it, its responsible seller included. A copy
    starts at 1 too, with the content of its source, and is never taken; nor is an offer with a number,
    which a contract made from the draft gives it.

    It begins today: `created_at` («Erstellt am») and `edited_at` (its 30 days, ADR-508) say so, and it stays
    at `version` 1. No second `sales.offer.created`: that event named this offer when it was made.

    One that is being written to in another tab is passed over, so the caller makes a new one; an edit that
    committed first no longer matches when the lock is taken."""

    offer = db.scalar(
        select(SalesOffer)
        .where(
            SalesOffer.tenant_id == tenant_id,
            SalesOffer.created_by == user_id,
            SalesOffer.status == OfferStatus.DRAFT,
            SalesOffer.deleted_at.is_(None),
            SalesOffer.version == 1,
            SalesOffer.copied_from_offer_id.is_(None),
            SalesOffer.offer_number.is_(None),
            SalesOffer.contact_id.is_(None),
            SalesOffer.vehicle_source.is_(None),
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
