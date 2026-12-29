"""KAN-1504 (ADR-519; slice 10, ticket AS10-01): online booking's public surface, through the API.

- Check 1102: a wrong code answers «not found»; so does Zürich's code for a Betrieb without the module,
  and for a location set inactive — and every other refusal (a malformed code, a Betrieb being set up,
  suspended or offboarded, a module that ended) answers the very same status, code, body and headers.
- Check 1153: a public call carrying a dead staff cookie (or bearer) is answered like any other, and a
  live one is not counted as activity: the session's last activity and idle end do not move.
- A public answer is never cached, sends no referrer and holds nothing but what the caller typed.

Check 1152 (no id on a public route; every route without a principal listed) is
`tests/architecture/test_public_routes_have_no_principal.py`.
"""

import datetime as dt
import uuid

import pytest
from sqlalchemy import select, update

from app.core.auth import decode_token_claims
from app.core.permissions import ModuleCode
from app.platform.identity.models.auth_session import AuthSession
from app.platform.identity.services import auth_sessions
from app.platform.organisation.models.dealership import Dealership, DealershipStatus, Location, new_public_page_code
from app.platform.organisation.models.module_entitlement import ModuleEntitlement
from tests.identity_support import PasswordLogin, cookie_headers, create_dealership, create_user

# Headers that differ between any two responses whatever they answer.
_PER_RESPONSE = {"date", "x-correlation-id", "traceparent", "server-timing"}


def _grant(db_session, dealership_id: str, module: ModuleCode = ModuleCode.AFTERSALES) -> None:
    db_session.add(ModuleEntitlement(dealership_id=uuid.UUID(dealership_id), module=module))
    db_session.commit()


def _code_of(db_session, dealership_id: str) -> str:
    db_session.expire_all()
    return db_session.scalars(
        select(Location.public_page_code).where(Location.tenant_id == uuid.UUID(dealership_id))
    ).one()


def _shape(response) -> tuple[int, object, dict[str, str]]:
    headers = {name: value for name, value in response.headers.items() if name.lower() not in _PER_RESPONSE}
    return response.status_code, response.json(), headers


@pytest.fixture()
def zurich(client, db_session) -> str:
    """«Garage Musterbetrieb AG» in Zürich, trading, holding Aftersales."""

    dealership_id = create_dealership(client)
    _grant(db_session, dealership_id)
    return dealership_id


def test_the_pages_code_opens_the_probe_and_the_answer_is_what_was_typed(client, db_session, zurich):
    code = _code_of(db_session, zurich)

    response = client.get(f"/v1/public/booking/{code}")

    assert response.status_code == 200, response.text
    assert response.json() == {"pageCode": code}
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["referrer-policy"] == "no-referrer"


def test_check_1102_every_refusal_is_the_same_not_found(client, db_session, zurich):
    code = _code_of(db_session, zurich)
    wrong = client.get(f"/v1/public/booking/{new_public_page_code()}")
    assert wrong.status_code == 404
    assert (wrong.json()["error"]["code"], wrong.json()["error"]["message"]) == ("not_found", "Not found.")
    expected = _shape(wrong)

    def refused(path_code: str, why: str) -> None:
        assert _shape(client.get(f"/v1/public/booking/{path_code}")) == expected, why

    # Malformed: too short, too long, outside the alphabet — judged before any query, the same answer.
    for malformed in ("abc", code + "A", code[:-1] + "~", code[:-1] + "%C3%A9", "%20" * 22):
        refused(malformed, malformed)

    # Zürich's code for a Betrieb without the module.
    sales_only = create_dealership(client)
    _grant(db_session, sales_only, ModuleCode.SALES)
    refused(_code_of(db_session, sales_only), "without aftersales")

    # A Betrieb that is not open.
    for status in (DealershipStatus.PENDING_ONBOARDING, DealershipStatus.SUSPENDED, DealershipStatus.OFFBOARDED):
        db_session.execute(update(Dealership).where(Dealership.id == uuid.UUID(zurich)).values(status=status))
        db_session.commit()
        refused(code, status.value)
    db_session.execute(
        update(Dealership).where(Dealership.id == uuid.UUID(zurich)).values(status=DealershipStatus.ACTIVE)
    )
    db_session.commit()
    assert client.get(f"/v1/public/booking/{code}").status_code == 200

    # The module ended.
    db_session.execute(
        update(ModuleEntitlement)
        .where(ModuleEntitlement.dealership_id == uuid.UUID(zurich))
        .values(valid_to=dt.datetime.now(dt.UTC) - dt.timedelta(minutes=1))
    )
    db_session.commit()
    refused(code, "module ended")
    db_session.execute(
        update(ModuleEntitlement).where(ModuleEntitlement.dealership_id == uuid.UUID(zurich)).values(valid_to=None)
    )
    db_session.commit()
    assert client.get(f"/v1/public/booking/{code}").status_code == 200

    # Zürich's location set inactive.
    db_session.execute(update(Location).where(Location.tenant_id == uuid.UUID(zurich)).values(is_active=False))
    db_session.commit()
    refused(code, "location inactive")


