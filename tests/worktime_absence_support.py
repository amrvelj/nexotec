"""KAN-1873 test support: a Betrieb whose people ask for absences and decide on them, through the services."""

import datetime as dt

import pytest
from sqlalchemy import select

from app.core.errors import AppError
from app.core.outbox_model import OutboxMessage
from app.worktime.models.absence import WorktimeAbsence, WorktimeAbsenceHistory
from app.worktime.models.category import WorktimeAbsenceCategory
from app.worktime.services import absences
from app.worktime.services.absence_periods import PeriodEntry
from app.worktime.services.absences import AbsenceEntry, Actor
from app.worktime.services.starting_set import ensure_starting_set
from tests.worktime_support import Betrieb

TODAY = dt.date(2027, 4, 20)
YESTERDAY = TODAY - dt.timedelta(days=1)
THU, FRI = dt.date(2027, 5, 6), dt.date(2027, 5, 7)


class Garage(Betrieb):
    """Marco, Sandra his superior, Beat a colleague, and the manager."""

    def __init__(self, client, db):
        super().__init__(client, db)
        sandra = self.employee("Sandra", "Meier")
        self.sandra = Actor(sandra, is_manager=False)
        self.marco = Actor(self.employee("Marco", "Rossi", lineManagerUserId=str(sandra)), is_manager=False)
        self.beat = Actor(self.employee("Beat", "Keller"), is_manager=False)
        self.boss = Actor(self.boss_id, is_manager=True)
        ensure_starting_set(db, dealership_id=self.id)
        db.commit()
        self.kinds = {
            row.seed_code: row.id
            for row in db.scalars(select(WorktimeAbsenceCategory).where(WorktimeAbsenceCategory.tenant_id == self.id))
        }

    def entry(self, kind="holidays", first=THU, last=None, note=None, **period) -> AbsenceEntry:
        return AbsenceEntry(self.kinds[kind], PeriodEntry(first, last or first, **period), note)

    def enter(self, actor, kind="holidays", first=THU, last=None, *, of=None, **fields) -> WorktimeAbsence:
        row = absences.enter(
            self.db, dealership_id=self.id, actor=actor, user_id=(of or actor).user_id,
            entry=self.entry(kind, first, last, **fields),
        )
        self.db.commit()
        return row

    def act(self, action, actor, row, *, version=None, **fields) -> WorktimeAbsence:
        found = action(
            self.db, dealership_id=self.id, actor=actor, absence_id=row.id,
            expected_version=row.version if version is None else version, **fields,
        )
        self.db.commit()
        return found

    def refused_by(self, reason, call, *args, **kw) -> dict:
        """The whole write is refused and leaves nothing."""

        before = self.traces()
        with pytest.raises(AppError) as refusal:
            call(*args, **kw)
        self.db.rollback()
        assert self.traces() == before
        details = {"status": refusal.value.status_code, **(refusal.value.details or {})}
        assert details.get("reason") == reason
        return details

    def traces(self):
        return (len(self.facts()), len(self.audits("worktime_absence")), len(self.history()))

    def facts(self) -> list[OutboxMessage]:
        return list(
            self.db.scalars(
                select(OutboxMessage)
                .where(OutboxMessage.tenant_id == self.id, OutboxMessage.event_type.like("worktime.absence.%"))
                .order_by(OutboxMessage.id)
            )
        )

    def history(self) -> list[WorktimeAbsenceHistory]:
        return list(
            self.db.scalars(
                select(WorktimeAbsenceHistory)
                .where(WorktimeAbsenceHistory.tenant_id == self.id)
                .order_by(WorktimeAbsenceHistory.id)
            )
        )

    def stated(self) -> list[tuple[str, str, str, int]]:
        return [
            (fact.event_type.rsplit(".", 1)[1], fact.payload["occasion"], fact.payload["state"], fact.payload["version"])
            for fact in self.facts()
        ]
