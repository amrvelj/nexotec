"""A deal's cost basis and margin follow the car's cost in Stock (KAN-1327,
ADR-NEW-1327; KAN-1067, Anto, 15.12.2026, option 1; ADR-NEW-1067).

- **Which deals:** an open offer and a pending contract, and a confirmed
  contract until its invoice is requested (`cost_following_clause`): a car is
  often signed before it is bought, and Nebenkosten come in later.
- **When:** an edit derives both figures (`pricing.apply_build_up`); without one,
  Stock's facts do — `inventory.stock_item.purchased`, `.storno` and
  `.cost_changed` (`refresh_deals_on_car`, the consumers' write). None carries an
  amount (ADR-029): the cost is re-read through `inventory.public` as it is now,
  so the order of delivery does not matter. A deal that was out of reach
  meanwhile re-reads it when it opens again.
- **Fixed at «Rechnung anfordern»** (`fix_margin`): the cost is read once more
  under the contract's row lock, then `margin_fixed_at` is set and nothing moves
  the figure again, so commission rests on one figure.
- **Fixed already: a contract signed with a figure before KAN-1327's formula.** Confirmed contracts
  keep their stored figure (Anto, 24.12.2026; ADR-041): migration 7d3b9e1f4a60 set its
  `margin_fixed_at` to the signature, so no cost, storno or invoice request rewrites it. One the old
  instance confirmed after the migration: `scripts/backfill_open_deal_margins.py --signed-before`.
- **Never the price** (ADR-041, ADR-115): the margin is internal, on no customer
  document, so a refresh is no change of the deal. It bumps no version — no user
  edited the deal, and an open screen's next save must not meet a 409 for it — and
  is audited (`margin_refreshed`).
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import ColumnElement, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.sales.models.contract import ContractStatus, SalesContract
from app.sales.models.offer import OfferStatus, SalesOffer
from app.sales.services.priced_deal import PricedDeal, project
from app.sales.services.pricing import apply_margin


def open_deal_clause(model: type[SalesOffer | SalesContract]) -> ColumnElement[bool]:
    """The open deals on a stock car, priced from inputs they still have: a draft or sent offer and
    a pending contract. Not the offer of a signed contract: it stands as signed (ADR-041)."""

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


def signed_contract_clause() -> ColumnElement[bool]:
    """A confirmed contract on a car of Stock's, a manual configuration's pipeline car included
    (KAN-144). Never a legacy sale: the old system invoiced it (ADR-050)."""

    return (
        (SalesContract.status == ContractStatus.CONFIRMED)
        & SalesContract.stock_item_id.is_not(None)
        & SalesContract.legacy_transaction_id.is_(None)
    )


def cost_following_clause(model: type[SalesOffer | SalesContract]) -> ColumnElement[bool]:
    """The deals whose margin follows the car's cost: every open deal, and a signed contract until
    its invoice is requested."""

    if model is SalesOffer:
        return open_deal_clause(model)
    not_requested = SalesContract.margin_fixed_at.is_(None) & SalesContract.invoice_requested_at.is_(None)
    return open_deal_clause(model) | (signed_contract_clause() & not_requested)


def _text(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def _apply_audited(
    db: Session,
    *,
    deal: PricedDeal,
    reason: str,
    actor_id: uuid.UUID | None = None,
    booked_until: dt.datetime | None = None,
) -> bool:
    before = {"costBasis": _text(deal.cost_basis), "margin": _text(deal.margin)}
    apply_margin(db, deal=deal, booked_until=booked_until)
    after = {"costBasis": _text(deal.cost_basis), "margin": _text(deal.margin)}
    if after == before:
        return False
    record_audit_event(
        db,
        entity_type="sales_contract" if isinstance(deal, SalesContract) else "sales_offer",
        entity_id=deal.id,
        tenant_id=deal.tenant_id,
        action="margin_refreshed",
        actor_id=actor_id,
        before=before,
        after=after,
        reason=reason,
    )
    db.flush()
    project(db, deal)
    return True


def refresh_deal_margin(db: Session, *, deal: PricedDeal, reason: str, actor_id: uuid.UUID | None = None) -> bool:
    """Re-reads the cost, recomputes the margin, audits the change and re-projects the deal's row.
    The caller holds the deal's row lock and commits. False when neither figure moved or the
    margin is fixed (nothing written)."""

    if isinstance(deal, SalesContract) and deal.margin_fixed_at is not None:
        return False
    return _apply_audited(db, deal=deal, reason=reason, actor_id=actor_id)


def refresh_deals_on_car(db: Session, *, tenant_id: uuid.UUID, stock_item_id: uuid.UUID, reason: str) -> int:
    """The consumers' write: every deal of the Betrieb that follows this car's cost. Locked before
    the cost is read, offers before contracts (`sales.md`), so two facts and a «Rechnung anfordern»
    running at once settle on the last cost: a contract fixed while this waited no longer matches.
    Flushes only; the consumer harness commits. Returns how many changed."""

    deals: list[PricedDeal] = []
    models: tuple[Any, ...] = (SalesOffer, SalesContract)
    for model in models:
        deals += db.scalars(
            select(model)
            .where(
                model.tenant_id == tenant_id, model.stock_item_id == stock_item_id, cost_following_clause(model)
            )
            .order_by(model.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
    return sum(refresh_deal_margin(db, deal=deal, reason=reason) for deal in deals)


def refresh_reopened_deal(db: Session, *, deal: PricedDeal, reason: str) -> None:
    """A reopened offer or contract missed the car's costs while it was closed. The caller holds its
    lock and commits."""

    if (
        deal.vehicle_source == "stock"
        and deal.stock_item_id is not None
        and deal.vehicle_snapshot_frozen_at is not None
    ):
        refresh_deal_margin(db, deal=deal, reason=reason)


def refresh_linked_contract(db: Session, *, contract: SalesContract, reason: str) -> None:
    """A manual configuration's contract just learnt its pipeline car (KAN-144), which may be bought
    already. The caller holds the contract's lock and commits."""

    if contract.status == ContractStatus.CONFIRMED and contract.legacy_transaction_id is None:
        refresh_deal_margin(db, deal=contract, reason=reason)


