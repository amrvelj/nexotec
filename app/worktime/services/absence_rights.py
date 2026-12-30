"""How somebody stands to the person of an absence, and what follows from it (FR-Z-16, FR-Z-19; KAN-1873).

`absences.py` refuses by these rules; `rights_on` says the same beforehand, so a screen offers what the
write accepts and repeats no rule. `tests/worktime/test_kan1873_absence_rights.py` holds the two together.
"""

import datetime as dt
import uuid
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.person_day import Period, days_of
from app.platform.public import list_superiors_of
from app.worktime.models.absence import AbsenceState
from app.worktime.services.absence_facts import LIVE_STATES


@dataclass(frozen=True)
class Actor:
    """Who acts, from the token."""

    user_id: uuid.UUID
    is_manager: bool


@dataclass(frozen=True)
class Standing:
    """How the actor stands to the person."""

    is_self: bool
    # A manager's own absence, and nobody stands above them.
    unled: bool = False

    @property
    def bound(self) -> bool:
        """Held to what a person may do with their own absence."""

        return self.is_self and not self.unled


def standing_of(db: Session, *, dealership_id: uuid.UUID, actor: Actor, user_id: uuid.UUID) -> Standing | None:
    """None: neither the person nor somebody who leads them."""

    is_self = actor.user_id == user_id
    if actor.is_manager and not is_self:
        return Standing(is_self=False)
    above = {user.id for user in list_superiors_of(db, dealership_id=dealership_id, user_id=user_id)}
    if is_self:
        return Standing(is_self=True, unled=actor.is_manager and not above)
    return Standing(is_self=False) if actor.user_id in above else None


def is_theirs_to_move(state: AbsenceState, *, needs_approval: bool, standing: Standing) -> bool:
    """Only a live absence moves; an approved one that needed approval, not by the person alone."""

    if state not in LIVE_STATES:
        return False
    return not (standing.bound and state is AbsenceState.APPROVED and needs_approval)


def past_days_of(period: Period, *, today: dt.date) -> list[dt.date]:
    return days_of(period, period.first_day, today - dt.timedelta(days=1))


@dataclass(frozen=True)
class Rights:
    """The acts open to a reader on one absence as it stands. All False: they only read it."""

    change: bool = False
    # A request taken back, or an approved absence cancelled.
    withdraw: bool = False
    # Of an approved absence that needs approval, by the person: another period; that it falls away.
    ask_change: bool = False
    ask_cancellation: bool = False
    withdraw_change: bool = False
    # Approve, or refuse with a reason: the absence; the change that was asked for.
    decide: bool = False
    decide_change: bool = False


def rights_on(
    *,
    state: AbsenceState,
    period: Period,
    needs_approval: bool,
    has_open_change: bool,
    standing: Standing,
    today: dt.date,
) -> Rights:
    """For somebody whose role writes absences at all; the caller has asked that."""

    if has_open_change:
        return Rights(withdraw_change=standing.is_self, decide_change=not standing.is_self)
    movable = is_theirs_to_move(state, needs_approval=needs_approval, standing=standing)
    # The person never takes a day away that is past.
    may_end = not (standing.bound and past_days_of(period, today=today))
    asks = state is AbsenceState.APPROVED and standing.bound and needs_approval
    requested = state is AbsenceState.REQUESTED
    return Rights(
        change=movable,
        withdraw=standing.is_self if requested else movable and may_end,
        ask_change=asks,
        ask_cancellation=asks and may_end,
        decide=requested and not standing.is_self,
    )
