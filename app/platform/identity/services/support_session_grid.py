"""The support-session log's column registry (KAN-1231; FR-A-15, FR-UI-01, ADR-060; Anto's U-10:
every column on every grid sorts and filters on the server). The log moved onto
`app.core.list_query` as the Users list did (`user_grid.py`): `?sort=` and `?filter=` over the
registry, `GET …/support-sessions/grid-schema` serving it, and the SPA deriving its sortable headers
and its filter fields from that one declaration.

Two endpoints read the log (who may read which is FR-A-15's, unchanged): the Betrieb's own
(`/dealerships/{id}/support-sessions`, the manager) and the platform-wide one
(`/platform/support-sessions`, staff only). The platform-wide log has every column
(`SUPPORT_SESSION_COLUMNS`); the Betrieb's leaves out «Betrieb», the one Betrieb in the path
(`DEALERSHIP_SUPPORT_SESSION_COLUMNS`).

The worked-out columns (KAN-947), as SQL on the row, never copied onto the session:

- «Stand» (`state`) in the order a session passes it: running, ended by the staff member, by the
  user, timed out — a timeout the nightly job has not closed yet is a timeout already (`state_of`).
- «Beendet» (`endedAt`): the end the log shows — `ended_at`, else `expires_at` once it has passed
  (KAN-786).
- «Nexotec-Support», «Benutzer» (`staffName`, `targetUserName`): «first last», as the cell shows it.
- «Betrieb» (`dealershipName`): the trade name, else the legal name.

The first two depend on the instant of the request: the registry a request runs on binds them to
its `now` (`support_session_columns(now=…)`), as the Vehicles grid binds the plate to the reader's
group (`vehicle_grid.vehicle_columns`). The unbound entries serve the schema and the guards and
refuse to filter. Each page binds its own `now`: a session that times out between two pages moves
from the running tail (nulls last) to its expiry, so one walk may miss it but never shows it twice;
the next walk is exact — inherent to sorting on a derived end.

A sorted page loads each worked-out sort value into its row (`with_expression` onto
`SupportSession.grid_*`), so the keyset cursor carries the value the row was ordered by. The names
carry the text sort collation themselves (ADR-190): a bound Label is no mapped attribute, so
`SortField` cannot collate it. They filter on the plain expression — a LIKE under a
nondeterministic collation is refused by Postgres.
"""

import dataclasses
import datetime as dt
import enum
from collections.abc import Callable
from typing import Any

from sqlalchemy import ColumnElement, Integer, String, bindparam, case, func, literal, null, or_, select, type_coerce
from sqlalchemy.orm import aliased

from app.core.list_query import OPERATORS_BY_TYPE, ColumnSpec, GridSchemaRead, Registry, grid_schema
from app.core.text_collation import TextSortKey
from app.core.types import UTCDateTime
from app.platform.identity.models.support_session import SupportSession, SupportSessionEndedBy
from app.platform.identity.models.user import User
from app.platform.organisation.models.dealership import Dealership

_L = "supportSessions.log.columns."


class SupportSessionState(str, enum.Enum):
    """«Stand» as the log shows it (`state_of`): the codes the `state` filter takes, in the order
    the column sorts."""

    RUNNING = "running"
    STAFF = "staff"
    USER = "user"
    TIMEOUT = "timeout"


_RANK = {SupportSessionState.RUNNING.value: 0, SupportSessionState.STAFF.value: 1,
         SupportSessionState.USER.value: 2, SupportSessionState.TIMEOUT.value: 3}


def _state_rank(now: Any) -> ColumnElement[int]:
    return type_coerce(
        case(
            (SupportSession.ended_by == SupportSessionEndedBy.STAFF, literal(1)),
            (SupportSession.ended_by == SupportSessionEndedBy.USER, literal(2)),
            (SupportSession.ended_by.is_not(None), literal(3)),
            (SupportSession.expires_at <= now, literal(3)),
            else_=literal(0),
        ),
        Integer(),
    )


