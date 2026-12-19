"""KAN-1239 — a connection's copy of its Betrieb's name, and its nightly refresh.

`integration_connection.tenant_label` (with `tenant_label_refreshed_at`) is
rule 2's copy of the platform context's dealership legal name beside
`tenant_id`, written when the connection is created, so the platform grid's
«Betrieb» column sorts on the server. A Betrieb renamed in Dealer
Administration afterwards would otherwise sort and read under its old name.
This job re-reads the names through `app.platform.public` (no join into
platform's tables) and commits in this context alone (ADR-047), under the
rules of the other label refreshes (`.claude/rules/events-worker.md`), as
`location_labels.py` does: no `version` bump, a current label only
restamped, an id naming no Betrieb left alone (its stale stamp is what the
label-age alarm shows), batches read FOR NO KEY UPDATE SKIP LOCKED.

A refreshed copy is not a repair (.claude/rules/events.md).
"""

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.core.errors import NotFoundError
from app.integration.models.connection import IntegrationConnection
from app.platform.public import get_dealership_or_404

_BATCH = 500


def dealership_label_of(db: Session, dealership_id: uuid.UUID) -> str | None:
    """The Betrieb's legal name as platform hands it out; None when no
    Betrieb has that id (the label stays empty, never invented)."""

    try:
        return get_dealership_or_404(db, dealership_id).legal_name
    except NotFoundError:
        return None


def tenant_label_columns(db: Session, tenant_id: uuid.UUID | None) -> dict[str, Any]:
    """`tenant_label` and its stamp for a new connection: the Betrieb's name
    as of now, or both NULL (platform-scoped, or no such Betrieb)."""

    label = dealership_label_of(db, tenant_id) if tenant_id is not None else None
    return {"tenant_label": label, "tenant_label_refreshed_at": utcnow() if label is not None else None}


def _labels(db: Session, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    # A handful of Betriebe hold connections; one read each.
    labels: dict[uuid.UUID, str] = {}
    for dealership_id in ids:
        label = dealership_label_of(db, dealership_id)
        if label is not None:
            labels[dealership_id] = label
    return labels


def refresh_dealership_labels(db: Session) -> int:
    """Re-read the Betrieb name of every tenant-scoped connection; returns
    how many labels changed. Walks the table in id order, one commit per
    batch, each batch read FOR NO KEY UPDATE SKIP LOCKED: a row another
    writer holds is left for the next night, never waited for."""

    changed = 0
    last_id: uuid.UUID | None = None
    while True:
        stmt = (
            select(IntegrationConnection)
            .where(IntegrationConnection.tenant_id.is_not(None))
            .order_by(IntegrationConnection.id)
            .limit(_BATCH)
            .with_for_update(key_share=True, skip_locked=True)
        )
        if last_id is not None:
            stmt = stmt.where(IntegrationConnection.id > last_id)
        batch = list(db.scalars(stmt).all())
        if not batch:
            return changed
        last_id = batch[-1].id

        labels = _labels(db, {row.tenant_id for row in batch if row.tenant_id is not None})
        now = utcnow()
        stamp_only: list[uuid.UUID] = []
        for row in batch:
            current = labels.get(row.tenant_id) if row.tenant_id is not None else None
            if current is None:
                continue
            if current == row.tenant_label:
                stamp_only.append(row.id)
                continue
            row.tenant_label = current
            row.tenant_label_refreshed_at = now
            changed += 1
        db.flush()
        if stamp_only:
            db.execute(
                update(IntegrationConnection)
                .where(IntegrationConnection.id.in_(stamp_only))
                .values(tenant_label_refreshed_at=now, updated_at=IntegrationConnection.updated_at)
                .execution_options(synchronize_session=False)
            )
        db.commit()


def oldest_dealership_label_age_seconds(db: Session) -> float | None:
    """Age of the stalest Betrieb label on a connection — what the worker
    heartbeat records as `dms.label.age_seconds{label="integration.dealership"}`
    (CLAUDE.md rule 10). None when no connection has a stamp."""

    stamp = db.scalar(
        select(func.min(IntegrationConnection.tenant_label_refreshed_at)).where(
            IntegrationConnection.tenant_id.is_not(None), IntegrationConnection.tenant_label_refreshed_at.is_not(None)
        )
    )
    if stamp is None:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=dt.UTC)
    return (utcnow() - stamp).total_seconds()
