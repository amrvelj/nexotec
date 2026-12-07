"""KAN-962 PR-1: scripts/dev/staging-session signs a test Betrieb user in and writes a Playwright
storage state - for staging or a loopback address only, never printing the password or the cookie."""

import http.server
import importlib.machinery
import importlib.util
import json
import os
import pathlib
import stat
import threading

import pytest

from scripts import seed_test_betrieb

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _helper():
    path = ROOT / "scripts" / "dev" / "staging-session"
    loader = importlib.machinery.SourceFileLoader("staging_session", str(path))
    spec = importlib.util.spec_from_loader("staging_session", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


session = _helper()


@pytest.mark.parametrize(
    "url",
    [
        "https://dms-staging-tb9w.onrender.com",
        "https://dms-staging-tb9w.onrender.com/",
        "http://localhost:8000",
        "http://127.0.0.1:5173",
    ],
)
def test_staging_and_loopback_are_accepted(url):
    assert session.base_url_refusal(url) is None


@pytest.mark.parametrize(
    "url",
    [
        "https://dms.nexotec.ch",
        "http://dms-staging-tb9w.onrender.com",
        "https://dms-staging-tb9w.onrender.com.evil.example",
        "https://dms-staging-tb9w.onrender.com/v1",
        "https://evil.example/?https://dms-staging-tb9w.onrender.com",
        "ftp://localhost",
        "https://dms-staging-tb9w.onrender.com?x=1",
        "https://dms-staging-tb9w.onrender.com/#top",
        "https://someone@dms-staging-tb9w.onrender.com",
        "http://user:pw@localhost:8000",
    ],
)
def test_every_other_base_url_is_refused(url):
    assert session.base_url_refusal(url) is not None


def test_the_helpers_addresses_are_the_seeds():
    assert session.EMAILS == {spec.key.lower(): spec.email for spec in seed_test_betrieb.USERS}


def test_the_storage_state_holds_the_session_cookie_as_the_api_sets_it():
    state = session.storage_state(
        ["dms_session=abc.def; HttpOnly; Max-Age=3600; Path=/; SameSite=strict; Secure"],
        "https://dms-staging-tb9w.onrender.com",
    )
    assert state == {
        "cookies": [
            {
                "name": "dms_session",
                "value": "abc.def",
                "domain": "dms-staging-tb9w.onrender.com",
                "path": "/",
                "expires": -1,
                "httpOnly": True,
                "secure": True,
                "sameSite": "Strict",
            }
        ],
        "origins": [],
    }


def test_a_refused_base_url_exits_2_before_reading_any_password(monkeypatch, capsys):
    monkeypatch.delenv("DMS_TEST_BETRIEB_SELLER_PASSWORD", raising=False)
    assert session.main(["seller", "--base-url", "https://dms.nexotec.ch"]) == 2
    assert "not staging" in capsys.readouterr().err


def test_a_missing_password_exits_2(monkeypatch, capsys):
    monkeypatch.delenv("DMS_TEST_BETRIEB_SELLER_PASSWORD", raising=False)
    assert session.main(["seller"]) == 2
    assert "DMS_TEST_BETRIEB_SELLER_PASSWORD is not set" in capsys.readouterr().err


class _FakeLogin(http.server.BaseHTTPRequestHandler):
    """Answers POST /v1/auth/login like the API: the cookie for the right password, 401 otherwise."""

    expected: tuple[str, str] = ("", "")
    mfa_required = False

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path != "/v1/auth/login" or (body["email"], body["password"]) != self.expected:
            self.send_response(401)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Set-Cookie", "dms_session=tok-123; HttpOnly; Path=/; SameSite=strict; Secure")
        self.end_headers()
        self.wfile.write(json.dumps({"mfaRequired": self.mfa_required}).encode())

    def log_message(self, *args):
        pass


@pytest.fixture()
def fake_api(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    server = http.server.HTTPServer(("127.0.0.1", 0), _FakeLogin)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()
    _FakeLogin.mfa_required = False


def test_a_sign_in_writes_an_owner_only_storage_state_and_prints_no_secret(fake_api, monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("DMS_TEST_BETRIEB_TECHNICIAN_PASSWORD", "garage-copper-meadow-2026")
    _FakeLogin.expected = (session.EMAILS["technician"], "garage-copper-meadow-2026")
    out = tmp_path / "state.json"

    assert session.main(["technician", "--base-url", fake_api, "--out", str(out)]) == 0

    assert stat.S_IMODE(os.stat(out).st_mode) == 0o600
    assert json.loads(out.read_text())["cookies"][0]["value"] == "tok-123"
    printed = capsys.readouterr()
    assert "tok-123" not in printed.out + printed.err
    assert "garage-copper-meadow-2026" not in printed.out + printed.err


def test_a_wrong_password_exits_1_and_writes_nothing(fake_api, monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("DMS_TEST_BETRIEB_MANAGER_PASSWORD", "garage-wrong-guess-2026")
    _FakeLogin.expected = (session.EMAILS["manager"], "garage-lantern-orbit-2026")
    out = tmp_path / "state.json"

    assert session.main(["manager", "--base-url", fake_api, "--out", str(out)]) == 1

    assert not out.exists()
    assert "refused (HTTP 401)" in capsys.readouterr().err


def test_a_second_factor_asked_for_exits_1(fake_api, monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("DMS_TEST_BETRIEB_MANAGER_PASSWORD", "garage-lantern-orbit-2026")
    _FakeLogin.expected = (session.EMAILS["manager"], "garage-lantern-orbit-2026")
    _FakeLogin.mfa_required = True
    out = tmp_path / "state.json"

    assert session.main(["manager", "--base-url", fake_api, "--out", str(out)]) == 1

    assert not out.exists()
    assert "second factor" in capsys.readouterr().err
