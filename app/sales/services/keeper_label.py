"""The name of «Halter, falls abweichend» beside its contact id (KAN-1378, HO-04; rule 2's copy):
the nightly refresh and the age the sync alarm reads. `contact_label.py` runs both with Sales' other
contact labels, under its rules (one commit per batch, held rows skipped, no version moved).

The keeper is no part of what the buyer signed, so its name follows the contact on every contract,
signed or not. A contact id that names no contact or a merged one is left untouched: the merge
consumer moves it (`contact_merge.py`), and the stale stamp is what the alarm then shows.
"""

import datetime as dt
import uuid

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.contact.public import get_contact_sales_labels
from app.core.base import utcnow
from app.sales.models.contract_registration import SalesContractRegistration

_BATCH = 500


def refresh_keeper_labels(db: Session) -> int:
    """How many keepers were renamed."""

    changed = 0
    last_id: uuid.UUID | None = None
    while True:
        stmt = (
            select(SalesContractRegistration)
            .where(SalesContractRegistration.keeper_contact_id.is_not(None))
            .order_by(SalesContractRegistration.id)
            .limit(_BATCH)
            .with_for_update(key_share=True, skip_locked=True)
        )
        if last_id is not None:
            stmt = stmt.where(SalesContractRegistration.id > last_id)
        batch = list(db.scalars(stmt).all())
        if not batch:
            return changed
        last_id = batch[-1].id
        labels = get_contact_sales_labels(db, {r.keeper_contact_id for r in batch if r.keeper_contact_id is not None})
        now = utcnow()
        stamp_only: list[uuid.UUID] = []
        for row in batch:
            current = labels.get(row.keeper_contact_id) if row.keeper_contact_id is not None else None
            if current is None or current.merged:
                continue
            if current.label == row.keeper_label:
                stamp_only.append(row.id)
                continue
            row.keeper_label = current.label
            row.keeper_label_refreshed_at = now
            changed += 1
        db.flush()
        if stamp_only:
            db.execute(
                update(SalesContractRegistration)
                .where(SalesContractRegistration.id.in_(stamp_only))
                .values(keeper_label_refreshed_at=now, updated_at=SalesContractRegistration.updated_at)
                .execution_options(synchronize_session=False)
            )
        db.commit()


def oldest_keeper_stamp(db: Session) -> dt.datetime | None:
    return db.scalar(
        select(func.min(SalesContractRegistration.keeper_label_refreshed_at)).where(
            SalesContractRegistration.keeper_contact_id.is_not(None)
        )
    )
