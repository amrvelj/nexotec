"""The drafts a seller recently started or was handed, suggested on an empty new offer (KAN-1695; Anto,
27.12.2026, option A; KAN-1842): the one place that shows a draft. Every list leaves drafts out (`offer.list_offers`,
`deal.list_deals`), and an untouched one is removed after `UNTOUCHED_FOR`."""

import datetime as dt
import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import Row, func, or_, select
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.sales.models.contract import ContractStatus, SalesContract
from app.sales.models.offer import OfferStatus, SalesOffer

# «Ohne Änderung wird ein Entwurf nach 30 Tagen gelöscht» (Anto, 27.12.2026).
UNTOUCHED_FOR = dt.timedelta(days=30)

RECENT_DRAFTS_SHOWN = 5


def list_recent_drafts(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    except_offer_id: uuid.UUID | None = None,
    now: dt.datetime | None = None,
) -> Sequence[Row[Any]]:
    """The newest changed first, at most `RECENT_DRAFTS_SHOWN`: the drafts this user started (`created_by`) or
    is responsible for (`owner_user_id`: a leaver's drafts go to a colleague, who found them nowhere; KAN-1842,
    Anto, 28.12.2026), in this Betrieb, with a contact or a car, still to be continued (a live contract makes
    the offer read-only, KAN-408)."""

    car = func.coalesce(SalesOffer.vehicle_label, SalesOffer.configuration_label)
    contracted = (
        select(SalesContract.id)
        .where(SalesContract.offer_id == SalesOffer.id, SalesContract.status != ContractStatus.CANCELLED)
        .exists()
    )
    stmt = (
        select(
            SalesOffer.id, SalesOffer.contact_label, car.label("vehicle_label"), SalesOffer.edited_at.label("changed_at"),
        )
        .where(
            SalesOffer.tenant_id == tenant_id,
            or_(SalesOffer.created_by == user_id, SalesOffer.owner_user_id == user_id),
            SalesOffer.status == OfferStatus.DRAFT,
            SalesOffer.deleted_at.is_(None),
            SalesOffer.edited_at > (now or utcnow()) - UNTOUCHED_FOR,
            or_(SalesOffer.contact_id.is_not(None), car.is_not(None)),
            ~contracted,
        )
        .order_by(SalesOffer.edited_at.desc(), SalesOffer.id.desc())
        .limit(RECENT_DRAFTS_SHOWN)
    )
    if except_offer_id is not None:
        stmt = stmt.where(SalesOffer.id != except_offer_id)
    return db.execute(stmt).all()
