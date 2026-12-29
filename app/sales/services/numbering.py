"""Offer and contract numbers (WP-8 PR-1; KAN-207, KAN-540, KAN-1335).

Both come from the Betrieb's own number ranges in Platform (ADR-109), handed
out inside the caller's transaction (`platform.public.allocate_number`): a
rolled back offer or contract gives its number back, and concurrent callers
wait on the range's row lock.

An offer takes its number once, when its draft ends (`take_offer_number`;
KAN-1695, ADR-507): at «Offerte generieren», or when a contract is made
straight from the draft. A draft has none, so one nobody finished uses none up.

Offers draw from the `offer` range alone since KAN-540 (ADR-159). Contracts
switched with KAN-1335 (ADR-443): the `sales_contract` range continues
each Betrieb's sequence, and until every environment runs this code the
counter Sales numbered contracts with before (`sales_number_sequence`, series
`contract`) is locked first, passed as `continue_after` and kept in step, so
code from before KAN-1335 that runs again after a rollback takes the same row
lock and numbers after the range, and the range after it. Old and new code do
not run side by side within a deploy: the web service has a disk, so Render
stops the old instance before the new one starts (`render.yaml`, KAN-402).
Lock order everywhere: Sales' counter row, then Platform's range row.

This module is not the WP-9 numbering kernel (ADR-032, `.claude/rules/finance.md`):
the gapless legal numbers are the invoice's, drawn from Platform's ranges; never grow
this counter into that kernel.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.platform.public import NumberRangeDocumentType, allocate_number
from app.sales.models.deal import SalesNumberSequence
from app.sales.models.offer import SalesOffer

_CONTRACT_SERIES = "contract"


def _locked_counter(db: Session, *, tenant_id: uuid.UUID, series: str) -> SalesNumberSequence:
    key = (tenant_id, series)
    row = db.get(SalesNumberSequence, key, with_for_update=True)
    if row is None:
        # First use of this key. A concurrent first caller can insert the same
        # row: its commit turns our INSERT into a UniqueViolation (KAN-70). The
        # savepoint keeps the caller's transaction alive through that, and the
        # locked re-read below then waits for and takes the winner's row.
        # Flush the caller's own pending rows first, so that the except below
        # can only ever see this counter row's INSERT.
        db.flush()
        try:
            with db.begin_nested():
                db.add(SalesNumberSequence(tenant_id=tenant_id, series=series, next_value=1))
        except IntegrityError:
            pass  # the concurrent caller's row now exists; re-read it below
        row = db.get(SalesNumberSequence, key, with_for_update=True)
        assert row is not None, "SalesNumberSequence row missing after its first-use INSERT or the concurrent winner's"
    return row


def allocate_offer_number(db: Session, tenant_id: uuid.UUID) -> str:
    """From the Betrieb's `offer` range in Platform (KAN-207, ADR-109), inside
    the caller's transaction."""

    return allocate_number(db, dealership_id=tenant_id, document_type=NumberRangeDocumentType.OFFER).number


def take_offer_number(db: Session, offer: SalesOffer) -> str:
    """The offer's number, taken now if it has none — in the transaction that ends its draft
    (KAN-1695). The caller holds the offer's row lock and has read the row under it, so of two
    callers the second finds the number the first took."""

    if offer.offer_number is None:
        offer.offer_number = allocate_offer_number(db, offer.tenant_id)
    return offer.offer_number


def allocate_contract_number(db: Session, tenant_id: uuid.UUID) -> str:
    """From the Betrieb's `sales_contract` range in Platform, continuing after
    Sales' own counter while that is kept (ADR-443; the module docstring)."""

    counter = _locked_counter(db, tenant_id=tenant_id, series=_CONTRACT_SERIES)
    allocated = allocate_number(
        db,
        dealership_id=tenant_id,
        document_type=NumberRangeDocumentType.SALES_CONTRACT,
        continue_after=counter.next_value - 1,
    )
    counter.next_value = max(counter.next_value, allocated.counter + 1)  # a yearly restart never lowers it
    db.flush()
    return allocated.number


def last_contract_counters(db: Session) -> dict[uuid.UUID, int]:
    """The last contract counter each Betrieb's own sequence handed out — what
    `scripts/continue_contract_and_stock_number_ranges.py` hands to Platform.
    A SELECT only."""

    rows = db.execute(
        select(SalesNumberSequence.tenant_id, SalesNumberSequence.next_value).where(
            SalesNumberSequence.series == _CONTRACT_SERIES, SalesNumberSequence.next_value > 1
        )
    ).all()
    return {tenant_id: next_value - 1 for tenant_id, next_value in rows}
