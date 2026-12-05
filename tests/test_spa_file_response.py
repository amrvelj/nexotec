"""KAN-216: the SPA catch-all serves the Web Push service worker as itself.

A service worker answered with index.html (text/html) cannot register, so
push could never reach a browser on staging or production, where the API
serves the built SPA. Files Vite copies to the dist root are served as
themselves; nothing outside the dist root is reachable.

KAN-990: what a browser may keep. A file under `assets/` carries a hash of its
content in its name and is immutable for a year; index.html names the current
hashed files and is revalidated on every use; a miss is never marked."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.errors import register_error_handlers
from app.main import mount_frontend, spa_file_response

IMMUTABLE = "public, max-age=31536000, immutable"


def _dist(tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html>")
    (tmp_path / "sw.js").write_text("self.addEventListener('push', () => {})")
    (tmp_path / "favicon.svg").write_text("<svg/>")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "index-D1lJWrPv.js").write_text("console.log('app')")
    (tmp_path.parent / "secret.txt").write_text("outside")
    return tmp_path


def test_the_service_worker_is_served_as_javascript_and_never_cached(tmp_path):
    response = spa_file_response(_dist(tmp_path), "sw.js")
    assert str(response.path) == str(tmp_path / "sw.js")
    assert response.media_type in {"text/javascript", "application/javascript"}
    assert response.headers["cache-control"] == "no-cache"


def test_a_root_file_is_itself_and_every_route_is_the_spa(tmp_path):
    dist = _dist(tmp_path)
    assert str(spa_file_response(dist, "favicon.svg").path) == str(dist / "favicon.svg")
    for path in ("", "notifications", "account/notifications", "assets", "../secret.txt", "..", "index.html"):
        assert str(spa_file_response(dist, path).path) == str(dist / "index.html"), path


def _served(tmp_path) -> TestClient:
    """A bare application serving a temporary build the way `app.main` serves the real one."""
    application = FastAPI()
    register_error_handlers(application)
    mount_frontend(application, _dist(tmp_path))
    return TestClient(application)


def test_a_hashed_asset_is_immutable_for_a_year(tmp_path):
    client = _served(tmp_path)
    response = client.get("/assets/index-D1lJWrPv.js")
    assert response.status_code == 200
    assert response.headers["cache-control"] == IMMUTABLE
    # A conditional request for it is answered 304, and says the same.
    again = client.get("/assets/index-D1lJWrPv.js", headers={"If-None-Match": response.headers["etag"]})
    assert again.status_code == 304
    assert again.headers["cache-control"] == IMMUTABLE


def test_a_missing_asset_is_404_and_never_marked(tmp_path):
    response = _served(tmp_path).get("/assets/index-GONE.js")
    assert response.status_code == 404
    assert "immutable" not in response.headers.get("cache-control", "")


def test_index_html_is_revalidated_on_every_use(tmp_path):
    client = _served(tmp_path)
    for path in ("/", "/login", "/contacts/42", "/index.html"):
        response = client.get(path)
        assert response.status_code == 200, path
        assert response.text == "<!doctype html>", path
        assert response.headers["cache-control"] == "no-cache", path


def test_a_root_file_is_not_immutable(tmp_path):
    client = _served(tmp_path)
    assert "immutable" not in client.get("/favicon.svg").headers.get("cache-control", "")
    assert client.get("/sw.js").headers["cache-control"] == "no-cache"


def test_an_unknown_api_path_is_still_the_api_s_404(tmp_path):
    response = _served(tmp_path).get("/v1/nothing-here")
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/json")
    assert "cache-control" not in response.headers
