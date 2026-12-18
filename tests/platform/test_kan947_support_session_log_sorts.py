"""KAN-947 (FR-UI-01; Anto's U-10: every column on every grid sorts) — the
support-session log sorts by its worked-out columns too, on the server:

- `state` («Stand») in the order a session passes it: running, ended by the
  staff member, by the user, timed out — a timeout the nightly job has not
  closed yet included (`state_of`);
- `staffName` («Nexotec-Support»), `targetUserName` («Benutzer») and
  `dealershipName` («Betrieb») as the cells show them, in the word order
  (ADR-190: case ignored, «Ä» beside «A»).

Each walk pages one row at a time, so every cursor carries the value its row
was ordered by; empty values do not occur (every session names both people
and its Betrieb)."""

import datetime as dt
import uuid

import pytest
from sqlalchemy import update

from app.platform.identity.models.support_session import SupportSession
from app.platform.organisation.models.dealership import PLATFORM_DEALERSHIP_ID
from tests.identity_support import (
    PasswordLogin,
    cookie_headers,
    create_dealership,
    create_user,
    platform_admin_headers,
)
from tests.platform_tenant_support import create_staff
from tests.text_sort_support import text_sort_order

REASON = "Die Offerte druckt das Logo nicht — Ticket 4712."
LOG = "/v1/platform/support-sessions"


@pytest.fixture()
def login(client, mailbox) -> PasswordLogin:
    return PasswordLogin(client, mailbox)


def _staff_headers(staff: dict, tenant_id: str | None = None) -> dict[str, str]:
    return platform_admin_headers(
        tenant_id=uuid.UUID(tenant_id) if tenant_id else PLATFORM_DEALERSHIP_ID, user_id=uuid.UUID(staff["id"])
    )


