"""KAN-1695: a sent offer has its number, and the database holds that
(`ck_sales_offer_open_has_number`). A test that needs a sent offer but not the generation (a priced car, a
document) sets it here as the generation does, number included."""

import uuid

from sqlalchemy.orm import Session

from app.sales.models.offer import OfferStatus, SalesOffer
from app.sales.services.deal_projection import upsert_deal_projection
from app.sales.services.numbering import take_offer_number


def as_sent(db: Session, offer: SalesOffer | uuid.UUID) -> SalesOffer:
    """The offer, sent: status, number and deal row; flushed, not committed."""

    row = offer if isinstance(offer, SalesOffer) else db.get(SalesOffer, offer)
    assert row is not None
    take_offer_number(db, row)
    row.status = OfferStatus.OPEN
    db.flush()
    upsert_deal_projection(db, offer=row)
    return row
