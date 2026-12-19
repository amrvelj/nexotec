"""Support sessions (KAN-221): start and end (PR 2), and the support-session
log (PR 5) — the Betrieb's own for its manager, every Betrieb's for platform
staff. The record only — the token that acts for the user is PR 3
(`services/support_sessions.py`)."""

import datetime as dt
import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.auth import AccessRole, Principal, get_current_principal, require_access_role
from app.core.base import utcnow
from app.core.config import get_settings
from app.core.errors import ForbiddenError
from app.core.idempotent_route import IdempotentRoute
from app.core.impersonation import refuse_under_impersonation
from app.core.list_query import GridSchemaRead, ListQuery, Registry, parse_list_query, platform_staff_scope
from app.core.permissions import require_read
from app.core.tenancy import require_tenant_match
from app.db import get_db
from app.platform.identity.models.support_session import SupportSession
from app.platform.identity.schemas.support_session import (
    MySupportSessionRead,
    SupportSessionLogPage,
    SupportSessionRead,
    SupportSessionStart,
)
from app.platform.identity.services import support_session_grid, support_sessions

router = APIRouter(tags=["platform-support-sessions"], route_class=IdempotentRoute)
_settings = get_settings()

# PR 6: the log screens read newest first and sort by each column; KAN-947: the worked-out ones
# too. KAN-1231: both logs are on the list-query layer (`services/support_session_grid.py`) — `sort`
# and `filter` over the registry each `…/grid-schema` serves; without `sort`, oldest first.
_SORT_DESCRIPTION = (
    "Any grid-schema field that sorts, e.g. `startedAt:desc` for newest first (the log screens); `state` sorts "
    "running, ended by staff, by the user, timed out. Without it, oldest first."
)
_FILTER_DESCRIPTION = (
    "Repeatable, ANDed: `field:operator[:value]` over the fields of the log's `…/grid-schema` (KAN-1231); "
    "anything else is 422 (`details.reason`: unknown_field, operator_not_allowed, filter_malformed, "
    "invalid_filter_value)."
)
_SCHEMA_DESCRIPTION = (
    "KAN-1231: the support-session log's column registry — every field, its type, the conditions `filter` takes "
    "on it, whether it sorts, its label key, whether the grid shows it by default and (an enum) its options. The "
    "SPA derives its sortable headers and filter fields from it."
)


def _log_query(
    *, platform_wide: bool, filters: list[str] | None, sort: str | None, limit: int, cursor: str | None
) -> tuple[ListQuery, Registry, dt.datetime]:
    """The request's registry, bound to its `now`, and its query — every 4xx before a row is read."""

    now = utcnow()
    registry = support_session_grid.support_session_columns(now=now, platform_wide=platform_wide)
    query = parse_list_query(
        registry, filters=filters, sort=sort, default_sort=support_session_grid.DEFAULT_SUPPORT_SESSION_SORT,
        limit=limit, cursor=cursor,
    )
    return query, registry, now


def require_staff_support_session(principal: Principal = Depends(get_current_principal)) -> Principal:
    """D-A-05, D-A-36, FR-A-17: platform staff, from a session signed in
    with a second factor, never from inside another impersonation. Anyone
    else is 403 — the route names no tenant's record before this runs."""

    if AccessRole.PLATFORM_ADMIN not in principal.roles:
        raise ForbiddenError("Support sessions are for platform staff.")
    if not principal.mfa:
        raise ForbiddenError("This action needs a staff session signed in with a second factor.")
    if principal.acting_for is not None:
        raise ForbiddenError("A support session cannot be started from inside one.")
    return principal


@router.post(
    "/platform/support-sessions",
    dependencies=[Depends(refuse_under_impersonation)],
    response_model=SupportSessionRead,
    status_code=201,
    description=(
        "KAN-221: a platform staff member starts a 60-minute support session for an active user, with a "
        "mandatory reason. Refused for a platform_admin (422 `support_target_platform_admin`), oneself "
        "(`support_target_self`), a user who is not active (`support_target_not_active`), and while the staff "
        "member's previous session still runs (409 `support_session_already_open`). The token that acts for "
        "the user is not built yet: the session is recorded and audited, and grants nothing."
    ),
)
def start_support_session(
    body: SupportSessionStart,
    principal: Principal = Depends(require_staff_support_session),
    db: Session = Depends(get_db),
):
    row = support_sessions.start_support_session(
        db, staff=principal, target_user_id=body.target_user_id, reason=body.reason
    )
    return support_sessions.to_read(row)


