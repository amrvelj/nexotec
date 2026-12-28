"""Offer and contract versions (FR-S-13; KAN-928 PR-3).

`record_offer_version` / `record_contract_version` add one immutable row to
the caller's transaction — the caller commits it with the document it
generated, or with the signed contract, so a version never exists without
what it records (and the other way round). Nothing here commits.

What a version holds is read from the deal row as it stands at that moment:
the frozen `vehicle_snapshot`, the pricing build-up (every figure the deal
carries, cost and margin included: ADR-049 gives the whole Betrieb full
commercial visibility, and the technician reads no Sales route at all) and
the trade-in.
"""

from __future__ import annotations

import copy
import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.platform.public import get_user_display_labels
from app.sales.models.contract import SalesContract
from app.sales.models.offer import SalesOffer
from app.sales.models.version import SalesContractVersion, SalesOfferVersion, VersionKind

# The pricing build-up, in the order the History compares it.
PRICING_FIELDS = (
    "base_price",
    "options_total",
    "list_price",
    "accessories_total",
    "total_before_discount",
    "discount_type",
    "discount_value",
    "discount_amount",
    "gross_price",
    "trade_in_value",
    "payable",
    "cost_basis",
    "margin",
    "leasing_down_payment",
    "leasing_term_months",
    "leasing_km_per_year",
    # KAN-1376: a contract's deposit; null on an offer's version, which has none.
    "deposit_amount",
    "deposit_due_date",
)
TRADE_IN_FIELDS = (
    "trade_in_label",
    "trade_in_vin",
    "trade_in_first_registration",
    "trade_in_mileage",
    "trade_in_valuation_id",
    "trade_in_value",
    "trade_in_purchase_price",
)


def _plain(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, dt.date):
        return value.isoformat()
    return value


def _camel(name: str) -> str:
    head, *rest = name.split("_")
    return head + "".join(part.title() for part in rest)


def pricing_block(deal: SalesOffer | SalesContract) -> dict[str, Any]:
    return {_camel(name): _plain(getattr(deal, name, None)) for name in PRICING_FIELDS}


def trade_in_block(deal: SalesOffer | SalesContract) -> dict[str, Any] | None:
    block = {_camel(name.removeprefix("trade_in_")): _plain(getattr(deal, name, None)) for name in TRADE_IN_FIELDS}
    return block if any(value is not None for value in block.values()) else None


def actor_label(db: Session, actor_id: uuid.UUID | None) -> str | None:
    """The actor's «First Last» through platform's door, as it stands now; None for a system
    write or an id naming nobody."""

    if actor_id is None:
        return None
    found = get_user_display_labels(db, [actor_id]).get(actor_id)
    return found.label if found is not None else None


def record_offer_version(
    db: Session, *, offer: SalesOffer, actor_id: uuid.UUID | None, document_id: uuid.UUID
) -> SalesOfferVersion:
    """The offer's next version, for the document just generated (in the caller's transaction)."""

    number = (
        db.scalar(select(func.max(SalesOfferVersion.version_number)).where(SalesOfferVersion.offer_id == offer.id)) or 0
    ) + 1
    version = SalesOfferVersion(
        tenant_id=offer.tenant_id,
        offer_id=offer.id,
        version_number=number,
        kind=VersionKind.GENERATED,
        document_id=document_id,
        vehicle_snapshot=copy.deepcopy(offer.vehicle_snapshot),
        pricing=pricing_block(offer),
        trade_in=trade_in_block(offer),
        created_by=actor_id,
        created_by_label=actor_label(db, actor_id),
    )
    db.add(version)
    return version


def record_contract_version(
    db: Session,
    *,
    contract: SalesContract,
    actor_id: uuid.UUID | None,
    kind: VersionKind,
    document_id: uuid.UUID | None = None,
    terms: dict[str, Any] | None = None,
    buyer_address: list[str] | None = None,
) -> SalesContractVersion:
    """The contract's next version: for a generated document, or its final one at signing.
    `terms` are the legal texts it printed or was signed with (`contract_terms.py`);
    `buyer_address` the lines under the buyer's name on the signed paper (KAN-1623)."""

    number = (
        db.scalar(
            select(func.max(SalesContractVersion.version_number)).where(SalesContractVersion.contract_id == contract.id)
        )
        or 0
    ) + 1
    version = SalesContractVersion(
        tenant_id=contract.tenant_id,
        contract_id=contract.id,
        version_number=number,
        kind=kind,
        document_id=document_id,
        vehicle_snapshot=copy.deepcopy(contract.vehicle_snapshot),
        pricing=pricing_block(contract),
        trade_in=trade_in_block(contract),
        terms=copy.deepcopy(terms),
        buyer_address=list(buyer_address) if buyer_address is not None else None,
        created_by=actor_id,
        created_by_label=actor_label(db, actor_id),
    )
    db.add(version)
    return version


def list_offer_versions(db: Session, *, tenant_id: uuid.UUID, offer_id: uuid.UUID) -> list[SalesOfferVersion]:
    return list(
        db.scalars(
            select(SalesOfferVersion)
            .where(SalesOfferVersion.tenant_id == tenant_id, SalesOfferVersion.offer_id == offer_id)
            .order_by(SalesOfferVersion.version_number.desc())
        ).all()
    )


def list_contract_versions(db: Session, *, tenant_id: uuid.UUID, contract_id: uuid.UUID) -> list[SalesContractVersion]:
    return list(
        db.scalars(
            select(SalesContractVersion)
            .where(SalesContractVersion.tenant_id == tenant_id, SalesContractVersion.contract_id == contract_id)
            .order_by(SalesContractVersion.version_number.desc())
        ).all()
    )
