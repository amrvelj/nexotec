"""KAN-1033 — the nightly refresh of a valuation's copy of its configuration's label.

`valuation.configuration_label` (with `configuration_label_refreshed_at`, beside
`configuration_id`) is rule 2's three-column copy of the vehicle context's
configuration label, written once when the valuation is created
(services/valuation.py). Nothing refreshed it, so a label the vehicle context
later corrected — KAN-1028's «Volkswagen Golf Golf GTI» → «Volkswagen Golf GTI» —
stayed on the Valuations grid for as long as the valuation lives.

Decided (technical, KAN-1033): the copy is a **label**, refreshed nightly like
Stock's (`inventory.configuration_labels`, KAN-534), not a frozen record. The
appraisal's own car is the valuation's make, model, trim, VIN, first
registration and mileage columns (ADR-066); this job never touches those, nor
the provider quote's label (`valuation_provider_quote`, kept as fetched: no read
model shows it), nor Sales' frozen copies (ADR-041).

The labels are re-read through `app.vehicle.public` (no join into the vehicle
context's tables), each only in the valuation's own Betrieb (ADR-029:
valuations are tenant-private), and committed per batch in this context alone
(ADR-047). A refreshed copy is not a repair (.claude/rules/events.md).
"""

import datetime as dt
import uuid

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.valuation.models.valuation import Valuation
from app.vehicle.public import get_configuration_labels

_BATCH = 500


def refresh_configuration_labels(db: Session) -> int:
    """Re-read the label of every valuation's configuration; returns how many
    valuations' labels changed. Walks the valuations in id order, one commit
    per batch, each batch read FOR NO KEY UPDATE SKIP LOCKED: a valuation
    another writer holds is left for the next night, never waited for.

    A changed label is written through the ORM (updated_at moves); `version`
    is not bumped — the label is a copy no client writes. A current label is
    only restamped, with updated_at held. A configuration id that names
    nothing, or a configuration of another Betrieb, is left untouched; its
    stale stamp is what the sync-age gauge then shows.
    """

    changed = 0
    last_id: uuid.UUID | None = None
    while True:
        stmt = (
            select(Valuation)
            .where(Valuation.configuration_id.is_not(None))
            .order_by(Valuation.id)
            .limit(_BATCH)
            .with_for_update(key_share=True, skip_locked=True)
        )
        if last_id is not None:
            stmt = stmt.where(Valuation.id > last_id)
        batch = list(db.scalars(stmt).all())
        if not batch:
            return changed
        last_id = batch[-1].id

        labels = get_configuration_labels(
            db, {row.configuration_id: row.tenant_id for row in batch if row.configuration_id is not None}
        )
        now = utcnow()
        stamp_only: list[uuid.UUID] = []
        for row in batch:
            current = labels.get(row.configuration_id) if row.configuration_id is not None else None
            if current is None or current.tenant_id != row.tenant_id:
                continue
            if current.label == row.configuration_label:
                stamp_only.append(row.id)
                continue
            row.configuration_label = current.label
            row.configuration_label_refreshed_at = now
            changed += 1
        db.flush()
        if stamp_only:
            db.execute(
                update(Valuation)
                .where(Valuation.id.in_(stamp_only))
                .values(configuration_label_refreshed_at=now, updated_at=Valuation.updated_at)
                .execution_options(synchronize_session=False)
            )
        db.commit()


def oldest_configuration_label_age_seconds(db: Session) -> float | None:
    """Age of the stalest configuration label on a valuation — what the worker
    heartbeat records as `dms.label.age_seconds{label="valuation.configuration"}`
    (CLAUDE.md rule 10). None when no valuation has a configuration with a stamp."""

    stamp = db.scalar(
        select(func.min(Valuation.configuration_label_refreshed_at)).where(
            Valuation.configuration_id.is_not(None), Valuation.configuration_label_refreshed_at.is_not(None)
        )
    )
    if stamp is None:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=dt.UTC)
    return (utcnow() - stamp).total_seconds()