@router.post(
    "/platform/support-sessions/{session_id}/end",
    response_model=SupportSessionRead,
    description=(
        "KAN-221 (FR-A-18): the staff member or the user ends a running session. Anyone else gets 404; a "
        "session already over is 409 `support_session_ended`."
    ),
)
def end_support_session(
    session_id: uuid.UUID,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    row = support_sessions.end_support_session(db, session_id=session_id, principal=principal)
    return support_sessions.to_read(row)


@router.get(
    "/dealerships/{dealership_id}/support-sessions/grid-schema",
    response_model=GridSchemaRead,
    description=_SCHEMA_DESCRIPTION + " The Betrieb's own log: no «Betrieb» column (its one Betrieb is the path's).",
)
def get_dealership_support_session_grid_schema(
    dealership_id: uuid.UUID,
    principal: Principal = Depends(require_read("support_session_log")),
):
    require_tenant_match(dealership_id, principal)
    return support_session_grid.dealership_support_session_grid_schema()


@router.get(
    "/dealerships/{dealership_id}/support-sessions",
    response_model=SupportSessionLogPage,
    description=(
        "KAN-221 (FR-A-15, the matrix row «Support-session log»): every support session Nexotec staff held in "
        "this Betrieb, running or over, with the staff member, the user, the reason and how it ended. The "
        "manager reads their own Betrieb's; another Betrieb's is 404. Each start and end is also in the "
        "Betrieb's audit log."
    ),
)
def list_dealership_support_sessions(
    dealership_id: uuid.UUID,
    filter: list[str] | None = Query(default=None, description=_FILTER_DESCRIPTION),
    sort: str | None = Query(default=None, description=_SORT_DESCRIPTION),
    cursor: str | None = Query(default=None),
    limit: int = Query(default=_settings.pagination_default_limit, ge=1, le=_settings.pagination_max_limit),
    principal: Principal = Depends(require_read("support_session_log")),
    db: Session = Depends(get_db),
):
    require_tenant_match(dealership_id, principal)
    query, registry, now = _log_query(platform_wide=False, filters=filter, sort=sort, limit=limit, cursor=cursor)
    items, next_cursor, total, total_is_estimate = support_sessions.list_support_sessions(
        db, query=query, registry=registry, scope=[SupportSession.dealership_id == dealership_id], now=now
    )
    return SupportSessionLogPage(
        items=items, next_cursor=next_cursor, total=total, total_is_estimate=total_is_estimate
    )


@router.get(
    "/platform/support-sessions/grid-schema",
    response_model=GridSchemaRead,
    description=_SCHEMA_DESCRIPTION + " The platform-wide log, for platform staff only.",
)
def get_platform_support_session_grid_schema(
    principal: Principal = Depends(require_access_role()),  # platform_admin only
):
    return support_session_grid.platform_support_session_grid_schema()


@router.get(
    "/platform/support-sessions",
    response_model=SupportSessionLogPage,
    description=(
        "KAN-221 (FR-A-15): the platform-wide support-session log, for platform staff only. Narrowed by "
        "`dealershipId` and `staffUserId`."
    ),
)
def list_platform_support_sessions(
    dealership_id: uuid.UUID | None = Query(default=None, alias="dealershipId"),
    staff_user_id: uuid.UUID | None = Query(default=None, alias="staffUserId"),
    filter: list[str] | None = Query(default=None, description=_FILTER_DESCRIPTION),
    sort: str | None = Query(default=None, description=_SORT_DESCRIPTION),
    cursor: str | None = Query(default=None),
    limit: int = Query(default=_settings.pagination_default_limit, ge=1, le=_settings.pagination_max_limit),
    principal: Principal = Depends(require_access_role()),  # platform_admin only
    db: Session = Depends(get_db),
):
    query, registry, now = _log_query(platform_wide=True, filters=filter, sort=sort, limit=limit, cursor=cursor)
    # KAN-1231: every Betrieb's sessions, under the named staff scope — never an unscoped list.
    items, next_cursor, total, total_is_estimate = support_sessions.list_support_sessions(
        db, query=query, registry=registry, scope=platform_staff_scope(principal), now=now,
        dealership_id=dealership_id, staff_user_id=staff_user_id,
    )
    return SupportSessionLogPage(
        items=items, next_cursor=next_cursor, total=total, total_is_estimate=total_is_estimate
    )


@router.get(
    "/me/support-session",
    response_model=MySupportSessionRead,
    description=(
        "KAN-221 PR-6 (FR-A-18, D-A-05): the support session running on the caller, for the banner — as the "
        "user it supports, or as the staff member acting for them. `session` is null when none runs. The SPA "
        "asks on focus and every minute (no Web Push adapter yet)."
    ),
)
def get_my_support_session(
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    return support_sessions.running_session_for(db, principal)
