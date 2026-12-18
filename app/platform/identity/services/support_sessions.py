"""Support sessions (KAN-221 PR-2; D-A-05, D-A-24, FR-A-15, FR-A-17, FR-A-18).

- **Start** — platform staff only, from a session signed in with a second
  factor (D-A-36) and never under an impersonation (the route's gate). The
  target is an active user of a Betrieb who does not hold `platform_admin`
  (FR-A-17: `platform_admin` cannot be impersonated) and is not the staff
  member. A stated reason is mandatory. 60 minutes, then it is over.
- **One at a time:** a staff member with a session still running is refused
  a second (409 `support_session_already_open`).
- **Expiry:** a session nobody ended is over at `expires_at`. Reads derive
  it at once (`state_of`); the nightly `platform.support_sessions.close_expired`
  and the staff member's next start write it into the row — `ended_by
  timeout`, audited as a system write with reason `support_session_timed_out`.
- **End** — by the staff member or by the user (FR-A-18: the user ends it
  from the banner). Anyone else is told it does not exist (404, rule 7). A
  session already over is 409 `support_session_ended`.
- Every start and end is an audit row on the Betrieb (`entity_type
  support_session`), naming the staff member as the actor — never the
  dealer.

- **The log** (PR 5; the PRD's matrix row «Support-session log»: the manager
  for their own Betrieb, `platform_admin` across all, written by nobody) —
  `list_support_sessions`: every session, running or over, oldest first by the
  shared cursor, each with the staff member's and the user's name read at the
  time of the request (the same context's `user` rows, never copied). Every
  start and end is also an entry in the Betrieb's own audit log (the rows
  above), which needs nothing more.

- **The user is told** (PR 4; D-A-24: no manager notification): a
  `security.impersonation_started` notice when a session starts and a
  `security.impersonation_ended` one when its ending is written — by the staff
  member, by the user, or by timeout (the nightly job or the staff member's
  next start). The security family is always immediate and cannot be switched
  off. The notice carries the session's id, never the reason or a name.

- **The banner** (PR 6) — `running_session_for`: the session running on
  the caller, read on focus and every minute by the SPA (no Web Push adapter
  yet). The log pages newest first with `sort=startedAt:desc`.

Not yet: the `acting_for` token (PR 3). The
FR-A-17 exclusions (PR 4) are `app/core/impersonation.py`'s dependency on the
routes it names.
"""

import dataclasses
import datetime as dt
import uuid
from typing import Any, Literal

from sqlalchemy import Integer, String, bindparam, case, func, literal, null, select, type_coerce
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from app.core.audit import record_audit_event
from app.core.auth import AccessRole, Principal
from app.core.base import utcnow
from app.core.errors import ConflictError, NotFoundError, UnprocessableEntityError
from app.core.pagination import (
    PageParams,
    SortPageParams,
    build_page,
    paginate_query,
    paginate_query_sorted,
)
from app.core.sorting import build_page_for_sort
from app.core.text_collation import TextSortKey
from app.core.types import UTCDateTime
from app.platform.identity.models.support_session import (
    SUPPORT_SESSION_MINUTES,
    SupportSession,
    SupportSessionEndedBy,
)
from app.platform.identity.models.user import User, UserStatus
from app.platform.identity.schemas.support_session import (
    MySupportSessionRead,
    SupportSessionBanner,
    SupportSessionLogEntry,
    SupportSessionRead,
)
from app.platform.identity.services import notifications
from app.platform.identity.services.notification_catalogue import NotificationEventCode
from app.platform.identity.services.notifications import NotificationSubject
from app.platform.identity.services.security_alerts import SECURITY_LINK
from app.platform.organisation.models.dealership import Dealership
from app.platform.organisation.services.dealer_dealerships import is_platform_dealership

ENTITY_TYPE = "support_session"
# The audit reason of an ending nobody wrote: the 60 minutes ran out.
TIMEOUT_REASON = "support_session_timed_out"
OPEN_CONSTRAINT = "uq_support_session_staff_open"


def _violated(exc: IntegrityError) -> str | None:
    diag = getattr(getattr(exc, "orig", None), "diag", None)
    name = getattr(diag, "constraint_name", None)
    if name:
        return str(name)
    return (
        OPEN_CONSTRAINT
        if OPEN_CONSTRAINT in str(exc.orig) or "support_session.staff_user_id" in str(exc.orig)
        else None
    )


