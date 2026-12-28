"""KAN-1695 (Anto, 27.12.2026; ADR-508): an untouched draft offer is deleted for good 30 days after
its last change, by the daily job `sales.drafts.purge_untouched` (`app/sales/daily_jobs.py`).

- **Untouched** is `edited_at`: nobody changed the offer, its lines or its trade-in since. A refreshed
  label, a followed contact merge or a stock price flagged on it is no change. An empty offer that «Offerte
  erstellen» takes again begins anew, its 30 days too (KAN-1816).
- **What goes**: the offer, its line items, its preview documents with their versions, and its deal row. A
  copy made from it stays and only loses the link to its source. Nothing in another context names a draft:
  it reserves no car and holds no valuation, so nothing is released there (rule 12). A configuration it
  took and the group's record of a car it named stay, as the owners rule (KAN-270, KAN-1339).
- **What never goes**: an offer that was generated, a cancelled one, a deleted one («Löschen» keeps the
  row), and a draft a contract was ever made from, live or cancelled: the contract names its offer for ten
  years. An offer sent before `status_before_cancel` was recorded (KAN-928), cancelled and opened again,
  stands as a draft with its number and is kept too: it cannot be told from one that was never sent.
  The database refuses the first two and the contract's as well (`app/sales/models/offer.py`).
- **The trace** is the count in the job's log line: no event (no other context knows of a draft) and no
  audit row per draft. The audit log's rows about a draft stay (append-only).

**The race with an edit or a contract**: both hold the offer's row lock to their commit. The job skips a
row that is held, locks the others and asks for their contracts again in a fresh statement, so a contract
committed before the lock is seen. An edit that waits for the job finds no offer: the 404 of any offer that
is gone.
"""

import datetime as dt
import uuid

from sqlalchemy import ColumnElement, and_, delete, func, select
from sqlalchemy.orm import Session

from app.core.audit_model import AuditEvent
from app.core.base import utcnow
from app.sales.models.contract import SalesContract
from app.sales.models.deal import SalesDeal
from app.sales.models.document import DocumentOwnerType, SalesDocument
from app.sales.models.line_item import SalesLineItem
from app.sales.models.offer import OfferStatus, SalesOffer
from app.sales.models.version import SalesOfferVersion
from app.sales.services.recent_drafts import UNTOUCHED_FOR

BATCH_SIZE = 200
# One Betrieb's part of one night; what is left goes the next.
LIMIT_PER_BETRIEB = 5_000


def _due(now: dt.datetime) -> ColumnElement[bool]:
    contracted = select(SalesContract.id).where(SalesContract.offer_id == SalesOffer.id).exists()
    reopened = (
        select(AuditEvent.id)
        .where(
            AuditEvent.entity_type == "sales_offer",
            AuditEvent.entity_id == SalesOffer.id,
            AuditEvent.action == "sales_offer_reopened",
        )
        .exists()
    )
    return and_(
        SalesOffer.status == OfferStatus.DRAFT,
        SalesOffer.deleted_at.is_(None),
        SalesOffer.edited_at <= now - UNTOUCHED_FOR,
        ~contracted,
        ~and_(SalesOffer.offer_number.is_not(None), reopened),
    )


def count_untouched_drafts(db: Session, *, now: dt.datetime | None = None) -> int:
    """How many drafts the job would delete at `now`, every Betrieb's together. Reads only."""

    return db.scalar(select(func.count()).select_from(SalesOffer).where(_due(now or utcnow()))) or 0


def purge_untouched_drafts(
    db: Session,
    *,
    now: dt.datetime | None = None,
    batch_size: int = BATCH_SIZE,
    limit_per_betrieb: int = LIMIT_PER_BETRIEB,
) -> int:
    """Betrieb by Betrieb, the longest untouched first, one commit per batch; the number deleted. A repeat
    run finds nothing to do."""

    at = now or utcnow()
    betriebe = db.scalars(select(SalesOffer.tenant_id).where(_due(at)).distinct().order_by(SalesOffer.tenant_id)).all()
    return sum(_purge_betrieb(db, tenant_id, at, batch_size, limit_per_betrieb) for tenant_id in betriebe)


def _purge_betrieb(db: Session, tenant_id: uuid.UUID, now: dt.datetime, batch_size: int, limit: int) -> int:
    purged = 0
    while purged < limit:
        locked = db.scalars(
            select(SalesOffer.id)
            .where(SalesOffer.tenant_id == tenant_id, _due(now))
            .order_by(SalesOffer.edited_at, SalesOffer.id)
            .limit(min(batch_size, limit - purged))
            .with_for_update(skip_locked=True, of=SalesOffer)
        ).all()
        if not locked:
            break
        contracted = set(db.scalars(select(SalesContract.offer_id).where(SalesContract.offer_id.in_(locked))))
        doomed = [offer_id for offer_id in locked if offer_id not in contracted]
        if doomed:
            _delete(db, doomed)
        # A draft contracted since the read above no longer matches it, so the loop always moves on.
        db.commit()
        purged += len(doomed)
    return purged


def _delete(db: Session, offer_ids: list[uuid.UUID]) -> None:
    for owned in (
        delete(SalesLineItem).where(SalesLineItem.offer_id.in_(offer_ids)),
        delete(SalesDocument).where(
            SalesDocument.owner_type == DocumentOwnerType.OFFER, SalesDocument.owner_id.in_(offer_ids)
        ),
        delete(SalesDeal).where(SalesDeal.offer_id.in_(offer_ids)),
        delete(SalesOffer).where(SalesOffer.id.in_(offer_ids)),
        # Last: the database lets a version go only once its offer is gone.
        delete(SalesOfferVersion).where(SalesOfferVersion.offer_id.in_(offer_ids)),
    ):
        db.execute(owned.execution_options(synchronize_session=False))