def refresh_freed_offer(db: Session, *, tenant_id: uuid.UUID, offer_id: uuid.UUID) -> None:
    """A signed contract was cancelled: its offer, which stood as signed, is open work again. In a
    transaction of its own after the cancellation's, so the offer's lock is never taken while the
    contract's is held (offer before contract, `sales.md`). Commits."""

    offer = db.scalar(
        select(SalesOffer)
        .where(SalesOffer.tenant_id == tenant_id, SalesOffer.id == offer_id, open_deal_clause(SalesOffer))
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if offer is not None:
        refresh_deal_margin(db, deal=offer, reason="sales.contract.cancelled")
    db.commit()


def fix_margin(db: Session, *, contract: SalesContract, at: dt.datetime, actor_id: uuid.UUID | None) -> None:
    """«Rechnung anfordern»: the cost as Stock has it now — also what no event has delivered yet —
    then the margin is fixed. In the request's transaction, under the contract's row lock. No gate
    (ADR-052: that one reads Sales' replica alone): a car Stock no longer has keeps the figure. One
    fixed since its signature stays as it is, its moment too."""

    if contract.margin_fixed_at is not None:
        return
    refresh_deal_margin(db, deal=contract, reason="sales.contract.invoice_requested", actor_id=actor_id)
    contract.margin_fixed_at = at


def fill_missing_margin(db: Session, *, contract: SalesContract, reason: str) -> bool:
    """The one-off fill of a signed contract that has no figure (`scripts/backfill_open_deal_margins.py`):
    the cost as it is now, or as it stood when the invoice was requested. A stored figure is never
    replaced. The caller holds the row lock and commits."""

    if contract.cost_basis is not None:
        return False
    return _apply_audited(db, deal=contract, reason=reason, booked_until=contract.invoice_requested_at)
