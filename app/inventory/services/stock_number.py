"""Stock numbers (WP-7 PR-1; KAN-1335, ADR-443).

A stock number comes from the Betrieb's `stock_number` range in Platform
(ADR-109), handed out inside the transaction that writes the stock item
(`platform.public.allocate_number`): an item that is not written gives its
number back, and concurrent callers wait on the range's row lock.

The range continues each Betrieb's `S-` sequence. Until every environment runs
this code, the counter Stock numbered with before (`stock_number_sequence`) is
locked first, passed as `continue_after` and kept in step, so code from before
KAN-1335 takes the same row lock and numbers after the range, and the range
after it. Such code runs after a rollback, or in a worker that has not been
deployed yet: the pipeline's consumers number stock items too
(`services/pipeline.py`), and a worker is a service of its own, deployed on its
own (docker-compose; on Render not provisioned, KAN-234). The web service never
runs old and new side by side: it has a disk, so Render stops the old instance
before the new one starts (`render.yaml`, KAN-402). Lock order
everywhere: Stock's counter row, then Platform's range row.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.inventory.models.stock_item import StockNumberSequence
from app.platform.public import NumberRangeDocumentType, allocate_number


def _locked_counter(db: Session, tenant_id: uuid.UUID) -> StockNumberSequence:
    row = db.get(StockNumberSequence, tenant_id, with_for_update=True)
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
                db.add(StockNumberSequence(tenant_id=tenant_id, next_value=1))
        except IntegrityError:
            pass  # the concurrent caller's row now exists; re-read it below
        row = db.get(StockNumberSequence, tenant_id, with_for_update=True)
        assert row is not None, "StockNumberSequence row missing after its first-use INSERT or the concurrent winner's"
    return row


def allocate_stock_number(db: Session, tenant_id: uuid.UUID) -> str:
    """The Betrieb's next stock number, inside the caller's transaction."""

    counter = _locked_counter(db, tenant_id)
    allocated = allocate_number(
        db,
        dealership_id=tenant_id,
        document_type=NumberRangeDocumentType.STOCK_NUMBER,
        continue_after=counter.next_value - 1,
    )
    counter.next_value = max(counter.next_value, allocated.counter + 1)  # a yearly restart never lowers it
    db.flush()
    return allocated.number


def last_stock_counters(db: Session) -> dict[uuid.UUID, int]:
    """The last stock number counter each Betrieb's own sequence handed out —
    what `scripts/continue_contract_and_stock_number_ranges.py` hands to
    Platform. A SELECT only."""

    rows = db.execute(
        select(StockNumberSequence.tenant_id, StockNumberSequence.next_value).where(StockNumberSequence.next_value > 1)
    ).all()
    return {tenant_id: next_value - 1 for tenant_id, next_value in rows}
