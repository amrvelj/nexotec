import pytest

SHA = "0123456789abcdef0123456789abcdef01234567"


def test_healthz(client, monkeypatch):
    monkeypatch.delenv("RENDER_GIT_COMMIT", raising=False)
    response = client.get("/v1/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_healthz_names_the_commit_render_deployed(client, monkeypatch):
    """KAN-1171: the drives' robot (.github/workflows/drives.yml) waits until staging names the merge."""

    monkeypatch.setenv("RENDER_GIT_COMMIT", SHA)
    response = client.get("/v1/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "commit": SHA}


@pytest.mark.parametrize("value", ["", "main", SHA[:7], SHA.upper(), SHA + "\n", "x" * 40])
def test_healthz_shows_nothing_but_a_full_sha(client, monkeypatch, value):
    monkeypatch.setenv("RENDER_GIT_COMMIT", value)
    assert client.get("/v1/healthz").json() == {"status": "ok"}


def test_healthz_names_no_commit_in_production(client, monkeypatch):
    """The review of KAN-1171: an unauthenticated reply in production names no exact version."""

    from app.core.deployment_environment import DeploymentEnvironment
    from app.platform import health

    monkeypatch.setenv("RENDER_GIT_COMMIT", SHA)
    monkeypatch.setattr(health, "current_deployment_environment", lambda: DeploymentEnvironment.PRODUCTION)
    assert client.get("/v1/healthz").json() == {"status": "ok"}
