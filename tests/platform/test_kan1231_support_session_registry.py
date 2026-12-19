"""KAN-1231 (FR-UI-01, ADR-060; Anto's U-10): the support-session log on the list-query layer.

- Every persisted column of `SupportSession` is a registry column or excluded with its reason.
- Each log serves its grid schema: the platform-wide log every column, the Betrieb's own all but
  «Betrieb»; the registry a request binds to its `now` serves the same schema.
- `filter=` over the registry, ANDed with `dealershipId`/`staffUserId`, the worked-out columns
  (state, the names, the shown end) included; anything outside it is 422.
- The platform-wide log runs under the named staff scope (`platform_staff_scope`), which refuses
  anyone but platform staff and cannot be made by hand; a tenant list still needs its predicates.

The scene (four sessions in three Betriebe, one per state) is KAN-947's."""

import datetime as dt
import uuid

import pytest
from sqlalchemy import select

from app.core.auth import AccessRole, Principal
from app.core.errors import ForbiddenError
from app.core.list_query import (
    ListQuery,
    PlatformStaffScope,
    grid_schema,
    parse_list_query,
    platform_staff_scope,
    run_list_query,
)
from app.platform.identity.models.support_session import SupportSession
from app.platform.identity.services.support_session_grid import (
    DEALERSHIP_LOG_OMITS,
    DEALERSHIP_SUPPORT_SESSION_COLUMNS,
    DEFAULT_SUPPORT_SESSION_SORT,
    SUPPORT_SESSION_COLUMNS,
    SUPPORT_SESSION_EXCLUDED_COLUMNS,
    support_session_columns,
)
from tests.identity_support import cookie_headers, create_user
from tests.platform import test_kan947_support_session_log_sorts as kan947
from tests.platform.test_kan947_support_session_log_sorts import LOG, _staff_headers

# KAN-947's scene and its sign-in, as fixtures of this module too.
login = kan947.login
scene = kan947.scene

SCHEMA = f"{LOG}/grid-schema"


def _ids(client, headers, path: str, *filters: str, **params) -> list[str]:
    response = client.get(path, params={"filter": list(filters), "sort": "startedAt:asc", **params}, headers=headers)
    assert response.status_code == 200, response.text
    return [entry["id"] for entry in response.json()["items"]]


# --- The registry ------------------------------------------------------------------------------


def test_every_persisted_column_is_a_registry_column_or_excluded_with_its_reason():
    persisted = {column.name for column in SupportSession.__table__.columns}
    own = {
        spec.column.key for spec in SUPPORT_SESSION_COLUMNS
        if spec.column is not None and hasattr(spec.column, "property")
    }
    assert own == {"started_at", "reason", "expires_at"}
    assert own.isdisjoint(SUPPORT_SESSION_EXCLUDED_COLUMNS)
    assert own | set(SUPPORT_SESSION_EXCLUDED_COLUMNS) == persisted
    assert all(reason.strip() for reason in SUPPORT_SESSION_EXCLUDED_COLUMNS.values())


def test_the_registry_holds_every_column_of_the_log_and_the_betriebs_omits_only_the_betrieb():
    assert [spec.api_name for spec in SUPPORT_SESSION_COLUMNS] == [
        "startedAt", "state", "staffName", "targetUserName", "dealershipName", "reason", "expiresAt", "endedAt",
    ]
    assert all(spec.sortable and spec.default_visible for spec in SUPPORT_SESSION_COLUMNS)
    assert [s.api_name for s in DEALERSHIP_SUPPORT_SESSION_COLUMNS] == [
        s.api_name for s in SUPPORT_SESSION_COLUMNS if s.api_name not in DEALERSHIP_LOG_OMITS
    ]
    assert set(DEALERSHIP_LOG_OMITS) == {"dealershipName"}


@pytest.mark.parametrize("platform_wide", [True, False])
def test_the_registry_bound_to_a_request_serves_the_same_schema(platform_wide):
    unbound = SUPPORT_SESSION_COLUMNS if platform_wide else DEALERSHIP_SUPPORT_SESSION_COLUMNS
    bound = support_session_columns(now=dt.datetime.now(dt.UTC), platform_wide=platform_wide)
    assert grid_schema(bound) == grid_schema(unbound)


