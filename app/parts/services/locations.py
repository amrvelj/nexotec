"""Parts' own row for a location of the Betrieb (KAN-963; ADR-267 (2)).

`parts_location` is the only Parts table holding platform's `Location.id`, with the name beside
it and the stamp (rule 2's three-column pattern, once). An article's shelf row and its prices
point at this row. It is made the first time an article keeps something for the location —
always under the Betrieb's master-data lock, which every article write holds, so two first
writes cannot both make it.

- **On write** (`ensure_location_row`): the name is read through `platform.public` and
  stamped. An id that names no location of this Betrieb is 422 `unknown_location` — another
  Betrieb's site is refused without confirming it exists (rule 7).
- **Nightly** (`refresh_location_labels`, the daily job `parts.location_labels`): a location
  renamed in Dealer Administration reaches Parts within a day. An id naming nothing or another
  Betrieb's location is left alone (its stale stamp is what the label-age alarm shows;
  reconciliation reports an id naming nothing); a deactivated location keeps its name. A
  refreshed copy is not a repair (`.claude/rules/events.md`).
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.core.errors import UnprocessableEntityError
from app.parts.models.article_location import PartsLocation
from app.parts.models.supplier import LABEL_LENGTH
from app.platform.public import get_location_labels

_BATCH = 500


def location_row(db: Session, *, dealership_id: uuid.UUID, location_id: uuid.UUID) -> PartsLocation | None:
    return db.scalar(
        select(PartsLocation).where(PartsLocation.tenant_id == dealership_id, PartsLocation.location_id == location_id)
    )


def check_location(db: Session, *, dealership_id: uuid.UUID, location_id: uuid.UUID, field: str) -> str:
    """The name of the Betrieb's location `location_id`; 422 `unknown_location` for an id that
    is not one of this Betrieb's — another's site is refused without confirming it exists."""

    current = get_location_labels(db, {location_id}).get(location_id)
    if current is None or current.dealership_id != dealership_id:
        raise UnprocessableEntityError(
            "The location is not one of this business's.",
            details={"reason": "unknown_location", "field": field, "locationId": str(location_id)},
        )
    return current.label[:LABEL_LENGTH]


def ensure_location_row(
    db: Session, *, dealership_id: uuid.UUID, location_id: uuid.UUID, actor_id: uuid.UUID | None, field: str
) -> PartsLocation:
    """The Betrieb's row for `location_id`, made now if Parts has none. The caller holds the
    Betrieb's master-data lock. A row that stands is not asked about again."""

    row = location_row(db, dealership_id=dealership_id, location_id=location_id)
    if row is not None:
        return row
    row = PartsLocation(
        tenant_id=dealership_id,
        location_id=location_id,
        location_label=check_location(db, dealership_id=dealership_id, location_id=location_id, field=field),
        location_label_refreshed_at=utcnow(),
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(row)
    db.flush()
    return row


@dataclass
class RefreshReport:
    changed: list[tuple[uuid.UUID, str, str]] = field(default_factory=list)
    restamped: int = 0
    # An id naming no location, or another Betrieb's: left alone.
    unresolved: list[tuple[uuid.UUID, uuid.UUID]] = field(default_factory=list)


def refresh_location_labels(db: Session, *, commit: Callable[[], None] | None = None) -> RefreshReport:
    """Re-read the name of every location row's location, in id order, one `commit()` per
    batch. Each batch is read FOR NO KEY UPDATE SKIP LOCKED: a row another writer holds is left
    for the next night."""

    finish = commit or db.commit
    report = RefreshReport()
    last_id: uuid.UUID | None = None
    while True:
        stmt = (
            select(PartsLocation)
            .order_by(PartsLocation.id)
            .limit(_BATCH)
            .with_for_update(key_share=True, skip_locked=True)
        )
        if last_id is not None:
            stmt = stmt.where(PartsLocation.id > last_id)
        batch = list(db.scalars(stmt).all())
        if not batch:
            return report
        last_id = batch[-1].id

        labels = get_location_labels(db, {row.location_id for row in batch})
        now = utcnow()
        stamp_only: list[uuid.UUID] = []
        for row in batch:
            current = labels.get(row.location_id)
            if current is None or current.dealership_id != row.tenant_id:
                report.unresolved.append((row.id, row.location_id))
                continue
            label = current.label[:LABEL_LENGTH]
            if label == row.location_label:
                stamp_only.append(row.id)
                continue
            report.changed.append((row.id, row.location_label, label))
            row.location_label = label
            row.location_label_refreshed_at = now
        db.flush()
        if stamp_only:
            db.execute(
                update(PartsLocation)
                .where(PartsLocation.id.in_(stamp_only))
                .values(location_label_refreshed_at=now, updated_at=PartsLocation.updated_at)
                .execution_options(synchronize_session=False)
            )
            report.restamped += len(stamp_only)
        finish()


def oldest_location_label_age_seconds(db: Session) -> float | None:
    """Age of the stalest location label — what the worker heartbeat records as
    `dms.label.age_seconds{label="parts.location"}` (rule 10). None without a row."""

    stamp = db.scalar(select(func.min(PartsLocation.location_label_refreshed_at)))
    if stamp is None:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=dt.UTC)
    return (utcnow() - stamp).total_seconds()