def _shown_end(now: Any) -> ColumnElement[dt.datetime]:
    return case(
        (SupportSession.ended_at.is_not(None), SupportSession.ended_at),
        (SupportSession.expires_at <= now, SupportSession.expires_at),
        else_=null(),
    )


def _person_name(id_column: Any) -> ColumnElement[str]:
    person = aliased(User)
    return type_coerce(
        select(func.concat_ws(" ", person.first_name, person.last_name))
        .where(person.id == id_column)
        .correlate_except(person)
        .scalar_subquery(),
        String(),
    )


_STAFF_NAME = _person_name(SupportSession.staff_user_id)
_TARGET_USER_NAME = _person_name(SupportSession.target_user_id)
_DEALERSHIP_NAME = type_coerce(
    select(func.coalesce(func.nullif(Dealership.trade_name, ""), Dealership.legal_name))
    .where(Dealership.id == SupportSession.dealership_id)
    .correlate_except(Dealership)
    .scalar_subquery(),
    String(),
)


def _text_filter(expression: Any) -> Callable[[str, Any], ColumnElement[bool]]:
    """A worked-out name's text conditions (`in` the layer composes from `equals`). Every
    session names both people and its Betrieb, so «ist nicht gleich» has no empty row to keep."""

    def build(operator: str, value: Any) -> ColumnElement[bool]:
        if operator == "contains":
            return expression.icontains(value, autoescape=True)
        same = func.lower(expression) == value.lower()
        return same if operator == "equals" else or_(expression.is_(None), ~same)

    return build


def _state_filter(rank: Any) -> Callable[[str, Any], ColumnElement[bool]]:
    def build(operator: str, value: Any) -> ColumnElement[bool]:
        if operator == "in":
            return rank.in_([_RANK[code] for code in value])
        same = rank == _RANK[value]
        return same if operator == "is" else ~same  # every session has a state

    return build


def _unbound(field: str) -> Callable[[str, Any], ColumnElement[bool]]:
    def build(operator: str, value: Any) -> ColumnElement[bool]:
        raise AssertionError(f"«{field}» is read at the request's instant: run the list on support_session_columns(now=…)")

    return build


# The schema's (and the guards') instant: never bound to a value, so a query on the unbound
# registry fails loudly rather than reading a wrong state.
_UNBOUND_NOW = bindparam("support_session_now", type_=UTCDateTime())


def _name_spec(api_name: str, expression: Any, label: str, key: str) -> ColumnSpec:
    return ColumnSpec(
        api_name, None, "text", label, default_visible=True,
        sort_column=TextSortKey(expression).label(key), filter_builder=_text_filter(expression),
    )


SUPPORT_SESSION_COLUMNS: Registry = (
    # «Beginn», the default sort (newest first on the screens).
    ColumnSpec("startedAt", SupportSession.started_at, "datetime", _L + "startedAt", default_visible=True),
    ColumnSpec(
        "state", None, "enum", _L + "state", default_visible=True,
        enum=SupportSessionState, enum_label_prefix="supportSessions.log.state",
        sort_column=_state_rank(_UNBOUND_NOW).label("grid_state_rank"), filter_builder=_unbound("state"),
    ),
    _name_spec("staffName", _STAFF_NAME, _L + "staff", "grid_staff_name"),
    _name_spec("targetUserName", _TARGET_USER_NAME, _L + "user", "grid_target_user_name"),
    _name_spec("dealershipName", _DEALERSHIP_NAME, _L + "dealership", "grid_dealership_name"),
    ColumnSpec("reason", SupportSession.reason, "text", _L + "reason", default_visible=True),
    ColumnSpec("expiresAt", SupportSession.expires_at, "datetime", _L + "expiresAt", default_visible=True),
    ColumnSpec(
        "endedAt", None, "datetime", _L + "endedAt", default_visible=True,
        sort_column=_shown_end(_UNBOUND_NOW).label("grid_shown_end"), filter_builder=_unbound("endedAt"),
        operators=OPERATORS_BY_TYPE["datetime"],
        operators_reason="KAN-1287: every date condition, «Nur leere» included — a running session has no end "
        "yet; the bound expression's IS NULL finds it",
    ),
)