def _start(client, staff, dealership, target) -> str:
    response = client.post(
        LOG,
        json={"targetUserId": target["id"], "reason": REASON},
        headers={**_staff_headers(staff, dealership), "Idempotency-Key": str(uuid.uuid4())},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _end(client, headers, session_id) -> None:
    response = client.post(f"{LOG}/{session_id}/end", headers={**headers, "Idempotency-Key": str(uuid.uuid4())})
    assert response.status_code == 200, response.text


@pytest.fixture()
def scene(client, login, db_session):
    """Four sessions in three Betriebe, one in each state, each with its own
    staff member and user. The names differ in case and umlauts, so the word
    order and the byte order disagree."""

    zentrum = create_dealership(client, legalName="Zentrum Garage AG")
    aegerital = create_dealership(client, legalName="Ägerital Auto AG")
    bern = create_dealership(client, legalName="Ignored Legal AG", tradeName="Bern Motors")
    petra = create_staff(client, firstName="Petra", lastName="Support")
    anna = create_staff(client, firstName="anna", lastName="Hilfe")
    zora = create_staff(client, firstName="Zora", lastName="Kunde")
    users = {
        "zoe": create_user(client, zentrum, firstName="Zoë", lastName="Ziegler", isDealerManager=False),
        "oskar": create_user(client, aegerital, firstName="Oskar", lastName="Öhler", isDealerManager=False),
        "bea": create_user(client, bern, firstName="bea", lastName="Brun", isDealerManager=False),
        "ueli": create_user(client, zentrum, firstName="Ueli", lastName="Ulrich", isDealerManager=False),
    }
    for user in users.values():
        login.accept_invitation(user)

    by_staff = _start(client, petra, zentrum, users["zoe"])
    _end(client, _staff_headers(petra, zentrum), by_staff)
    by_user = _start(client, anna, aegerital, users["oskar"])
    _end(client, cookie_headers(login.session_cookie(users["oskar"])), by_user)
    timed_out = _start(client, petra, bern, users["bea"])
    now = dt.datetime.now(dt.UTC)
    db_session.execute(  # expired, not closed by the nightly job yet
        update(SupportSession)
        .where(SupportSession.id == uuid.UUID(timed_out))
        .values(started_at=now - dt.timedelta(hours=5), expires_at=now - dt.timedelta(hours=4))
    )
    db_session.commit()
    running = _start(client, zora, zentrum, users["ueli"])
    assert db_session.get(SupportSession, uuid.UUID(timed_out)).ended_at is None
    return {
        "petra": petra,
        "zentrum": zentrum,
        "sessions": {"by_staff": by_staff, "by_user": by_user, "timed_out": timed_out, "running": running},
    }


def _walk(client, headers, path: str, sort: str) -> list[dict]:
    items, cursor = [], None
    while True:
        params = {"sort": sort, "limit": 1, **({"cursor": cursor} if cursor else {})}
        response = client.get(path, params=params, headers=headers)
        assert response.status_code == 200, response.text
        body = response.json()
        items += body["items"]
        cursor = body["nextCursor"]
        if cursor is None:
            return items


def test_the_state_sorts_running_then_ended_by_staff_by_the_user_then_timed_out(client, scene):
    s = scene["sessions"]
    headers = _staff_headers(scene["petra"])
    ascending = _walk(client, headers, LOG, "state:asc")
    assert [e["id"] for e in ascending] == [s["running"], s["by_staff"], s["by_user"], s["timed_out"]]
    assert [(e["active"], e["endedBy"]) for e in ascending] == [
        (True, None),
        (False, "staff"),
        (False, "user"),
        (False, "timeout"),
    ]
    descending = _walk(client, headers, LOG, "state:desc")
    assert [e["id"] for e in descending] == [s["timed_out"], s["by_user"], s["by_staff"], s["running"]]


@pytest.mark.parametrize("field", ["staffName", "targetUserName", "dealershipName"])
@pytest.mark.parametrize("direction", ["asc", "desc"])
def test_each_name_sorts_as_the_cell_shows_it_in_the_word_order(client, scene, db_session, field, direction):
    shown = [e[field] for e in _walk(client, _staff_headers(scene["petra"]), LOG, "startedAt:asc")]
    walked = [e[field] for e in _walk(client, _staff_headers(scene["petra"]), LOG, f"{field}:{direction},startedAt:asc")]
    assert walked == text_sort_order(db_session, shown, descending=direction == "desc")
    assert sorted(walked) == sorted(shown)  # every session once


def test_the_betrieb_sorts_by_its_trade_name_when_it_has_one(client, scene):
    names = [e["dealershipName"] for e in _walk(client, _staff_headers(scene["petra"]), LOG, "dealershipName:asc")]
    assert names[0] == "Ägerital Auto AG"  # «Ä» beside «A», not after «Z»
    assert names[1] == "Bern Motors"  # the trade name the cell shows, not the legal name
    assert names[2:] == ["Zentrum Garage AG", "Zentrum Garage AG"]


def test_the_betriebs_own_log_sorts_by_the_worked_out_columns_too(client, scene, login):
    """The manager's log (one Betrieb) takes the same sort fields."""

    manager = create_user(client, scene["zentrum"], firstName="Maria", lastName="Chefin")
    login.accept_invitation(manager)
    headers = cookie_headers(login.session_cookie(manager))
    path = f"/v1/dealerships/{scene['zentrum']}/support-sessions"
    s = scene["sessions"]
    assert [e["id"] for e in _walk(client, headers, path, "state:asc")] == [s["running"], s["by_staff"]]
    assert [e["targetUserName"] for e in _walk(client, headers, path, "targetUserName:desc")] == [
        "Zoë Ziegler",
        "Ueli Ulrich",
    ]


def test_a_cursor_minted_under_one_sort_is_refused_under_another(client, scene):
    headers = _staff_headers(scene["petra"])
    first = client.get(LOG, params={"sort": "state:asc", "limit": 1}, headers=headers).json()
    replayed = client.get(
        LOG, params={"sort": "staffName:asc", "limit": 1, "cursor": first["nextCursor"]}, headers=headers
    )
    assert replayed.status_code == 400, replayed.text