# The end the log shows (`state_of`), as SQL: `ended_at`, else `expires_at`
# once it has passed, else none (still running). `now` is bound per request
# (`list_support_sessions`), so the order and the next page's cursor are read
# at the same instant (KAN-786). Each page binds its own `now`: a session that
# times out between two pages moves from the running tail (nulls last) to its
# expiry, so one walk may miss it — descending, or in either direction once
# the walk has reached the tail — but never shows it twice; the next walk is
# exact. Inherent to sorting on a derived end.
_NOW = bindparam("support_session_now", type_=UTCDateTime())
SHOWN_END = case(
    (SupportSession.ended_at.is_not(None), SupportSession.ended_at),
    (SupportSession.expires_at <= _NOW, SupportSession.expires_at),
    else_=null(),
).label("shown_end")

# KAN-947 (FR-UI-01; Anto's U-10: every column on every grid sorts): the log's
# four columns that are worked out, as SQL on the row, so they sort on the
# server and the keyset cursor carries the value a row was ordered by.
#
# - «Stand» in the order a session passes it: running, then ended by the staff
#   member, by the user, by timeout (`state_of` — a timeout the nightly job has
#   not closed yet is a timeout already, at the request's `now`).
# - «Nexotec-Support», «Benutzer»: the name as the cell shows it («first last»).
# - «Betrieb»: the trade name, else the legal name, as the cell shows it.
#
# The names are read from the rows at request time, never copied onto the
# session. A bound Label is no mapped attribute, so `SortField` cannot collate
# it: each name carries the collation itself (ADR-190), for the ORDER BY and the
# keyset alike.
STATE_RANK = type_coerce(
    case(
        (SupportSession.ended_by == SupportSessionEndedBy.STAFF, literal(1)),
        (SupportSession.ended_by == SupportSessionEndedBy.USER, literal(2)),
        (SupportSession.ended_by.is_not(None), literal(3)),
        (SupportSession.expires_at <= _NOW, literal(3)),
        else_=literal(0),
    ),
    Integer(),
).label("state_rank")


def _person_name(id_column) -> Any:
    person = aliased(User)
    return TextSortKey(
        type_coerce(
            select(func.concat_ws(" ", person.first_name, person.last_name))
            .where(person.id == id_column)
            .correlate_except(person)
            .scalar_subquery(),
            String(),
        )
    )


STAFF_NAME = _person_name(SupportSession.staff_user_id).label("staff_name")
TARGET_USER_NAME = _person_name(SupportSession.target_user_id).label("target_user_name")
DEALERSHIP_NAME = TextSortKey(
    type_coerce(
        select(func.coalesce(func.nullif(Dealership.trade_name, ""), Dealership.legal_name))
        .where(Dealership.id == SupportSession.dealership_id)
        .correlate_except(Dealership)
        .scalar_subquery(),
        String(),
    )
).label("dealership_name")


def state_of(row: SupportSession, now: dt.datetime) -> tuple[dt.datetime | None, SupportSessionEndedBy | None, bool]:
    """(ended at, ended by, still running) — a session nobody ended is over
    by `timeout` from `expires_at` on (the model's docstring)."""

    if row.ended_at is not None:
        return row.ended_at, row.ended_by, False
    if now >= row.expires_at:
        return row.expires_at, SupportSessionEndedBy.TIMEOUT, False
    return None, None, True


def to_read(row: SupportSession, now: dt.datetime | None = None) -> SupportSessionRead:
    ended_at, ended_by, active = state_of(row, now or utcnow())
    return SupportSessionRead(
        id=row.id,
        staff_user_id=row.staff_user_id,
        target_user_id=row.target_user_id,
        dealership_id=row.dealership_id,
        reason=row.reason,
        started_at=row.started_at,
        expires_at=row.expires_at,
        ended_at=ended_at,
        ended_by=ended_by,
        active=active,
    )


def _audit_end(db: Session, row: SupportSession, *, actor_id: uuid.UUID | None, reason: str | None = None) -> None:
    record_audit_event(
        db,
        entity_type=ENTITY_TYPE,
        entity_id=row.id,
        tenant_id=row.dealership_id,
        action="end",
        actor_id=actor_id,
        reason=reason,
        before={"endedAt": None},
        after={
            "endedAt": row.ended_at.isoformat() if row.ended_at else None,
            "endedBy": row.ended_by.value if row.ended_by else None,
        },
    )


def _subject(row: SupportSession) -> NotificationSubject:
    return NotificationSubject(type=ENTITY_TYPE, id=row.id, link=SECURITY_LINK)


def _notify_started(db: Session, row: SupportSession) -> None:
    notifications.notify(
        db,
        NotificationEventCode.IMPERSONATION_STARTED,
        user_id=row.target_user_id,
        dealership_id=row.dealership_id,
        subject=_subject(row),
    )


def _notify_ended(db: Session, row: SupportSession) -> None:
    notifications.notify(
        db,
        NotificationEventCode.IMPERSONATION_ENDED,
        user_id=row.target_user_id,
        dealership_id=row.dealership_id,
        subject=_subject(row),
    )


