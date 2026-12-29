"""A person's absences (FR-Z-15, FR-Z-16, FR-Z-19; KAN-1873): enter, change, withdraw, approve, refuse, and
the change of an approved one that waits for a decision.

Who may do what, judged here for every write:

- The person enters their own from today on: a request, or «Bewilligt» at once when the category needs
  no approval. They change and take back a request. An approved one they change or cancel themselves only
  when its category needs no approval (else they ask for it), never a day that is past, and never the
  category, for that would get round the approval.
- Who leads the person, that is the superior, for want of one any manager, and beside a superior every
  manager (`platform.public.list_superiors_of`): enters for them, also backwards, approved at once;
  changes, cancels, approves, and refuses with a reason.
- Nobody decides on their own request. A manager nobody stands above enters their own as approved, and
  backwards too: there is nobody who could do it for them.
- What the person may not do with an approved absence they ask for: another period, or that it falls away.
  The absence stands as it is until who leads them decides; the person may take the change back. One at a
  time, and until it is decided nobody changes or cancels the absence past it.

Two live absences never take the same time, except a single one over a weekly series, which it takes the
place of on that day.

Every write takes the Betrieb's lock, is made against the absence's version, and leaves its history, an
audit row and its fact in the same transaction. The audit row does not name the category, the note or the
reason: the log is read by more people than an absence is. The caller checks that the actor works in the
Betrieb and is no Nexotec account, and commits.
"""

import datetime as dt
import uuid
from collections.abc import Collection
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.base import utcnow
from app.core.concurrency import check_version
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, UnprocessableEntityError
from app.core.person_day import Period, days_of, periods_overlap
from app.core.relative_dates import today_in_session_zone
from app.platform.public import get_user_display_labels, list_superiors_of
from app.worktime.models.absence import (
    AbsenceOccasion,
    AbsenceState,
    WorktimeAbsence,
    WorktimeAbsenceChange,
    WorktimeAbsenceHistory,
)
from app.worktime.models.category import WorktimeAbsenceCategory
from app.worktime.models.person import LABEL_LENGTH
from app.worktime.services.absence_facts import LIVE_STATES, publish_absence
from app.worktime.services.absence_periods import (
    PeriodEntry,
    asked_period_of,
    checked_period,
    period_of,
    stated_period,
    store_period,
)
from app.worktime.services.locks import lock_settings
from app.worktime.services.person_hours import person_hours
from app.worktime.services.platform_refs import person_label_for

ENTITY_TYPE = "worktime_absence"


@dataclass(frozen=True)
class Actor:
    """Who acts, from the token."""

    user_id: uuid.UUID
    is_manager: bool


@dataclass(frozen=True)
class AbsenceEntry:
    """What is entered: the whole absence."""

    category_id: uuid.UUID
    period: PeriodEntry
    note: str | None = None


@dataclass(frozen=True)
class _Standing:
    """How the actor stands to the person."""

    is_self: bool
    # A manager's own absence, and nobody stands above them.
    unled: bool = False

    @property
    def bound(self) -> bool:
        """Held to what a person may do with their own absence."""

        return self.is_self and not self.unled


def today() -> dt.date:
    return today_in_session_zone()[0]


def _standing(db: Session, *, dealership_id: uuid.UUID, actor: Actor, user_id: uuid.UUID) -> _Standing | None:
    """None: neither the person nor somebody who leads them."""

    is_self = actor.user_id == user_id
    if actor.is_manager and not is_self:
        return _Standing(is_self=False)
    above = {user.id for user in list_superiors_of(db, dealership_id=dealership_id, user_id=user_id)}
    if is_self:
        return _Standing(is_self=True, unled=actor.is_manager and not above)
    return _Standing(is_self=False) if actor.user_id in above else None


# --- what is refused -----------------------------------------------------------------------


def _not_open() -> ConflictError:
    return ConflictError("The absence is not open for this.", details={"reason": "worktime_absence_not_open"})


