"""KAN-1287 (ADR-377 (2)) — «Nur leere» on the support-session log's «Beendet» (`endedAt`), a worked-out
end bound to the request's instant: a running session has none; one that timed out has its expiry
even before the nightly job closes it (KAN-786). Over HTTP, on Postgres."""

import datetime as dt

from app.core.list_query import IS_EMPTY, grid_schema
from app.platform.identity.services.support_session_grid import (
    DEALERSHIP_SUPPORT_SESSION_COLUMNS,
    SUPPORT_SESSION_COLUMNS,
    support_session_columns,
)
from tests.identity_support import cookie_headers, create_user
from tests.platform.test_kan947_support_session_log_sorts import LOG, _staff_headers, login, scene  # noqa: F401


def _ids(client, headers, path: str, predicate: str) -> set[str]:
    response = client.get(path, params={"filter": predicate, "limit": 50}, headers=headers)
    assert response.status_code == 200, response.text
    return {item["id"] for item in response.json()["items"]}


def test_ended_offers_nur_leere_and_the_bound_registry_keeps_it():
    for registry in (SUPPORT_SESSION_COLUMNS, DEALERSHIP_SUPPORT_SESSION_COLUMNS, support_session_columns(now=dt.datetime.now(dt.UTC), platform_wide=True)):
        ended = next(spec for spec in registry if spec.api_name == "endedAt")
        assert IS_EMPTY in ended.allowed_operators
        # Served since UIR-01 PR 3e (KAN-1204), when the kit's editor offers it.
        assert IS_EMPTY in next(f for f in grid_schema(registry).fields if f.field == "endedAt").operators


def test_nur_leere_finds_the_running_session_only(client, scene):  # noqa: F811
    headers = _staff_headers(scene["petra"])
    assert _ids(client, headers, LOG, "endedAt:isEmpty") == {scene["sessions"]["running"]}


def test_the_betriebs_own_log_answers_it_too(client, scene, login):  # noqa: F811
    zentrum = scene["zentrum"]
    manager = create_user(client, zentrum, firstName="Maria", lastName="Chefin")
    login.accept_invitation(manager)
    headers = cookie_headers(login.session_cookie(manager))
    path = f"/v1/dealerships/{zentrum}/support-sessions"
    assert _ids(client, headers, path, "endedAt:isEmpty") == {scene["sessions"]["running"]}