def test_the_unbound_registry_refuses_to_filter_on_the_instant():
    query = parse_list_query(
        SUPPORT_SESSION_COLUMNS, filters=["state:is:running"], sort=None,
        default_sort=DEFAULT_SUPPORT_SESSION_SORT, limit=10, cursor=None,
    )
    with pytest.raises(AssertionError):
        query.filters[0].spec.filter_builder("is", "running")


# --- The served schemas ------------------------------------------------------------------------


def test_staff_read_the_platform_wide_schema_and_a_manager_is_refused(client, scene, login):
    response = client.get(SCHEMA, headers=_staff_headers(scene["petra"]))
    assert response.status_code == 200, response.text
    fields = {f["field"]: f for f in response.json()["fields"]}
    assert list(fields) == [s.api_name for s in SUPPORT_SESSION_COLUMNS]
    assert [o["value"] for o in fields["state"]["options"]] == ["running", "staff", "user", "timeout"]
    assert fields["state"]["options"][0]["labelKey"] == "supportSessions.log.state.running"
    assert fields["staffName"]["labelKey"] == "supportSessions.log.columns.staff"
    assert set(fields["staffName"]["operators"]) == {"contains", "equals", "notEquals"}
    assert "inTheLastDays" in fields["endedAt"]["operators"]

    manager = create_user(client, scene["zentrum"], firstName="Maria", lastName="Chefin")
    login.accept_invitation(manager)
    refused = client.get(SCHEMA, headers=cookie_headers(login.session_cookie(manager)))
    assert refused.status_code == 403, refused.text


def test_the_manager_reads_the_betriebs_schema_without_the_betrieb_and_another_is_404(client, scene, login):
    manager = create_user(client, scene["zentrum"], firstName="Maria", lastName="Chefin")
    login.accept_invitation(manager)
    headers = cookie_headers(login.session_cookie(manager))
    response = client.get(f"/v1/dealerships/{scene['zentrum']}/support-sessions/grid-schema", headers=headers)
    assert response.status_code == 200, response.text
    assert [f["field"] for f in response.json()["fields"]] == [s.api_name for s in DEALERSHIP_SUPPORT_SESSION_COLUMNS]
    other = client.get(f"/v1/dealerships/{uuid.uuid4()}/support-sessions/grid-schema", headers=headers)
    assert other.status_code == 404, other.text


# --- Filters -----------------------------------------------------------------------------------


def test_the_state_filters_as_the_log_shows_it_a_timeout_not_yet_closed_included(client, scene):
    s = scene["sessions"]
    headers = _staff_headers(scene["petra"])
    assert _ids(client, headers, LOG, "state:is:running") == [s["running"]]
    assert _ids(client, headers, LOG, "state:is:timeout") == [s["timed_out"]]
    assert set(_ids(client, headers, LOG, "state:isNot:running")) == {s["by_staff"], s["by_user"], s["timed_out"]}
    assert set(_ids(client, headers, LOG, "state:in:staff,user")) == {s["by_staff"], s["by_user"]}


def test_the_names_filter_as_the_cells_show_them(client, scene):
    s = scene["sessions"]
    headers = _staff_headers(scene["petra"])
    assert set(_ids(client, headers, LOG, "staffName:contains:petra")) == {s["by_staff"], s["timed_out"]}
    assert _ids(client, headers, LOG, "targetUserName:equals:oskar öhler") == [s["by_user"]]
    # The trade name the cell shows, not the legal name behind it.
    assert _ids(client, headers, LOG, "dealershipName:equals:Bern Motors") == [s["timed_out"]]
    assert _ids(client, headers, LOG, "dealershipName:contains:Ignored") == []
    assert set(_ids(client, headers, LOG, "dealershipName:notEquals:Zentrum Garage AG")) == {s["by_user"], s["timed_out"]}


def test_the_shown_end_filters_and_a_running_session_has_none(client, scene):
    s = scene["sessions"]
    headers = _staff_headers(scene["petra"])
    ended_today = set(_ids(client, headers, LOG, "endedAt:inTheLastDays:1"))
    assert ended_today == {s["by_staff"], s["by_user"], s["timed_out"]}
    assert _ids(client, headers, LOG, "endedAt:after:2999-01-01") == []
    assert set(_ids(client, headers, LOG, "reason:contains:Ticket 4712")) == set(s.values())