def _in_the_past(day: dt.date) -> UnprocessableEntityError:
    return UnprocessableEntityError(
        "A day that is past is entered or changed by the person's superior.",
        details={"reason": "worktime_absence_in_the_past", "day": day.isoformat()},
    )


def _the_persons_own_act() -> ForbiddenError:
    return ForbiddenError(
        "Only the person does this; who leads them changes the absence, approves or refuses.",
        details={"reason": "worktime_absence_only_the_person"},
    )


def _refuse_ending_the_past(period: Period) -> None:
    past = days_of(period, period.first_day, today() - dt.timedelta(days=1))
    if past:
        raise _in_the_past(past[0])


def _refuse_moving_the_past(before: Period, after: Period) -> None:
    yesterday = today() - dt.timedelta(days=1)
    old, new = (days_of(period, period.first_day, yesterday) for period in (before, after))
    same_part = (before.part, before.starts_at, before.ends_at) == (after.part, after.starts_at, after.ends_at)
    if old != new or (old and not same_part):
        raise _in_the_past(min(set(old) ^ set(new), default=(old or [yesterday])[0]))


def _refuse_overlap(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    user_id: uuid.UUID,
    period: Period,
    category: WorktimeAbsenceCategory,
    standing: _Standing,
    other_than: uuid.UUID | None = None,
) -> None:
    stmt = (
        select(WorktimeAbsence, WorktimeAbsenceCategory.takes_holiday_days)
        .join(WorktimeAbsenceCategory, WorktimeAbsenceCategory.id == WorktimeAbsence.category_id)
        .where(
            WorktimeAbsence.tenant_id == dealership_id,
            WorktimeAbsence.user_id == user_id,
            WorktimeAbsence.state.in_(LIVE_STATES),
            WorktimeAbsence.first_day <= period.last_day,
            WorktimeAbsence.last_day >= period.first_day,
            (
                WorktimeAbsence.weekdays.is_(None)
                if period.weekdays is None
                else WorktimeAbsence.weekdays.is_not(None)
            ),
        )
        .order_by(WorktimeAbsence.first_day, WorktimeAbsence.id)
    )
    if other_than is not None:
        stmt = stmt.where(WorktimeAbsence.id != other_than)
    others = db.execute(stmt).all()
    if not others:
        return
    hours = person_hours(db, dealership_id=dealership_id, user_id=user_id)
    for other, takes_holiday_days in others:
        if periods_overlap(period, period_of(other), hours.intervals_on) is None:
            continue
        dates = {"firstDay": other.first_day.isoformat(), "lastDay": other.last_day.isoformat()}
        reported_ill = standing.bound and not category.needs_approval
        if reported_ill and takes_holiday_days and other.state is AbsenceState.APPROVED:
            raise ConflictError(
                "Inside approved holidays the superior shortens them and enters this absence.",
                details={"reason": "worktime_absence_inside_holidays", **dates},
            )
        raise ConflictError(
            "The person is away then already.", details={"reason": "worktime_absence_overlaps", **dates}
        )


# --- reading what a write needs ------------------------------------------------------------


def _category_on_offer(db: Session, *, dealership_id: uuid.UUID, category_id: uuid.UUID) -> WorktimeAbsenceCategory:
    category = db.scalar(
        select(WorktimeAbsenceCategory)
        .where(WorktimeAbsenceCategory.id == category_id, WorktimeAbsenceCategory.tenant_id == dealership_id)
        .execution_options(populate_existing=True)
    )
    if category is None or not category.is_active:
        raise UnprocessableEntityError(
            "This absence category is not offered.", details={"reason": "worktime_category_inactive"}
        )
    return category