def _close_timed_out(db: Session, row: SupportSession) -> None:
    """Write a run-out session's ending into its row: at `expires_at`, by
    `timeout`, audited as a system write (no actor — nobody ended it)."""

    row.ended_at = row.expires_at
    row.ended_by = SupportSessionEndedBy.TIMEOUT
    row.updated_by = None
    _audit_end(db, row, actor_id=None, reason=TIMEOUT_REASON)
    _notify_ended(db, row)


def close_timed_out_sessions(db: Session, now: dt.datetime | None = None) -> int:
    """The expiry job's step (`platform.support_sessions.close_expired`):
    every session past its `expires_at` that nobody ended gets its ending
    written, so the row — and the Betrieb's export of it — says so. Reads
    derive the same ending before the job has run (`state_of`). The caller
    commits. Returns how many were closed."""

    rows = db.scalars(
        select(SupportSession)
        .where(SupportSession.ended_at.is_(None), SupportSession.expires_at <= (now or utcnow()))
        .order_by(SupportSession.id)
        .with_for_update(skip_locked=True)
    ).all()
    for row in rows:
        _close_timed_out(db, row)
    return len(rows)


def start_support_session(db: Session, *, staff: Principal, target_user_id: uuid.UUID, reason: str) -> SupportSession:
    target = db.get(User, target_user_id)
    if target is None:
        raise NotFoundError("User not found.")
    if target.id == staff.user_id:
        raise UnprocessableEntityError(
            "A staff member cannot start a support session for themselves.",
            details={"reason": "support_target_self"},
        )
    if AccessRole.PLATFORM_ADMIN.value in (target.access_roles or []):
        raise UnprocessableEntityError(
            "A platform_admin cannot be impersonated (FR-A-17).",
            details={"reason": "support_target_platform_admin"},
        )
    if is_platform_dealership(db, target.tenant_id):
        raise UnprocessableEntityError(
            "A user homed in the Nexotec platform tenant is never supported in a session.",
            details={"reason": "support_target_platform_tenant"},
        )
    if target.status != UserStatus.ACTIVE:
        raise UnprocessableEntityError(
            "Only an active user can be supported in a session.",
            details={"reason": "support_target_not_active"},
        )

    now = utcnow()
    still_open = db.scalars(
        select(SupportSession)
        .where(SupportSession.staff_user_id == staff.user_id, SupportSession.ended_at.is_(None))
        .with_for_update()
    ).first()
    if still_open is not None:
        if now < still_open.expires_at:
            raise ConflictError(
                "End the running support session before starting another.",
                details={"reason": "support_session_already_open", "supportSessionId": str(still_open.id)},
            )
        _close_timed_out(db, still_open)

    row = SupportSession(
        staff_user_id=staff.user_id,
        target_user_id=target.id,
        dealership_id=target.tenant_id,
        reason=reason,
        started_at=now,
        expires_at=now + dt.timedelta(minutes=SUPPORT_SESSION_MINUTES),
        created_by=staff.user_id,
        updated_by=staff.user_id,
    )
    db.add(row)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        if _violated(exc) != OPEN_CONSTRAINT:
            raise
        # Two starts of one staff member at once: the second is the first's twin.
        raise ConflictError(
            "End the running support session before starting another.",
            details={"reason": "support_session_already_open"},
        ) from exc
    record_audit_event(
        db,
        entity_type=ENTITY_TYPE,
        entity_id=row.id,
        tenant_id=row.dealership_id,
        action="start",
        actor_id=staff.user_id,
        after={
            "staffUserId": str(staff.user_id),
            "targetUserId": str(target.id),
            "reason": reason,
            "expiresAt": row.expires_at.isoformat(),
        },
    )
    _notify_started(db, row)
    db.commit()
    db.refresh(row)
    return row


def end_support_session(db: Session, *, session_id: uuid.UUID, principal: Principal) -> SupportSession:
    row = db.get(SupportSession, session_id, with_for_update=True)
    # Only the two people in it know it exists (rule 7: 404, never 403).
    if row is None or principal.user_id not in (row.staff_user_id, row.target_user_id):
        raise NotFoundError("Support session not found.")
    now = utcnow()
    _ended_at, ended_by, active = state_of(row, now)
    if not active:
        raise ConflictError(
            "This support session is already over.",
            details={"reason": "support_session_ended", "endedBy": ended_by.value if ended_by else None},
        )
    row.ended_at = now
    row.ended_by = SupportSessionEndedBy.STAFF if principal.user_id == row.staff_user_id else SupportSessionEndedBy.USER
    row.updated_by = principal.user_id
    _audit_end(db, row, actor_id=principal.user_id)
    _notify_ended(db, row)
    db.commit()
    db.refresh(row)
    return row


