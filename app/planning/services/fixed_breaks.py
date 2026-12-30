"""Planning's own copy of the fixed breaks (`models/fixed_break.py`; ADR-522 (4)): what the consumer keeps of
`worktime.break.changed`, and which breaks hold on a day. No request of the planner calls worktime."""

import datetime as dt
import uuid
from collections.abc import Iterable
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.core.person_day import weekday_mask
from app.core.uuid7 import uuid7
from app.planning.models.fixed_break import FixedBreak


def apply_break(db: Session, *, dealership_id: uuid.UUID, payload: dict[str, Any]) -> bool:
    """Keeps the break as stated unless a newer version is held; whether it did. The same version is written again,
    so a restatement repairs a damaged copy. One statement, so two facts applied at once cannot leave the older
    one. Raises on a payload that is no break; the consumer's harness commits."""

    location_id = payload["locationId"]
    stated = {
        "source_version": payload["version"],
        "removed": payload["removed"],
        "name": payload["name"],
        "starts_at": dt.time.fromisoformat(payload["startsAt"]),
        "ends_at": dt.time.fromisoformat(payload["endsAt"]),
        "weekdays": weekday_mask(payload["weekdays"]),
        "location_id": uuid.UUID(location_id) if location_id is not None else None,
        "counts_as_working_time": payload["countsAsWorkingTime"],
        "applied_at": utcnow(),
    }
    insert = postgresql_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    statement = insert(FixedBreak).values(
        id=uuid7(), tenant_id=dealership_id, break_id=uuid.UUID(payload["breakId"]), **stated
    )
    applied = db.scalar(
        statement.on_conflict_do_update(
            index_elements=["tenant_id", "break_id"],
            set_={column: statement.excluded[column] for column in stated},
            where=FixedBreak.source_version <= statement.excluded.source_version,
        ).returning(FixedBreak.id)
    )
    return applied is not None


def breaks_of(db: Session, *, dealership_id: uuid.UUID) -> list[FixedBreak]:
    """Those the garage still has, by their start."""

    return list(
        db.scalars(
            select(FixedBreak)
            .where(FixedBreak.tenant_id == dealership_id, FixedBreak.removed.is_(False))
            .order_by(FixedBreak.starts_at, FixedBreak.break_id)
        )
    )


def breaks_on(breaks: Iterable[FixedBreak], *, location_id: uuid.UUID, day: dt.date) -> list[FixedBreak]:
    """Those that hold at the location on that weekday: its own and the ones of every location."""

    return [
        row for row in breaks if row.location_id in (None, location_id) and row.weekdays & 1 << day.weekday()
    ]
