"""The overview grid's own read service (WP-8 PR-1) — GET /v1/sales/deals,
"Offerten & Verträge" in the reference prototype. One shared STATUS column
spans both an offer's vocabulary (draft/open/cancelled) and a contract's
(pending/confirmed/cancelled/invoiced), which is exactly why `sales_deal`
stores status as a plain string rather than either entity's own enum type.
"""

import datetime as dt
import uuid
from collections.abc import Mapping

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.list_query import ListQuery, run_list_query
from app.core.updated_since import updated_since_clause
from app.sales.models.contract import ContractStatus, SalesContract
from app.sales.models.deal import SalesDeal

# An offer that's never been opened for real work — nothing a seller has
# started, nothing worth a row in the overview. ContractStatus has no
# equivalent "draft" value (a contract starts at PENDING, which DOES show
# — an aborted-mid-flow or not-yet-confirmed contract is real, in-progress
# work, unlike a bare draft offer). Never filtered out of the underlying
# sales_deal table itself — upsert_deal_projection still writes the row,
# so the "one row per lineage" identity survives the draft->open (or
# draft offer -> confirmed contract) transition; only this read excludes it.
_EXCLUDED_STATUS = "draft"
_EXCLUDED_ENTITY_TYPE = "offer"


def list_deals(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    q: str | None,
    entity_type: str | None,
    query: ListQuery,
    owner_user_id: uuid.UUID | None = None,
    unassigned: bool = False,
    vehicle_changed: bool | None = None,
    handovers: bool = False,
    updated_since: dt.datetime | None = None,
    draft_by_number: bool = False,
    cancelled_contracts: Mapping[uuid.UUID, str] | None = None,
) -> tuple[list[SalesDeal], str | None, int, bool]:
    """`owner_user_id` narrows to one seller's deals; `unassigned` to the
    queue FR-A-37 names — OPEN deals (an open offer, a pending contract) with
    no responsible seller, e.g. a leaver's handed to nobody (KAN-200). Drafts
    stay hidden here as everywhere on this grid (Anto, 2026-10-20): an
    unassigned draft is reached from its contact's tab. Both together is an
    empty page, not an error. `vehicle_changed` (KAN-553): true keeps the
    deals flagged «Fahrzeug im Lager geändert» or «Fahrzeug nicht mehr im Lager»
    (KAN-926), false the others. `handovers` (KAN-1375, H-11):
    the view «Übergaben», the signed contracts (confirmed or invoiced) — until HO-07 records a
    handover, every signed contract is one not handed over yet.

    The search `q` looks in the number, the number of the offer a contract was made from, the buyer
    and the car (KAN-1332, FR-UI-08). `draft_by_number` is the global search's (ADR-445): a
    draft whose whole number is `q` is listed too. The grid never asks for it."""

    listed = ~and_(SalesDeal.entity_type == _EXCLUDED_ENTITY_TYPE, SalesDeal.status == _EXCLUDED_STATUS)
    q = (q or "").strip()
    if draft_by_number and q:
        listed = or_(listed, func.lower(SalesDeal.number) == q.lower())
    stmt = select(SalesDeal).where(listed)
    if q:
        # `%` and `_` typed into the search are letters, not wildcards.
        stmt = stmt.where(
            or_(
                SalesDeal.number.icontains(q, autoescape=True),
                SalesDeal.offer_number.icontains(q, autoescape=True),
                SalesDeal.contact_label.icontains(q, autoescape=True),
                SalesDeal.vehicle_label.icontains(q, autoescape=True),
                # KAN-1788: and the rows `offers_of_a_cancelled_contract` names.
                *([SalesDeal.id.in_(cancelled_contracts)] if cancelled_contracts else []),
            )
        )
    if entity_type is not None:
        stmt = stmt.where(SalesDeal.entity_type == entity_type)
    if owner_user_id is not None:
        stmt = stmt.where(SalesDeal.owner_user_id == owner_user_id)
    # KAN-1054 (FR-S-18): the incremental-sync filter.
    if updated_since is not None:
        stmt = stmt.where(updated_since_clause(SalesDeal.updated_at, updated_since))
    if vehicle_changed is not None:
        told = or_(SalesDeal.vehicle_changed_at.is_not(None), SalesDeal.vehicle_removed_from_stock_at.is_not(None))
        stmt = stmt.where(told if vehicle_changed else ~told)
    if handovers:
        stmt = stmt.where(SalesDeal.entity_type == "contract", SalesDeal.status.in_(("confirmed", "invoiced")))
    if unassigned:
        # FR-A-37's queue: OPEN records nobody is responsible for — an open
        # offer or a pending contract. A signed, invoiced or cancelled deal
        # without an owner (a legacy sale, a long-gone creator) is history.
        stmt = stmt.where(
            SalesDeal.owner_user_id.is_(None),
            or_(
                and_(SalesDeal.entity_type == "offer", SalesDeal.status == "open"),
                and_(SalesDeal.entity_type == "contract", SalesDeal.status == "pending"),
            ),
        )

    # KAN-461 PR-4c: the grid's filters and sort (`deal_grid.DEAL_COLUMNS`) on top, ANDed with the
    # chips, the search and the sync filter above.
    return run_list_query(
        db,
        stmt,
        model=SalesDeal,
        scope=[SalesDeal.tenant_id == tenant_id],
        query=query,
        count_threshold=get_settings().count_exact_threshold,
    )


def offers_of_a_cancelled_contract(db: Session, *, tenant_id: uuid.UUID, number: str | None) -> dict[uuid.UUID, str]:
    """KAN-1788 (Anto, 2026-12-27): the offer whose cancelled contract has this whole number, in any
    letter case, with that number as it is written. Cancelling hands the deal's row back to the offer
    (`deal_projection.py`) and the row drops the number, so the search asks the contracts for it; the
    offer's id is the row's."""

    number = (number or "").strip()
    # Every contract number holds a figure (its range's counter): a name asks nothing.
    if not any(character.isdigit() for character in number):
        return {}
    found = db.execute(
        select(SalesContract.offer_id, SalesContract.contract_number).where(
            SalesContract.tenant_id == tenant_id,
            SalesContract.status == ContractStatus.CANCELLED,
            func.lower(SalesContract.contract_number) == number.lower(),
        )
    )
    return {offer_id: contract_number for offer_id, contract_number in found if offer_id is not None}


def found_by_cancelled_contract(deal: SalesDeal, *, q: str | None, cancelled_contracts: Mapping[uuid.UUID, str]) -> str | None:
    """The cancelled contract's number when it alone is why `q` lists this row; `None` when the row
    answers `q` itself (a Betrieb may number its offers and its contracts alike)."""

    number = cancelled_contracts.get(deal.id)
    if number is None:
        return None
    typed = (q or "").strip().lower()
    own = (deal.number, deal.offer_number, deal.contact_label, deal.vehicle_label)
    return None if any(typed in (text or "").lower() for text in own) else number