@pytest.fixture()
def login(client, mailbox) -> PasswordLogin:
    return PasswordLogin(client, mailbox)


def _session_row(db_session, token: str) -> AuthSession:
    db_session.expire_all()
    row = db_session.get(AuthSession, uuid.UUID(decode_token_claims(token)["sid"]))
    assert row is not None
    return row


def test_check_1153_a_dead_staff_cookie_is_answered_like_any_other_call(client, db_session, login, zurich):
    code = _code_of(db_session, zurich)
    anna = create_user(client, zurich)
    token = login.session_cookie(anna)
    auth_sessions.revoke(db_session, _session_row(db_session, token), reason="test")
    db_session.commit()
    assert client.get("/v1/auth/me", headers=cookie_headers(token)).status_code == 401  # dead behind the door

    plain = _shape(client.get(f"/v1/public/booking/{code}"))
    assert _shape(client.get(f"/v1/public/booking/{code}", headers=cookie_headers(token))) == plain
    assert _shape(client.get(f"/v1/public/booking/{code}", headers={"Authorization": f"Bearer {token}"})) == plain
    # A refusal too: the same «not found», never the guard's 401.
    wrong = new_public_page_code()
    assert _shape(client.get(f"/v1/public/booking/{wrong}", headers=cookie_headers(token))) == _shape(
        client.get(f"/v1/public/booking/{wrong}")
    )


def test_check_1153_an_archived_betriebs_cookie_is_answered_like_any_other_call(client, db_session, login, zurich):
    """The archive gate's front door too: an offboarded Betrieb's cookie is 404 behind it, never here."""

    code = _code_of(db_session, zurich)
    archived = create_dealership(client)
    bruno = create_user(client, archived)
    token = login.session_cookie(bruno)
    db_session.execute(
        update(Dealership).where(Dealership.id == uuid.UUID(archived)).values(status=DealershipStatus.OFFBOARDED)
    )
    db_session.commit()
    assert client.get("/v1/auth/me", headers=cookie_headers(token)).status_code == 404

    assert _shape(client.get(f"/v1/public/booking/{code}", headers=cookie_headers(token))) == _shape(
        client.get(f"/v1/public/booking/{code}")
    )


def test_check_1153_a_live_staff_cookie_is_not_counted_as_activity(client, db_session, login, zurich):
    code = _code_of(db_session, zurich)
    anna = create_user(client, zurich)
    token = login.session_cookie(anna)
    row = _session_row(db_session, token)
    # Ten minutes without activity: any request the guard judged would now extend the idle end.
    earlier = row.last_seen_at - dt.timedelta(minutes=10)
    db_session.execute(
        update(AuthSession)
        .where(AuthSession.id == row.id)
        .values(last_seen_at=earlier, idle_expires_at=row.idle_expires_at - dt.timedelta(minutes=10))
    )
    db_session.commit()
    before = _session_row(db_session, token)
    stamps = (before.last_seen_at, before.idle_expires_at)

    for headers in (cookie_headers(token), {"Authorization": f"Bearer {token}"}):
        assert client.get(f"/v1/public/booking/{code}", headers=headers).status_code == 200
        assert client.get(f"/v1/public/booking/{new_public_page_code()}", headers=headers).status_code == 404
    after = _session_row(db_session, token)
    assert (after.last_seen_at, after.idle_expires_at) == stamps

    # The control: the same cookie behind the door is activity, so the test would have seen a touch.
    assert client.get("/v1/auth/me", headers=cookie_headers(token)).status_code == 200
    touched = _session_row(db_session, token)
    assert touched.last_seen_at > stamps[0]
