"""The marketplace feed's time window (KAN-1032, ADR-307).

AutoScout24 takes a full delivery, so a published car's change sends the
channel's whole feed (KAN-957, ADR-297). The change consumers no longer send
it themselves: `record_change` notes in `inventory_marketplace_feed_due` that
the (Betrieb, channel) feed is due, and `send_due` — a pass of the worker's
loop — sends each due feed once (staging's drain, `flush=True`, sends every
recorded feed at once, window or not):

- due 30 s after the latest change (`QUIET`), never later than 5 min after
  the first change the row holds (`CAP`);
- a row is claimed for `CLAIM` before the delivery and the claim committed,
  so a second worker skips it and a change committed meanwhile is recorded
  on the row (its `changes` counter moves); after the delivery the row is
  deleted only when the counter has not moved, else it waits for its next
  window;
- a delivery the connection refuses (`assemble_and_transmit` re-raises it,
  having marked the rows FAILED) puts the row back with a backoff of 30 s
  doubling to 1 h; a refusal that is the data's (validation) or a missing
  connection is the feed's own outcome, recorded on the listings, and ends the
  row as a delivery does;
- inventory's reconciliation reports a row overdue by more than `OVERDUE`
  (the worker is down or the channel keeps refusing — rule 10).

The unpublish and publish consumers still send at once (KAN-735, KAN-27).
"""

import datetime as dt
import logging
import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session, sessionmaker

from app.core.base import utcnow
from app.core.uuid7 import uuid7
from app.inventory.models.marketplace_feed_due import MarketplaceFeedDue
from app.inventory.models.stock_item_publishing import MarketplaceChannel
from app.inventory.services import marketplace_transmission

logger = logging.getLogger(__name__)

QUIET = dt.timedelta(seconds=30)
CAP = dt.timedelta(minutes=5)
CLAIM = dt.timedelta(minutes=10)
BACKOFF_FIRST = dt.timedelta(seconds=30)
BACKOFF_MAX = dt.timedelta(hours=1)
OVERDUE = dt.timedelta(minutes=15)
# A refused delivery is logged as a warning; this many in a row as an error (Sentry).
ERROR_AFTER_ATTEMPTS = 5
# Rows one pass sends at most, so a pass never holds the worker's loop for long.
PASS_LIMIT = 20


def _window_end(*, first_change_at: dt.datetime, last_change_at: dt.datetime) -> dt.datetime:
    return min(last_change_at + QUIET, first_change_at + CAP)


def backoff(attempts: int) -> dt.timedelta:
    """30 s after the first refusal, doubling, at most 1 h."""

    return min(BACKOFF_FIRST * (2 ** max(attempts - 1, 0)), BACKOFF_MAX)


def record_change(db: Session, *, tenant_id: uuid.UUID, channel: MarketplaceChannel, occurred_at: dt.datetime) -> None:
    """The (Betrieb, channel) feed is due because of a change at `occurred_at`.
    Commit-free: the consumer harness commits it with the processed-event row,
    so a redelivered fact records nothing twice. The row is created with an
    `INSERT … ON CONFLICT DO NOTHING` and then locked, so two consumers of one
    Betrieb serialise on it instead of one failing on the unique constraint."""

    insert = postgresql_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    now = utcnow()
    # The row can be deleted (a pass's `_finish`) between the conflicting insert and the lock: the
    # select then finds nothing, and the insert is tried again — never a failure for the harness
    # to retry. A few rounds are enough: a deleted row is not deleted again before a new insert lands.
    row: MarketplaceFeedDue | None = None
    for _ in range(3):
        inserted = db.execute(
            insert(MarketplaceFeedDue)
            .values(
                id=uuid7(),
                tenant_id=tenant_id,
                channel=channel,
                first_change_at=occurred_at,
                last_change_at=occurred_at,
                due_at=_window_end(first_change_at=occurred_at, last_change_at=occurred_at),
                changes=1,
                attempts=0,
                created_at=now,
                updated_at=now,
            )
            .on_conflict_do_nothing(index_elements=["tenant_id", "channel"])
            .returning(MarketplaceFeedDue.id)
        ).scalar_one_or_none()
        if inserted is not None:
            return
        row = db.scalars(
            select(MarketplaceFeedDue)
            .where(MarketplaceFeedDue.tenant_id == tenant_id, MarketplaceFeedDue.channel == channel)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).one_or_none()
        if row is not None:
            break
    if row is None:
        raise RuntimeError(f"marketplace_feed_due for {tenant_id}/{channel.value} kept vanishing")
    row.first_change_at = min(row.first_change_at, occurred_at)
    row.last_change_at = max(row.last_change_at, occurred_at)
    window = _window_end(first_change_at=row.first_change_at, last_change_at=row.last_change_at)
    # A row backing off from a refused delivery keeps its later time: a change
    # does not make a failing connection be tried again sooner.
    row.due_at = max(window, row.due_at) if row.attempts > 0 else window
    row.changes += 1
    row.updated_at = now