def _open_absence(
    db: Session, *, dealership_id: uuid.UUID, actor: Actor, absence_id: uuid.UUID
) -> tuple[WorktimeAbsence, WorktimeAbsenceCategory, _Standing]:
    """The absence, locked, its category, and how the actor stands to the person. 404 for who may not open
    it: that it exists is told to nobody else."""

    lock_settings(db, dealership_id)
    row = db.scalar(
        select(WorktimeAbsence)
        .where(WorktimeAbsence.id == absence_id, WorktimeAbsence.tenant_id == dealership_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    standing = (
        _standing(db, dealership_id=dealership_id, actor=actor, user_id=row.user_id) if row is not None else None
    )
    if row is None or standing is None:
        raise NotFoundError("The absence was not found.")
    category = db.scalars(
        select(WorktimeAbsenceCategory)
        .where(WorktimeAbsenceCategory.id == row.category_id)
        .execution_options(populate_existing=True)
    ).one()
    return row, category, standing


def open_changes_of(db: Session, absence_ids: Collection[uuid.UUID]) -> dict[uuid.UUID, WorktimeAbsenceChange]:
    """The change that waits for a decision, by its absence. For absences the caller has read in its
    own Betrieb."""

    if not absence_ids:
        return {}
    rows = db.scalars(
        select(WorktimeAbsenceChange)
        .where(
            WorktimeAbsenceChange.absence_id.in_(absence_ids),
            WorktimeAbsenceChange.state == AbsenceState.REQUESTED,
        )
        .execution_options(populate_existing=True)
    )
    return {row.absence_id: row for row in rows}


def _refuse_beside_an_open_change(db: Session, row: WorktimeAbsence) -> None:
    if open_changes_of(db, [row.id]):
        raise ConflictError(
            "A change of this absence waits for a decision.", details={"reason": "worktime_change_already_asked"}
        )


# --- writing -------------------------------------------------------------------------------


def _name_of(db: Session, user_id: uuid.UUID) -> str:
    found = get_user_display_labels(db, {user_id}).get(user_id)
    if found is None:
        raise RuntimeError(f"User {user_id} acts and does not exist.")
    return found.label[:LABEL_LENGTH]


def _audited(row: WorktimeAbsence) -> dict[str, Any]:
    return {"userId": str(row.user_id), "state": row.state.value, "period": stated_period(period_of(row))}


def _asked(change: WorktimeAbsenceChange) -> dict[str, Any]:
    period = asked_period_of(change)
    return {
        "state": change.state.value,
        "cancels": change.cancels,
        "period": stated_period(period) if period is not None else None,
    }


def _written(
    db: Session,
    row: WorktimeAbsence,
    category: WorktimeAbsenceCategory,
    occasion: AbsenceOccasion,
    *,
    actor: Actor,
    actor_name: str,
    at: dt.datetime,
    before: dict[str, Any] | None = None,
    category_changed: bool = False,
    note_changed: bool = False,
    asked: WorktimeAbsenceChange | None = None,
) -> None:
    """What every write ends with: the history, the audit row and the fact. `asked`: the change the
    write is about."""

    row.updated_by = actor.user_id
    db.flush()
    details: dict[str, Any] = {
        "category": category.name,
        "state": row.state.value,
        "period": stated_period(period_of(row)),
    }
    if note_changed:
        details["noteChanged"] = True
    if asked is not None:
        details["change"] = _asked(asked)
    refusal_reason = asked.refusal_reason if asked is not None else row.refusal_reason
    if refusal_reason is not None:
        details["refusalReason"] = refusal_reason
    db.add(
        WorktimeAbsenceHistory(
            tenant_id=row.tenant_id,
            absence_id=row.id,
            occasion=occasion,
            happened_at=at,
            actor_id=actor.user_id,
            actor_name=actor_name,
            details=details,
        )
    )
    after = _audited(row)
    if category_changed:
        after["categoryChanged"] = True
    if note_changed:
        after["noteChanged"] = True
    if asked is not None:
        after["change"] = _asked(asked)
    record_audit_event(
        db,
        entity_type=ENTITY_TYPE,
        entity_id=row.id,
        tenant_id=row.tenant_id,
        action=occasion.value,
        actor_id=actor.user_id,
        before=before,
        after=after,
    )
    publish_absence(db, row, category, occasion)


def _note(entry: AbsenceEntry) -> str | None:
    return (entry.note or "").strip() or None


def enter(
    db: Session, *, dealership_id: uuid.UUID, actor: Actor, user_id: uuid.UUID, entry: AbsenceEntry
) -> WorktimeAbsence:
    """«Absenz beantragen» and «Krank melden» by the person, «Absenz erfassen» by who leads them."""

    period = checked_period(entry.period)
    standing = _standing(db, dealership_id=dealership_id, actor=actor, user_id=user_id)
    if standing is None:
        raise ForbiddenError(
            "Absences are entered by the person, their superior or a manager.",
            details={"reason": "worktime_absence_not_your_team"},
        )
    label = person_label_for(db, dealership_id=dealership_id, user_id=user_id)
    if standing.bound and period.first_day < today():
        raise _in_the_past(period.first_day)

    lock_settings(db, dealership_id)
    category = _category_on_offer(db, dealership_id=dealership_id, category_id=entry.category_id)
    _refuse_overlap(
        db, dealership_id=dealership_id, user_id=user_id, period=period, category=category, standing=standing
    )
    if not standing.bound:
        occasion = AbsenceOccasion.ENTERED
    elif category.needs_approval:
        occasion = AbsenceOccasion.REQUESTED
    else:
        occasion = AbsenceOccasion.REPORTED
    now, name = utcnow(), _name_of(db, actor.user_id)
    row = WorktimeAbsence(
        tenant_id=dealership_id,
        user_id=user_id,
        user_label=label,
        user_label_refreshed_at=now,
        category_id=category.id,
        state=AbsenceState.REQUESTED if occasion is AbsenceOccasion.REQUESTED else AbsenceState.APPROVED,
        note=_note(entry),
        entered_by=actor.user_id,
        entered_by_name=name,
        entered_at=now,
        created_by=actor.user_id,
    )
    store_period(row, period)
    # Who enters it for somebody decides with that. So does a manager nobody stands above, on their own
    # that needs approval: whoever reads it sees that they approved it themselves.
    if occasion is AbsenceOccasion.ENTERED and (not standing.is_self or category.needs_approval):
        row.decided_by, row.decided_by_name, row.decided_at = actor.user_id, name, now
    db.add(row)
    _written(db, row, category, occasion, actor=actor, actor_name=name, at=now)
    return row


def _refuse_unless_theirs_to_move(
    row: WorktimeAbsence, category: WorktimeAbsenceCategory, standing: _Standing
) -> None:
    """Only a live absence moves; an approved one that needed approval, not by the person alone."""

    if row.state not in LIVE_STATES:
        raise _not_open()
    if standing.bound and row.state is AbsenceState.APPROVED and category.needs_approval:
        raise _not_open()


def change(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    actor: Actor,
    absence_id: uuid.UUID,
    expected_version: int,
    entry: AbsenceEntry,
) -> WorktimeAbsence:
    """Replaces the absence as a whole and leaves its state; one that says what is stored writes nothing."""

    period = checked_period(entry.period)
    row, category, standing = _open_absence(db, dealership_id=dealership_id, actor=actor, absence_id=absence_id)
    check_version(row.version, expected_version, entity_name="Absence")
    _refuse_unless_theirs_to_move(row, category, standing)
    _refuse_beside_an_open_change(db, row)
    old_period, before = period_of(row), _audited(row)
    category_changed, note_changed = entry.category_id != row.category_id, _note(entry) != row.note
    if (period, category_changed, note_changed) == (old_period, False, False):
        return row
    if category_changed:
        if standing.bound:
            raise UnprocessableEntityError(
                "The person cancels the absence and enters the other one anew.",
                details={"reason": "worktime_absence_category_fixed"},
            )
        category = _category_on_offer(db, dealership_id=dealership_id, category_id=entry.category_id)
    if standing.bound:
        _refuse_moving_the_past(old_period, period)
    _refuse_overlap(
        db,
        dealership_id=dealership_id,
        user_id=row.user_id,
        period=period,
        category=category,
        standing=standing,
        other_than=row.id,
    )
    row.category_id = category.id
    row.note = _note(entry)
    store_period(row, period)
    row.version += 1
    _written(
        db,
        row,
        category,
        AbsenceOccasion.CHANGED,
        actor=actor,
        actor_name=_name_of(db, actor.user_id),
        at=utcnow(),
        before=before,
        category_changed=category_changed,
        note_changed=note_changed,
    )
    return row


def withdraw(
    db: Session, *, dealership_id: uuid.UUID, actor: Actor, absence_id: uuid.UUID, expected_version: int
) -> WorktimeAbsence:
    """The person takes a request back; an approved absence is cancelled."""

    row, category, standing = _open_absence(db, dealership_id=dealership_id, actor=actor, absence_id=absence_id)
    check_version(row.version, expected_version, entity_name="Absence")
    _refuse_unless_theirs_to_move(row, category, standing)
    _refuse_beside_an_open_change(db, row)
    if row.state is AbsenceState.REQUESTED:
        if not standing.is_self:
            raise _the_persons_own_act()
        occasion = AbsenceOccasion.WITHDRAWN
    else:
        occasion = AbsenceOccasion.CANCELLED
        if standing.bound:
            _refuse_ending_the_past(period_of(row))
    before = _audited(row)
    row.state = AbsenceState.WITHDRAWN
    row.version += 1
    _written(
        db, row, category, occasion, actor=actor, actor_name=_name_of(db, actor.user_id), at=utcnow(), before=before
    )
    return row


def approve(
    db: Session, *, dealership_id: uuid.UUID, actor: Actor, absence_id: uuid.UUID, expected_version: int
) -> WorktimeAbsence:
    return _decide(db, dealership_id, actor, absence_id, expected_version, refusal=None)


def refuse(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    actor: Actor,
    absence_id: uuid.UUID,
    expected_version: int,
    refusal_reason: str,
) -> WorktimeAbsence:
    return _decide(db, dealership_id, actor, absence_id, expected_version, refusal=_why(refusal_reason))


def _why(refusal_reason: str | None) -> str:
    why = (refusal_reason or "").strip()
    if not why:
        raise UnprocessableEntityError("A refusal says why.", details={"reason": "worktime_refusal_reason_required"})
    return why


def _refuse_own_decision(standing: _Standing) -> None:
    if standing.is_self:
        raise ForbiddenError(
            "Nobody decides on their own request.", details={"reason": "worktime_absence_own_decision"}
        )


def _decide(
    db: Session,
    dealership_id: uuid.UUID,
    actor: Actor,
    absence_id: uuid.UUID,
    expected_version: int,
    *,
    refusal: str | None,
) -> WorktimeAbsence:
    row, category, standing = _open_absence(db, dealership_id=dealership_id, actor=actor, absence_id=absence_id)
    _refuse_own_decision(standing)
    check_version(row.version, expected_version, entity_name="Absence")
    if row.state is not AbsenceState.REQUESTED:
        raise _not_open()
    before, now, name = _audited(row), utcnow(), _name_of(db, actor.user_id)
    row.state = AbsenceState.APPROVED if refusal is None else AbsenceState.REFUSED
    row.refusal_reason = refusal
    row.decided_by, row.decided_by_name, row.decided_at = actor.user_id, name, now
    row.version += 1
    occasion = AbsenceOccasion.APPROVED if refusal is None else AbsenceOccasion.REFUSED
    _written(db, row, category, occasion, actor=actor, actor_name=name, at=now, before=before)
    return row


# --- the change of an approved absence -----------------------------------------------------


def ask_change(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    actor: Actor,
    absence_id: uuid.UUID,
    expected_version: int,
    entry: PeriodEntry | None,
) -> WorktimeAbsence:
    """The person asks for another period of an approved absence, or, without an `entry`, that it falls
    away. Whoever may change it themselves does that instead: a person whose category needs no approval,
    a manager nobody stands above. The period that is stored already asks for nothing and writes nothing."""

    period = checked_period(entry) if entry is not None else None
    row, category, standing = _open_absence(db, dealership_id=dealership_id, actor=actor, absence_id=absence_id)
    if not standing.is_self:
        raise _the_persons_own_act()
    check_version(row.version, expected_version, entity_name="Absence")
    if row.state is not AbsenceState.APPROVED or not standing.bound or not category.needs_approval:
        raise _not_open()
    _refuse_beside_an_open_change(db, row)
    if period is None:
        _refuse_ending_the_past(period_of(row))
    elif period == period_of(row):
        return row
    else:
        _refuse_moving_the_past(period_of(row), period)
        _refuse_overlap(
            db,
            dealership_id=dealership_id,
            user_id=row.user_id,
            period=period,
            category=category,
            standing=standing,
            other_than=row.id,
        )
    before, now, name = _audited(row), utcnow(), _name_of(db, actor.user_id)
    asked = WorktimeAbsenceChange(
        tenant_id=row.tenant_id,
        absence_id=row.id,
        cancels=period is None,
        state=AbsenceState.REQUESTED,
        asked_by=actor.user_id,
        asked_by_name=name,
        asked_at=now,
        created_by=actor.user_id,
    )
    if period is not None:
        store_period(asked, period)
    db.add(asked)
    row.version += 1
    occasion = AbsenceOccasion.CHANGE_REQUESTED
    _written(db, row, category, occasion, actor=actor, actor_name=name, at=now, before=before, asked=asked)
    return row


def decide_change(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    actor: Actor,
    absence_id: uuid.UUID,
    expected_version: int,
    approve: bool,
    refusal_reason: str | None = None,
) -> WorktimeAbsence:
    """Approved, the absence takes the period that was asked for, or is cancelled; refused, with a reason,
    it stays. Who approved the absence itself stays as it was: the history names who decided on the change."""

    refusal = None if approve else _why(refusal_reason)
    row, category, standing = _open_absence(db, dealership_id=dealership_id, actor=actor, absence_id=absence_id)
    _refuse_own_decision(standing)
    check_version(row.version, expected_version, entity_name="Absence")
    asked = open_changes_of(db, [row.id]).get(row.id)
    if asked is None:
        raise _not_open()
    before, now, name = _audited(row), utcnow(), _name_of(db, actor.user_id)
    period = asked_period_of(asked)
    if approve and period is None:
        row.state = AbsenceState.WITHDRAWN
    elif approve and period is not None:
        # Something else may have been entered for these days since it was asked.
        _refuse_overlap(
            db,
            dealership_id=dealership_id,
            user_id=row.user_id,
            period=period,
            category=category,
            standing=standing,
            other_than=row.id,
        )
        store_period(row, period)
    asked.state = AbsenceState.APPROVED if approve else AbsenceState.REFUSED
    asked.refusal_reason = refusal
    asked.decided_by, asked.decided_by_name, asked.decided_at = actor.user_id, name, now
    asked.updated_by = actor.user_id
    row.version += 1
    occasion = AbsenceOccasion.CHANGE_APPROVED if approve else AbsenceOccasion.CHANGE_REFUSED
    _written(db, row, category, occasion, actor=actor, actor_name=name, at=now, before=before, asked=asked)
    return row


def withdraw_change(
    db: Session, *, dealership_id: uuid.UUID, actor: Actor, absence_id: uuid.UUID, expected_version: int
) -> WorktimeAbsence:
    """The person takes back what they asked for; the absence stays as it is."""

    row, category, standing = _open_absence(db, dealership_id=dealership_id, actor=actor, absence_id=absence_id)
    if not standing.is_self:
        raise _the_persons_own_act()
    check_version(row.version, expected_version, entity_name="Absence")
    asked = open_changes_of(db, [row.id]).get(row.id)
    if asked is None:
        raise _not_open()
    before = _audited(row)
    asked.state = AbsenceState.WITHDRAWN
    asked.updated_by = actor.user_id
    row.version += 1
    occasion, name = AbsenceOccasion.CHANGE_WITHDRAWN, _name_of(db, actor.user_id)
    _written(db, row, category, occasion, actor=actor, actor_name=name, at=utcnow(), before=before, asked=asked)
    return row
