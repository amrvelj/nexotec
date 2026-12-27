"""The handover trial's server side (KAN-1777, HO-14; ADR-408 (f)): takes a sample part by part and
keeps its hashes, per user, for seven days. Removed with the trial.

Staging runs no worker, so no daily job would remove a row there: every call removes what is past
its seven days, everyone's.
"""

import datetime as dt
import hashlib
import uuid
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.core.errors import ConflictError, NotFoundError, UnprocessableEntityError
from app.sales.models.handover_trial import SalesHandoverTrialSample
from app.sales.schemas.handover_trial import HandoverTrialPart, HandoverTrialReceipt

RETENTION = dt.timedelta(days=7)
MAX_SAMPLES_PER_USER = 20
MAX_PART_BYTES = 10 * 1024 * 1024


def _remove_expired(db: Session) -> None:
    db.execute(delete(SalesHandoverTrialSample).where(SalesHandoverTrialSample.created_at < utcnow() - RETENTION))


def _own(tenant_id: uuid.UUID, user_id: uuid.UUID):
    return (SalesHandoverTrialSample.tenant_id == tenant_id, SalesHandoverTrialSample.created_by == user_id)


def _own_sample(
    db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, sample_id: uuid.UUID
) -> SalesHandoverTrialSample | None:
    return db.scalar(
        select(SalesHandoverTrialSample)
        .where(SalesHandoverTrialSample.id == sample_id, *_own(tenant_id, user_id))
        .with_for_update()
    )


def _sample_count(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID) -> int:
    return db.scalar(select(func.count()).select_from(SalesHandoverTrialSample).where(*_own(tenant_id, user_id))) or 0


def _receipt(db: Session, sample: SalesHandoverTrialSample, user_id: uuid.UUID) -> HandoverTrialReceipt:
    lines = "\n".join(f"{part}:{sha256}" for part, sha256 in sorted(sample.parts.items()))
    return HandoverTrialReceipt(
        received_at=sample.received_at,
        part_count=len(sample.parts),
        hash=hashlib.sha256(lines.encode()).hexdigest(),
        sample_count=_sample_count(db, sample.tenant_id, user_id),
    )


def save_report(
    db: Session, *, tenant_id: uuid.UUID, user_id: uuid.UUID, sample_id: uuid.UUID, report: dict[str, Any]
) -> HandoverTrialReceipt:
    """Opens the sample, or replaces the report of one already there."""

    _remove_expired(db)
    sample = _own_sample(db, tenant_id, user_id, sample_id)
    if sample is None:
        if _sample_count(db, tenant_id, user_id) >= MAX_SAMPLES_PER_USER:
            raise ConflictError(f"At most {MAX_SAMPLES_PER_USER} samples are kept per user.")
        sample = SalesHandoverTrialSample(
            id=sample_id, tenant_id=tenant_id, created_by=user_id, updated_by=user_id, report=report, parts={}
        )
        try:
            with db.begin_nested():
                db.add(sample)
        except IntegrityError:
            # The id is taken, and not by the caller: it does not exist for them.
            raise NotFoundError("The sample was not found.") from None
    else:
        sample.report = report
    db.flush()
    receipt = _receipt(db, sample, user_id)
    db.commit()
    return receipt


def save_part(
    db: Session, *, tenant_id: uuid.UUID, user_id: uuid.UUID, sample_id: uuid.UUID, part: HandoverTrialPart, data: bytes
) -> HandoverTrialReceipt:
    """Keeps the hash of what arrived, computed here. The same bytes again change nothing."""

    if not 0 < len(data) <= MAX_PART_BYTES:
        raise UnprocessableEntityError("A part holds between 1 byte and 10 MB.")
    _remove_expired(db)
    sample = _own_sample(db, tenant_id, user_id, sample_id)
    if sample is None:
        raise NotFoundError("The sample was not found.")
    sha256 = hashlib.sha256(data).hexdigest()
    if sample.parts.get(part.value) != sha256:
        sample.parts = {**sample.parts, part.value: sha256}
        sample.received_at = utcnow()
    db.flush()
    receipt = _receipt(db, sample, user_id)
    db.commit()
    return receipt
