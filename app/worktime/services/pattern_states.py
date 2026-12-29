"""Every person's working patterns as the fact states them, for a consumer's nightly comparison of
its copy with the owner (rule 10). A read."""

import datetime as dt
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.worktime.models.person import WorktimePerson
from app.worktime.services.pattern_facts import patterns_payload
from app.worktime.services.rows import stored_patterns

_BATCH = 500


@dataclass(frozen=True)
class PatternState:
    tenant_id: uuid.UUID
    user_id: uuid.UUID
    version: int
    # As in `worktime.pattern.changed`.
    patterns: list[dict[str, Any]]
    # Not before the person's last write, whose fact may still be on its way.
    changed_at: dt.datetime


def pattern_states(db: Session) -> list[PatternState]:
    """In every Betrieb. The patterns are read before their person's row, so a write in between
    shows as a fresh `changed_at`, never as a state that was never stated."""

    states: list[PatternState] = []
    last_id: uuid.UUID | None = None
    while True:
        batch = select(WorktimePerson.id).order_by(WorktimePerson.id).limit(_BATCH)
        if last_id is not None:
            batch = batch.where(WorktimePerson.id > last_id)
        ids = list(db.scalars(batch))
        if not ids:
            return states
        last_id = ids[-1]
        patterns = stored_patterns(db, ids)
        people = db.execute(
            select(
                WorktimePerson.id,
                WorktimePerson.tenant_id,
                WorktimePerson.user_id,
                WorktimePerson.version,
                WorktimePerson.updated_at,
            ).where(WorktimePerson.id.in_(ids))
        )
        states += [
            PatternState(tenant_id, user_id, version, patterns_payload(patterns[person_id]), changed_at)
            for person_id, tenant_id, user_id, version, changed_at in people
        ]
