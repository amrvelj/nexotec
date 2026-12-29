"""KAN-1873: what the read offers (`may`) is what the write accepts, for every state and everybody who opens
the absence. Each act is tried for real and rolled back."""

import datetime as dt

import pytest

from app.core.errors import AppError
from app.worktime.models.absence import WorktimeAbsence
from app.worktime.services import absences
from app.worktime.services.absence_periods import PeriodEntry
from app.worktime.services.absence_reads import absence_views
from app.worktime.services.absences import AbsenceEntry
from tests.worktime_absence_support import FRI, THU, TODAY, YESTERDAY

TOMORROW = TODAY + dt.timedelta(days=1)


def _later(row) -> PeriodEntry:
    return PeriodEntry(row.first_day, row.last_day + dt.timedelta(days=1))


# What `may` names -> the write, as the screen would send it.
ACTS = {
    "change": lambda row: (absences.change, {"entry": AbsenceEntry(row.category_id, _later(row), "neu")}),
    "withdraw": lambda row: (absences.withdraw, {}),
    "ask_change": lambda row: (absences.ask_change, {"entry": _later(row)}),
    "ask_cancellation": lambda row: (absences.ask_change, {"entry": None}),
    "withdraw_change": lambda row: (absences.withdraw_change, {}),
    "decide": lambda row: (absences.approve, {}),
    "decide_change": lambda row: (absences.decide_change, {"approve": True}),
}


def _asked_change(g, row):
    return g.act(absences.ask_change, g.marco, row, entry=PeriodEntry(FRI, FRI))


STATES = {
    "requested": lambda g: g.enter(g.marco),
    "approved": lambda g: g.enter(g.sandra, of=g.marco),
    "reported": lambda g: g.enter(g.marco, "sickness"),
    "refused": lambda g: g.act(absences.refuse, g.sandra, g.enter(g.marco), refusal_reason="Nein"),
    "withdrawn": lambda g: g.act(absences.withdraw, g.marco, g.enter(g.marco)),
    "change asked": lambda g: _asked_change(g, g.enter(g.sandra, of=g.marco)),
    "approved, begun": lambda g: g.enter(g.sandra, first=YESTERDAY, last=TOMORROW, of=g.marco),
    "ill, begun": lambda g: g.enter(g.sandra, "sickness", YESTERDAY, TOMORROW, of=g.marco),
    "a manager's own": lambda g: g.enter(g.boss, first=YESTERDAY, last=TOMORROW),
    "a manager's own request": lambda g: g.enter(g.boss, "holidays", THU),
}


def _offered(g, actor, absence_id) -> set[str]:
    row = g.db.get(WorktimeAbsence, absence_id)
    [view] = absence_views(
        g.db, dealership_id=g.id, user_id=row.user_id, rows=[row], actor=actor, today=absences.today()
    )
    return {name for name in ACTS if getattr(view.may, name)}


def _accepted(g, actor, absence_id) -> set[str]:
    done = set()
    for name, act in ACTS.items():
        row = g.db.get(WorktimeAbsence, absence_id)
        call, fields = act(row)
        try:
            call(g.db, dealership_id=g.id, actor=actor, absence_id=row.id, expected_version=row.version, **fields)
        except AppError:
            pass
        else:
            done.add(name)
        g.db.rollback()
        g.db.expire_all()
    return done


@pytest.mark.parametrize("state", STATES)
def test_what_is_offered_is_what_is_accepted(garage, state):
    row = STATES[state](garage)
    absence_id, whose = row.id, row.user_id
    actors = {"boss": garage.boss}
    if whose == garage.marco.user_id:
        actors |= {"marco": garage.marco, "sandra": garage.sandra}
    offered = {name: _offered(garage, actor, absence_id) for name, actor in actors.items()}
    assert offered == {name: _accepted(garage, actor, absence_id) for name, actor in actors.items()}
    if state in ("refused", "withdrawn"):
        assert not any(offered.values())
    else:
        assert any(offered.values())


def test_the_acts_named(garage):
    """The table a reader can check against the PRD (FR-Z-19)."""

    def seen(state):
        row = STATES[state](garage)
        found = _offered(garage, garage.marco, row.id), _offered(garage, garage.sandra, row.id)
        garage.act(absences.withdraw, garage.marco if state == "requested" else garage.sandra, row)
        return found

    assert seen("requested") == ({"change", "withdraw"}, {"change", "decide"})
    assert seen("approved") == ({"ask_change", "ask_cancellation"}, {"change", "withdraw"})
    assert seen("reported") == ({"change", "withdraw"}, {"change", "withdraw"})
    # Days that are past stay: he asks for a shorter one, not that it falls away.
    assert seen("approved, begun") == ({"ask_change"}, {"change", "withdraw"})