_Claim = tuple[uuid.UUID, uuid.UUID, MarketplaceChannel, int]


def _claim(db: Session, *, now: dt.datetime, skip: set[uuid.UUID], flush: bool) -> _Claim | None:
    query = (
        select(MarketplaceFeedDue)
        .where((MarketplaceFeedDue.claimed_until.is_(None)) | (MarketplaceFeedDue.claimed_until <= now))
        .order_by(MarketplaceFeedDue.due_at, MarketplaceFeedDue.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if not flush:
        query = query.where(MarketplaceFeedDue.due_at <= now)
    if skip:
        query = query.where(MarketplaceFeedDue.id.not_in(skip))
    row = db.scalars(query).one_or_none()
    if row is None:
        db.rollback()
        return None
    claimed = (row.id, row.tenant_id, row.channel, row.changes)
    row.claimed_until = now + CLAIM
    row.updated_at = utcnow()
    db.commit()
    return claimed


def _finish(db: Session, *, row_id: uuid.UUID, changes_at_claim: int, sent_at: dt.datetime) -> None:
    """After a delivery (or the feed's own refusal): the row goes, unless a
    change was recorded while the feed was being sent — that change may not be
    in the feed, so the row stays and waits for its window."""

    row = db.scalars(
        select(MarketplaceFeedDue)
        .where(MarketplaceFeedDue.id == row_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one_or_none()
    if row is None:
        db.rollback()
        return
    if row.changes == changes_at_claim:
        db.delete(row)
    else:
        row.claimed_until = None
        row.attempts = 0
        row.last_error = None
        # The changes still to send happened after the feed was assembled (or at
        # most at the same moment): the cap counts from then.
        row.first_change_at = min(max(row.first_change_at, sent_at), row.last_change_at)
        row.due_at = _window_end(first_change_at=row.first_change_at, last_change_at=row.last_change_at)
        row.updated_at = utcnow()
    db.commit()


def _refused(db: Session, *, row_id: uuid.UUID, error: str, now: dt.datetime) -> int:
    row = db.scalars(
        select(MarketplaceFeedDue)
        .where(MarketplaceFeedDue.id == row_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one_or_none()
    if row is None:
        db.rollback()
        return 0
    row.attempts += 1
    row.last_error = error[:2000]
    row.claimed_until = None
    row.due_at = now + backoff(row.attempts)
    row.updated_at = utcnow()
    attempts = row.attempts
    db.commit()
    return attempts


def send_due(
    session_factory: sessionmaker[Session], *, now: dt.datetime | None = None, flush: bool = False
) -> int:
    """Send every feed whose window has ended, each once; returns how many were
    attempted. Each row in sessions of its own: the claim, the delivery
    (`assemble_and_transmit` commits its own marks), then the end of the row.
    `flush`: every recorded feed not claimed by another worker, window or backoff
    not awaited — staging's drain, which delivers everything once and stops."""

    attempted = 0
    seen: set[uuid.UUID] = set()
    while attempted < PASS_LIMIT:
        at = now or utcnow()
        db = session_factory()
        try:
            claimed = _claim(db, now=at, skip=seen, flush=flush)
            if claimed is None:
                return attempted
            row_id, tenant_id, channel, changes_at_claim = claimed
            seen.add(row_id)
            attempted += 1
            sent_at = utcnow()
            try:
                marketplace_transmission.assemble_and_transmit(db, tenant_id=tenant_id, channel=channel)
            except marketplace_transmission.DELIVERY_REFUSED_ERRORS as exc:  # try again later
                db.rollback()
                attempts = _refused(db, row_id=row_id, error=f"{type(exc).__name__}: {exc}", now=now or utcnow())
                log = logger.error if attempts >= ERROR_AFTER_ATTEMPTS else logger.warning
                log(
                    "marketplace feed refused, retried later",
                    extra={"tenantId": str(tenant_id), "channel": channel.value, "attempts": attempts},
                )
                continue
            _finish(db, row_id=row_id, changes_at_claim=changes_at_claim, sent_at=sent_at)
        finally:
            db.close()
    return attempted
