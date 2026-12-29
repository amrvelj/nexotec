"""The due dates' nightly label refresh (rule 2, rule 10; KAN-1529, AS11-01; ADR-516).

A due date's copy of its car's name — the plate first, then make and model (`car_names`, ADR-441) —
is re-read through Vehicle's `public` and refreshed in place, in id order, one commit per batch read
FOR NO KEY UPDATE SKIP LOCKED. A refresh moves no `version` (an open screen would refuse its next
save); a current name is only restamped; a car that names nothing, or a merged record, is left
alone and reported. `aftersales.due_date_labels` runs it nightly; the worker's gauge
`dms.label.age_seconds{label="aftersales.due_date"}` reads `oldest_due_date_label_age_seconds`.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.aftersales.models.due_date import VEHICLE_LABEL_LENGTH, ServiceDueDate
from app.aftersales.services.car_names import RecordedCar, names_of_recorded_cars
from app.core.base import utcnow
from app.vehicle.public import find_merged_vehicle_ids

_BATCH = 500


@dataclass
class DueDateLabelReport:
    # (due date id, old label, new label)
    changed: list[tuple[uuid.UUID, str, str]] = field(default_factory=list)
    unresolved: list[uuid.UUID] = field(default_factory=list)
    restamped: int = 0


def refresh_due_date_labels(db: Session, *, commit: Callable[[], None] | None = None) -> DueDateLabelReport:
    finish = commit or db.commit
    report = DueDateLabelReport()
    last_id: uuid.UUID | None = None
    while True:
        stmt = (
            select(ServiceDueDate)
            .order_by(ServiceDueDate.id)
            .limit(_BATCH)
            .with_for_update(key_share=True, skip_locked=True)
        )
        if last_id is not None:
            stmt = stmt.where(ServiceDueDate.id > last_id)
        batch = list(db.scalars(stmt))
        if not batch:
            return report
        last_id = batch[-1].id
        merged = find_merged_vehicle_ids(db, {due.vehicle_id for due in batch})
        cars = {due.id: RecordedCar(tenant_id=due.tenant_id, vehicle_id=due.vehicle_id) for due in batch}
        names = names_of_recorded_cars(db, [car for car in cars.values() if car.vehicle_id not in merged])
        now = utcnow()
        restamp: list[uuid.UUID] = []
        for due in batch:
            name = names.get(cars[due.id]) if due.vehicle_id not in merged else None
            if name is None:
                report.unresolved.append(due.id)
                continue
            label = name.label[:VEHICLE_LABEL_LENGTH]
            if label == due.vehicle_label:
                restamp.append(due.id)
                continue
            report.changed.append((due.id, due.vehicle_label, label))
            due.vehicle_label, due.vehicle_label_refreshed_at = label, now
        db.flush()
        if restamp:
            db.execute(
                update(ServiceDueDate)
                .where(ServiceDueDate.id.in_(restamp))
                .values(vehicle_label_refreshed_at=now, updated_at=ServiceDueDate.updated_at)
                .execution_options(synchronize_session=False)
            )
            report.restamped += len(restamp)
        finish()


def oldest_due_date_label_age_seconds(db: Session) -> float | None:
    """Age of the stalest car name on a due date; None when there is none."""

    stamp = db.scalar(select(func.min(ServiceDueDate.vehicle_label_refreshed_at)))
    if stamp is None:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=dt.UTC)
    return (utcnow() - stamp).total_seconds()