# The Betrieb's own log: one Betrieb, the one in the path, so «Betrieb» is the same on every row.
DEALERSHIP_LOG_OMITS: dict[str, str] = {
    "dealershipName": "the business's own log holds one business, the one in the path (the scope, rule 7)",
}
DEALERSHIP_SUPPORT_SESSION_COLUMNS: Registry = tuple(
    spec for spec in SUPPORT_SESSION_COLUMNS if spec.api_name not in DEALERSHIP_LOG_OMITS
)

# ADR-060: each persisted column of `SupportSession` that is no grid column, with why. A new
# column fails `tests/platform/test_kan1231_support_session_registry.py` until it is decided.
SUPPORT_SESSION_EXCLUDED_COLUMNS: dict[str, str] = {
    "id": "the row's identity, the key the session is ended by",
    "staff_user_id": "a user id; shown, sorted and filtered by the name, `staffName`",
    "target_user_id": "a user id; shown, sorted and filtered by the name, `targetUserName`",
    "dealership_id": "the business's id: the scope of its own log, and on the platform-wide log shown, sorted "
    "and filtered by its name, `dealershipName` (narrowed by id with `dealershipId`)",
    "ended_at": "shown, sorted and filtered as the end the log shows, `endedAt` (a run-out session's "
    "`expires_at` before the nightly job writes it, KAN-786)",
    "ended_by": "shown, sorted and filtered as «Stand», `state` (`timeout` derived at once, `state_of`)",
    "created_at": "the instant the row was written, the start: shown as `startedAt`",
    "updated_at": "the row's bookkeeping: its one change is the ending, shown as `endedAt`",
    "created_by": "the staff member who started it, shown as `staffName`",
    "updated_by": "who ended it, shown as «Stand» (by the staff member, by the user, or none: timed out)",
}

# Oldest first without a sort, as the log shipped (PR 5); the screens ask for newest first.
DEFAULT_SUPPORT_SESSION_SORT = (("startedAt", "asc"),)

# The values a sorted page loads into its rows, by the label each sort column carries.
LOADED_EXPRESSIONS = {
    "grid_state_rank": SupportSession.grid_state_rank,
    "grid_shown_end": SupportSession.grid_shown_end,
    "grid_staff_name": SupportSession.grid_staff_name,
    "grid_target_user_name": SupportSession.grid_target_user_name,
    "grid_dealership_name": SupportSession.grid_dealership_name,
}


def support_session_columns(*, now: dt.datetime, platform_wide: bool) -> Registry:
    """The registry a list request runs on: «Stand» and «Beendet» bound to the request's `now`,
    the same instant the rows are read at (`state_of`)."""

    at = literal(now, UTCDateTime())
    rank = _state_rank(at)
    end = _shown_end(at)
    registry = SUPPORT_SESSION_COLUMNS if platform_wide else DEALERSHIP_SUPPORT_SESSION_COLUMNS
    bound = {
        "state": lambda spec: dataclasses.replace(
            spec, sort_column=rank.label("grid_state_rank"), filter_builder=_state_filter(rank)
        ),
        "endedAt": lambda spec: dataclasses.replace(
            spec, column=end, sort_column=end.label("grid_shown_end"), filter_builder=None
        ),
    }
    return tuple(bound[spec.api_name](spec) if spec.api_name in bound else spec for spec in registry)


def dealership_support_session_grid_schema() -> GridSchemaRead:
    """The served schema of the Betrieb's own log, as `platform.public` hands it to the type
    generator (scripts/generate_openapi_schema.py)."""

    return grid_schema(DEALERSHIP_SUPPORT_SESSION_COLUMNS)


def platform_support_session_grid_schema() -> GridSchemaRead:
    """The served schema of the platform-wide log (staff only)."""

    return grid_schema(SUPPORT_SESSION_COLUMNS)