def test_a_filter_is_anded_with_the_narrowing_parameters_and_counted(client, scene):
    s = scene["sessions"]
    headers = _staff_headers(scene["petra"])
    response = client.get(
        LOG, params={"filter": "state:isNot:running", "dealershipId": scene["zentrum"]}, headers=headers
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert [e["id"] for e in body["items"]] == [s["by_staff"]]
    assert body["total"] == 1 and body["totalIsEstimate"] is False
    assert _ids(client, headers, LOG, "state:is:running", staffUserId=scene["petra"]["id"]) == []


def test_a_filtered_sorted_walk_pages_by_the_worked_out_values(client, scene):
    s = scene["sessions"]
    headers = _staff_headers(scene["petra"])
    walked, cursor = [], None
    while True:  # one row a page: every cursor carries the shown end its row was ordered by
        params = {"filter": "state:isNot:running", "sort": "endedAt:desc", "limit": 1, **({"cursor": cursor} if cursor else {})}
        body = client.get(LOG, params=params, headers=headers).json()
        walked += [e["id"] for e in body["items"]]
        cursor = body["nextCursor"]
        if cursor is None:
            break
    assert sorted(walked) == sorted([s["by_staff"], s["by_user"], s["timed_out"]])
    assert walked[-1] == s["timed_out"]  # its end is its expiry, hours ago


def test_the_betriebs_log_filters_its_own_sessions_only(client, scene, login):
    s = scene["sessions"]
    manager = create_user(client, scene["zentrum"], firstName="Maria", lastName="Chefin")
    login.accept_invitation(manager)
    headers = cookie_headers(login.session_cookie(manager))
    path = f"/v1/dealerships/{scene['zentrum']}/support-sessions"
    assert _ids(client, headers, path, "state:is:running") == [s["running"]]
    assert _ids(client, headers, path, "state:is:timeout") == []  # another Betrieb's
    refused = client.get(path, params={"filter": "dealershipName:contains:Zentrum"}, headers=headers)
    assert refused.status_code == 422 and refused.json()["error"]["details"]["reason"] == "unknown_field"


@pytest.mark.parametrize(
    ("params", "reason"),
    [
        ({"filter": "staffUserId:is:x"}, "unknown_field"),
        ({"filter": "state:contains:run"}, "operator_not_allowed"),
        ({"filter": "state:is:paused"}, "invalid_filter_value"),
        ({"filter": "state"}, "filter_malformed"),
        ({"sort": "staffUserId:asc"}, "unknown_field"),
    ],
)
def test_anything_outside_the_registry_is_422(client, scene, params, reason):
    response = client.get(LOG, params=params, headers=_staff_headers(scene["petra"]))
    assert response.status_code == 422, response.text
    assert response.json()["error"]["details"]["reason"] == reason


# --- The staff scope ---------------------------------------------------------------------------


def _principal(*roles: AccessRole) -> Principal:
    tenant = uuid.uuid4()
    return Principal(
        user_id=uuid.uuid4(), tenant_id=tenant, group_id=uuid.uuid4(), memberships=frozenset({tenant}),
        active_location_id=None, is_dealer_manager=False, roles=frozenset(roles),
    )


def test_the_staff_scope_is_made_only_for_platform_staff_and_never_by_hand():
    scope = platform_staff_scope(_principal(AccessRole.PLATFORM_ADMIN))
    assert isinstance(scope, PlatformStaffScope)
    with pytest.raises(ForbiddenError):
        platform_staff_scope(_principal(AccessRole.SALES))
    with pytest.raises(ValueError, match="platform_staff_scope"):
        PlatformStaffScope(staff_user_id=uuid.uuid4(), _token=object())


def test_a_tenant_list_still_needs_its_scope(db_session):
    query = ListQuery(filters=[], sort_fields=[], limit=10, cursor=None)
    with pytest.raises(ValueError, match="rule 7"):
        run_list_query(db_session, select(SupportSession), model=SupportSession, scope=[], query=query, count_threshold=10)
