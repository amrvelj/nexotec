"""The nightly refresh of what work needs (KAN-1389, AS6-01; rule 2, rule 10; ADR-517).

A package, a kind of work and a job name Planning's list entries by the three-column pattern
(`models/work_needs.py`): a technician type and a workplace type on the owner's row, each
qualification on a row of its own. Each copy of a name is re-read through `planning.public` and
refreshed in place under the shared label rules (`events-worker.md`): no version moves, a current
name is only restamped, and so is an id naming nothing: an entry the Betrieb deleted (Planning's
lists are hard-deleted when no resource uses them, and Planning cannot see Aftersales' copies). Its
copy keeps the last name, as ADR-517 says, reconciliation reports the orphan every night, and the
age gauge is not held up by a delete the Betrieb was allowed to make (the run's confirming review,
F1). Batches `FOR NO KEY UPDATE SKIP LOCKED`. It runs with
`aftersales.package_labels`; the gauge `dms.label.age_seconds{label="aftersales.package"}` takes
the oldest of these stamps too.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.aftersales.models.service_order import ServiceOrderJob
from app.aftersales.models.service_package import ServicePackage
from app.aftersales.models.work_needs import (
    NEED_LABEL_LENGTH,
    ServiceOrderJobQualification,
    ServicePackageQualification,
    ServiceWorkKind,
    ServiceWorkKindQualification,
)
from app.core.base import utcnow
from app.planning.public import PlannerList, list_entries_of

if TYPE_CHECKING:
    from app.aftersales.services.package_labels import PackageLabelReport

_BATCH = 500


@dataclass(frozen=True)
class _Copy:
    """One copied name: the table, its id, its label and its stamp column."""

    model: Any
    kind: PlannerList
    id_column: str
    label_column: str
    stamp_column: str


def _owner(model: Any, kind: PlannerList, prefix: str) -> _Copy:
    return _Copy(model, kind, f"{prefix}_id", f"{prefix}_label", f"{prefix}_label_refreshed_at")


COPIES: tuple[_Copy, ...] = tuple(
    copy
    for model in (ServicePackage, ServiceWorkKind, ServiceOrderJob)
    for copy in (
        _owner(model, PlannerList.TECHNICIAN_TYPE, "technician_type"),
        _owner(model, PlannerList.WORKPLACE_TYPE, "workplace_type"),
    )
) + tuple(
    _owner(model, PlannerList.QUALIFICATION, "qualification")
    for model in (ServicePackageQualification, ServiceWorkKindQualification, ServiceOrderJobQualification)
)


def refresh_need_labels(db: Session, report: PackageLabelReport, finish: Callable[[], None]) -> None:
    """Every copy of a planner list entry's name, into `report`; `finish` commits each batch."""

    for copy in COPIES:
        _refresh(db, copy, report, finish)


def _refresh(db: Session, copy: _Copy, report: PackageLabelReport, finish: Callable[[], None]) -> None:
    model = copy.model
    id_column = getattr(model, copy.id_column)
    last_id: uuid.UUID | None = None
    while True:
        stmt = (
            select(model)
            .where(id_column.is_not(None))
            .order_by(model.id)
            .limit(_BATCH)
            .with_for_update(key_share=True, skip_locked=True)
        )
        if last_id is not None:
            stmt = stmt.where(model.id > last_id)
        batch = list(db.scalars(stmt))
        if not batch:
            return
        last_id = batch[-1].id
        now = utcnow()
        by_tenant: dict[uuid.UUID, set[uuid.UUID]] = {}
        for row in batch:
            by_tenant.setdefault(row.tenant_id, set()).add(getattr(row, copy.id_column))
        names = {
            tenant_id: list_entries_of(db, copy.kind, dealership_id=tenant_id, ids=ids)
            for tenant_id, ids in by_tenant.items()
        }
        restamp: list[uuid.UUID] = []
        for row in batch:
            entry = names[row.tenant_id].get(getattr(row, copy.id_column))
            if entry is None:
                # Deleted in Planning: the last name stays, the copy counts as read (module docstring).
                report.unresolved.append(row.id)
                restamp.append(row.id)
                continue
            current = entry.name[:NEED_LABEL_LENGTH]
            if current == getattr(row, copy.label_column):
                restamp.append(row.id)
                continue
            report.changed.append((row.id, getattr(row, copy.label_column), current))
            setattr(row, copy.label_column, current)
            setattr(row, copy.stamp_column, now)
        db.flush()
        if restamp:
            db.execute(
                update(model)
                .where(model.id.in_(restamp))
                .values({copy.stamp_column: now, "updated_at": model.updated_at})
                .execution_options(synchronize_session=False)
            )
            report.restamped += len(restamp)
        finish()


def oldest_need_label_stamp(db: Session) -> dt.datetime | None:
    stamps = [
        db.scalar(select(func.min(getattr(copy.model, copy.stamp_column))).where(
            getattr(copy.model, copy.id_column).is_not(None)))
        for copy in COPIES
    ]
    present = [stamp if stamp.tzinfo is not None else stamp.replace(tzinfo=dt.UTC)
               for stamp in stamps if stamp is not None]
    return min(present) if present else None
