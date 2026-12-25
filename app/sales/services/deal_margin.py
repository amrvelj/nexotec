"""An open deal's cost basis and margin, re-read from Stock (KAN-1327,
ADR-NEW-1327).

An edit derives both (`pricing.apply_build_up`). A deal nobody edits keeps the
figures of its last edit; `refresh_deal_margin` brings them up to date without
touching the price: the margin is internal, on no customer document, so it is
no change of the offer (ADR-041, ADR-115 hold for the car's data and price).
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import ColumnElement, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.sales.models.contract import ContractStatus, SalesContract
from app.sales.models.offer import OfferStatus, SalesOffer
from app.sales.services.priced_deal import PricedDeal, project
from app.sales.services.pricing import apply_margin


def open_deal_clause(model: type[SalesOffer | SalesContract]) -> ColumnElement[bool]:
    """The deals whose margin still follows the car's cost: a draft or sent offer and a pending
    contract, on a stock car, priced from inputs it still has. Never a confirmed contract, nor the
    offer it was made from: both stand as signed (ADR-041)."""

    is_open: ColumnElement[bool]
    if model is SalesOffer:
        signed = select(SalesContract.id).where(
            SalesContract.tenant_id == SalesOffer.tenant_id,
            SalesContract.offer_id == SalesOffer.id,
            SalesContract.status.not_in((ContractStatus.PENDING, ContractStatus.CANCELLED)),
        )
        is_open = (
            SalesOffer.status.in_((OfferStatus.DRAFT, OfferStatus.OPEN))
            & SalesOffer.deleted_at.is_(None)
            & ~signed.exists()
        )
    else:
        is_open = SalesContract.status == ContractStatus.PENDING
    return (
        is_open
        & (model.vehicle_source == "stock")
        & model.stock_item_id.is_not(None)
        & model.vehicle_snapshot_frozen_at.is_not(None)
    )


def _text(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def refresh_deal_margin(db: Session, *, deal: PricedDeal, reason: str) -> bool:
    """Re-reads the cost, recomputes the margin, audits the change and re-projects the deal's row.
    The caller holds the deal's row lock and commits. The version is not bumped: no user edited the
    deal, and an open workspace's next autosave must not meet a 409 for it. False when neither
    figure moved (nothing written)."""

    before = {"costBasis": _text(deal.cost_basis), "margin": _text(deal.margin)}
    apply_margin(db, deal=deal)
    after = {"costBasis": _text(deal.cost_basis), "margin": _text(deal.margin)}
    if after == before:
        return False
    record_audit_event(
        db,
        entity_type="sales_contract" if isinstance(deal, SalesContract) else "sales_offer",
        entity_id=deal.id,
        tenant_id=deal.tenant_id,
        action="margin_refreshed",
        actor_id=None,
        before=before,
        after=after,
        reason=reason,
    )
    db.flush()
    project(db, deal)
    return True