def running_session_for(db: Session, principal: Principal) -> MySupportSessionRead:
    """The banner's read (PR 6; FR-A-18, D-A-05): the support session running
    on the caller — as the user it supports, or, under `acting_for` (PR 3),
    as the staff member acting for that user. None when nothing runs. Only
    the two people in a session ever see it."""

    now = utcnow()
    running = (SupportSession.ended_at.is_(None), SupportSession.expires_at > now)
    if principal.acting_for is not None:
        row = db.scalars(
            select(SupportSession).where(
                SupportSession.staff_user_id == principal.user_id,
                SupportSession.target_user_id == principal.acting_for,
                *running,
            )
        ).first()
        viewer: Literal["user", "staff"] = "staff"
    else:
        row = db.scalars(
            select(SupportSession)
            .where(SupportSession.target_user_id == principal.user_id, *running)
            .order_by(SupportSession.started_at.desc())
        ).first()
        viewer = "user"
    if row is None:
        return MySupportSessionRead(session=None)
    people = {
        user.id: f"{user.first_name} {user.last_name}".strip()
        for user in db.scalars(select(User).where(User.id.in_([row.staff_user_id, row.target_user_id]))).all()
    }
    return MySupportSessionRead(
        session=SupportSessionBanner(
            id=row.id,
            viewer=viewer,
            staff_name=people.get(row.staff_user_id, ""),
            target_user_name=people.get(row.target_user_id, ""),
            reason=row.reason,
            started_at=row.started_at,
            expires_at=row.expires_at,
        )
    )


@dataclasses.dataclass(frozen=True)
class _SortedRow:
    """One fetched row as `build_page_for_sort` reads it: each sort field's
    value under its column's key, and the row id."""

    id: uuid.UUID
    shown_end: dt.datetime | None
    state_rank: int
    staff_name: str | None
    target_user_name: str | None
    dealership_name: str | None
    started_at: dt.datetime
    expires_at: dt.datetime
    reason: str


def _own_sort_values(session: SupportSession) -> dict:
    return {"started_at": session.started_at, "expires_at": session.expires_at, "reason": session.reason}


def list_support_sessions(
    db: Session,
    *,
    params: PageParams | SortPageParams,
    dealership_id: uuid.UUID | None = None,
    staff_user_id: uuid.UUID | None = None,
) -> tuple[list[SupportSessionLogEntry], str | None]:
    """The support-session log (FR-A-15, PR 5): one Betrieb's sessions, or —
    with no `dealership_id`, for platform staff — every Betrieb's. The caller
    has authorised the scope; this reads what it is given."""

    now = utcnow()
    stmt = select(SupportSession)
    if dealership_id is not None:
        stmt = stmt.where(SupportSession.dealership_id == dealership_id)
    if staff_user_id is not None:
        stmt = stmt.where(SupportSession.staff_user_id == staff_user_id)
    if isinstance(params, SortPageParams):
        # The worked-out values ride along as columns of their own, so the
        # next cursor carries the value the rows were ordered by (KAN-786, KAN-947).
        fetched = db.execute(
            paginate_query_sorted(
                stmt.add_columns(SHOWN_END, STATE_RANK, STAFF_NAME, TARGET_USER_NAME, DEALERSHIP_NAME),
                model=SupportSession,
                params=params,
            ),
            {_NOW.key: now},
        ).all()
        positions, next_cursor = build_page_for_sort(
            [
                _SortedRow(
                    id=session.id,
                    shown_end=shown_end,
                    state_rank=state_rank,
                    staff_name=staff_name,
                    target_user_name=target_user_name,
                    dealership_name=dealership_name,
                    **_own_sort_values(session),
                )
                for session, shown_end, state_rank, staff_name, target_user_name, dealership_name in fetched
            ],
            params,
        )
        rows = [fetched_row[0] for fetched_row in fetched[: len(positions)]]
    else:
        rows, next_cursor = build_page(
            list(db.scalars(paginate_query(stmt, model=SupportSession, params=params)).all()), params
        )
    user_ids = {row.staff_user_id for row in rows} | {row.target_user_id for row in rows}
    names = {
        user.id: f"{user.first_name} {user.last_name}".strip()
        for user in (db.scalars(select(User).where(User.id.in_(user_ids))).all() if user_ids else ())
    }
    dealership_ids = {row.dealership_id for row in rows}
    dealership_names = {
        dealership.id: dealership.trade_name or dealership.legal_name
        for dealership in (
            db.scalars(select(Dealership).where(Dealership.id.in_(dealership_ids))).all() if dealership_ids else ()
        )
    }
    entries = [
        SupportSessionLogEntry(
            **to_read(row, now).model_dump(),
            staff_name=names.get(row.staff_user_id, ""),
            target_user_name=names.get(row.target_user_id, ""),
            dealership_name=dealership_names.get(row.dealership_id, ""),
        )
        for row in rows
    ]
    return entries, next_cursor
