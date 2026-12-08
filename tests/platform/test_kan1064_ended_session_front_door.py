"""KAN-1064 — a browser holding the cookie of a session that has ended must
still be able to sign in. The session guard (`enforce_live_session`) and the
archive gate (`enforce_open_dealership`) judge the API behind the front door;
the front door itself (sign-in, its MFA step, the password reset, the
invitation) and everything outside `/v1/` (the SPA's own files) never judge
the cookie: they do not act on it, and the sign-in replaces it.

Before the fix, an ended session's cookie made `POST /v1/auth/login` answer
401 «Your session has ended», which the login screen shows as «E-Mail-Adresse
oder Passwort ist ungültig», and `GET /login` rendered the raw JSON error.
"""

import uuid

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.orm import sessionmaker

from app.core.auth import decode_token_claims
from app.core.errors import register_error_handlers
from app.db import get_db
from app.main import mount_frontend
from app.platform.identity.models.auth_session import AuthSession
from app.platform.identity.services import auth_sessions
from app.platform.identity.session_guard import enforce_live_session, enforce_open_dealership
from app.platform.organisation.models.dealership import Dealership, DealershipStatus
from tests.identity_support import PasswordLogin, cookie_headers, create_dealership, create_user

SESSION_ENDED = "Your session has ended — sign in again."


@pytest.fixture()
def login(client, mailbox) -> PasswordLogin:
    return PasswordLogin(client, mailbox)


def _end(db_session, token: str) -> None:
    db_session.expire_all()
    row = db_session.get(AuthSession, uuid.UUID(decode_token_claims(token)["sid"]))
    assert row is not None
    auth_sessions.revoke(db_session, row, reason="test")
    db_session.commit()


def _ended_cookie(client, login, db_session) -> tuple[str, dict, str]:
    dealership = create_dealership(client)
    anna = create_user(client, dealership)
    token = login.session_cookie(anna)
    _end(db_session, token)
    # The guard still refuses the API behind the door: that is unchanged.
    response = client.get("/v1/auth/me", headers=cookie_headers(token))
    assert response.status_code == 401
    assert response.json()["error"]["message"] == SESSION_ENDED
    return token, anna, dealership


def test_an_ended_sessions_cookie_does_not_block_a_new_sign_in(client, login, db_session):
    stale, anna, dealership = _ended_cookie(client, login, db_session)
    bruno = create_user(client, dealership)
    login.accept_invitation(bruno)

    for user in (anna, bruno):  # the same person again, or a colleague at the same browser
        response = client.post(
            "/v1/auth/login",
            json={"email": user["email"], "password": login.passwords[user["email"]]},
            headers=cookie_headers(stale),
        )
        assert response.status_code == 200, response.text
        fresh = response.cookies.get("dms_session")
        assert fresh is not None and fresh != stale  # the sign-in replaces the cookie
        assert client.get("/v1/auth/me", headers=cookie_headers(fresh)).status_code == 200


def test_wrong_credentials_with_an_ended_cookie_get_the_uniform_refusal(client, login, db_session):
    stale, anna, _ = _ended_cookie(client, login, db_session)
    body = {"email": anna["email"], "password": "not-the-password-at-all"}

    with_cookie = client.post("/v1/auth/login", json=body, headers=cookie_headers(stale))
    without_cookie = client.post("/v1/auth/login", json=body)

    assert with_cookie.status_code == without_cookie.status_code == 401
    assert with_cookie.json() == without_cookie.json()
    assert with_cookie.json()["error"]["message"] != SESSION_ENDED


def test_the_rest_of_the_front_door_ignores_an_ended_cookie(client, login, db_session):
    stale, anna, _ = _ended_cookie(client, login, db_session)
    headers = cookie_headers(stale)

    assert client.post("/v1/auth/password-reset/request", json={"email": anna["email"]}, headers=headers).status_code == 202
    for path, body in (
        ("/v1/auth/password-reset/confirm", {"token": "x" * 40, "password": "a-long-enough-password"}),
        ("/v1/auth/invitations/accept", {"token": "x" * 40, "password": "a-long-enough-password"}),
        ("/v1/auth/mfa/verify", {"challengeId": "x" * 40, "code": "123456"}),
        ("/v1/auth/mfa/passkey/options", {"challengeId": "x" * 40}),
        ("/v1/auth/mfa/passkey/verify", {"challengeId": "x" * 40, "credential": {}}),
    ):
        response = client.post(path, json=body, headers=headers)
        # Each route's own answer to a bad token — never the guard's.
        assert response.status_code != 401 or response.json()["error"]["message"] != SESSION_ENDED, (path, response.text)
    # Outside /v1/: not the guard's business.
    assert client.get("/.well-known/jwks.json", headers=headers).status_code == 200


def test_the_login_screen_and_the_spa_files_load_with_an_ended_cookie(client, login, db_session, engine, tmp_path):
    """The SPA is served by the same application, so the app-level guard ran
    for `GET /login` too: a bare application with the same two app-level
    dependencies serves a temporary build, as `app.main` serves the real one."""

    stale, _, _ = _ended_cookie(client, login, db_session)
    (tmp_path / "index.html").write_text("<!doctype html><title>Nexotec</title>")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "index-D1lJWrPv.js").write_text("console.log('app')")

    application = FastAPI(dependencies=[Depends(enforce_live_session), Depends(enforce_open_dealership)])
    register_error_handlers(application)
    mount_frontend(application, tmp_path)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def _db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    application.dependency_overrides[get_db] = _db
    spa = TestClient(application)
    for path in ("/login", "/", "/assets/index-D1lJWrPv.js"):
        response = spa.get(path, headers=cookie_headers(stale))
        assert response.status_code == 200, (path, response.text)
    assert "Nexotec" in spa.get("/login", headers=cookie_headers(stale)).text


def test_an_archived_betriebs_cookie_does_not_block_another_users_sign_in(client, login, db_session):
    """The archive gate (KAN-218) has the same front door: a cookie of an
    offboarded Betrieb answers 404 behind it, never at the sign-in."""

    archived = create_dealership(client)
    anna = create_user(client, archived)
    stale = login.session_cookie(anna)
    db_session.execute(update(Dealership).where(Dealership.id == uuid.UUID(archived)).values(status=DealershipStatus.OFFBOARDED))
    db_session.commit()
    assert client.get("/v1/auth/me", headers=cookie_headers(stale)).status_code == 404

    other = create_dealership(client)
    bruno = create_user(client, other)
    login.accept_invitation(bruno)
    response = client.post(
        "/v1/auth/login",
        json={"email": bruno["email"], "password": login.passwords[bruno["email"]]},
        headers=cookie_headers(stale),
    )
    assert response.status_code == 200, response.text
