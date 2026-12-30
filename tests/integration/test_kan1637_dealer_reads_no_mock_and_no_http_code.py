"""KAN-1637 (ADR-502), cut from KAN-1336 point 5: what a dealer manager
reads about their connections.

- On a production deployment the demo provider (`auto_i_dat_mock`) does not
  exist for a dealer: not in the catalogue, not among the connections, not on
  the status page, in no expiry notice, not connectable. Development, tests and
  the staging demo keep it, and Nexotec staff see it everywhere.
- What a provider answered (its HTTP status, its error name) is for Nexotec
  staff; a dealer reads the outcome.
- A test that passes clears the last failure; a failure's kind is what the
  adapters' refusals say it is, a reached limit never «wrong credentials».
"""

import datetime as dt
import uuid

import pytest

from app.core.config import get_settings
from app.integration.adapters.auto_i_dat_mock import MockAutoIDatAdapter
from app.integration.models.connection import (
    ConnectionEnvironment,
    ConnectionScope,
    ConnectionStatus,
    IntegrationConnection,
)
from app.integration.models.entitlement import IntegrationEntitlementProbe, ProbeOutcome
from app.integration.models.provider import IntegrationProvider
from app.integration.public import IntegrationStatusProvider
from app.integration.services import gateway, notifications, resilience
from tests.identity_support import platform_admin_headers
from tests.integration.test_integration_idempotency import _manager_token
from tests.response_text import without_ids_and_times

NOW = dt.datetime(2026, 12, 27, 10, 0, tzinfo=dt.UTC)
_NOT_PRODUCTION = ("development", "test", "staging")


@pytest.fixture(autouse=True)
def _closed_circuits():
    yield
    for connection_id in list(resilience._CIRCUITS):
        resilience.reset_circuit(connection_id)


@pytest.fixture
def deployment(monkeypatch):
    return lambda name: monkeypatch.setattr(get_settings(), "environment", name)


def _provider(db_session, code: str, name: str) -> IntegrationProvider:
    provider = IntegrationProvider(
        provider_code=code, category="vehicle_data", display_name=name, auth_type="none",
        required_secret_slots=[], capability_codes=[],
    )
    db_session.add(provider)
    db_session.commit()
    return provider


def _connection(db_session, provider, tenant_id, **fields) -> IntegrationConnection:
    row = IntegrationConnection(
        **{
            "tenant_id": tenant_id, "provider_id": provider.id, "scope": ConnectionScope.TENANT,
            "display_name": provider.display_name, "environment": ConnectionEnvironment.SANDBOX,
            "status": ConnectionStatus.NOT_CONFIGURED, "enabled": True, **fields,
        }
    )
    db_session.add(row)
    db_session.commit()
    return row


@pytest.fixture
def betrieb(db_session):
    """A Betrieb holding both: the demo connection and a real one."""

    tenant_id = uuid.uuid4()
    mock = _connection(db_session, _provider(db_session, "auto_i_dat_mock", "auto-i-dat (mock)"), tenant_id)
    real = _connection(db_session, _provider(db_session, "auto_i_dat", "auto-i-dat"), tenant_id)
    return tenant_id, mock, real


def _manager(tenant_id) -> dict[str, str]:
    return {"Authorization": f"Bearer {_manager_token(tenant_id)}"}


def _codes(response) -> set[str]:
    assert response.status_code == 200, response.text
    return {item["providerCode"] for item in response.json()["items"]}


# --- the demo provider ----------------------------------------------------------------


# «prod» is no name of ours: it fails closed, as production (KAN-499).
@pytest.mark.parametrize("name", ["production", "prod"])
def test_on_production_no_dealer_list_names_the_demo_provider(client, db_session, betrieb, deployment, name):
    tenant_id, _mock, _real = betrieb
    deployment(name)

    providers = client.get("/v1/integrations/providers", headers=_manager(tenant_id))
    connections = client.get("/v1/integrations/connections", headers=_manager(tenant_id))
    searched = client.get("/v1/integrations/connections?q=mock", headers=_manager(tenant_id))

    assert _codes(providers) == {"auto_i_dat"}
    assert _codes(connections) == {"auto_i_dat"}
    assert connections.json()["total"] == 1
    assert (searched.json()["items"], searched.json()["total"]) == ([], 0)
    assert "mock" not in providers.text + connections.text


def test_on_production_the_demo_connection_answers_a_dealer_404_like_one_that_does_not_exist(
    client, db_session, betrieb, deployment
):
    tenant_id, mock, real = betrieb
    deployment("production")
    path, headers = f"/v1/integrations/connections/{mock.id}", _manager(tenant_id)
    versioned = {**headers, "If-Match": str(mock.version)}

    answers = [
        client.get(path, headers=headers),
        client.get(f"{path}/usage", headers=headers),
        client.post(f"{path}/test", headers=headers),
        client.post(f"{path}/disable", headers=versioned),
        client.patch(path, headers=versioned, json={"displayName": "x"}),
        client.request("DELETE", path, headers=versioned, json={"confirm": True}),
        client.post(
            "/v1/integrations/connections", headers=headers,
            json={"providerId": str(mock.provider_id), "displayName": "x", "environment": "production"},
        ),
    ]

    assert [a.status_code for a in answers] == [404] * len(answers), [a.text for a in answers]
    assert client.get(f"/v1/integrations/connections/{real.id}", headers=headers).status_code == 200


def test_on_production_no_status_item_and_no_expiry_notice_names_the_demo_provider(db_session, betrieb, deployment):
    tenant_id, mock, real = betrieb
    for row in (mock, real):
        row.expires_at = NOW + dt.timedelta(days=30)
    db_session.commit()
    deployment("production")

    items = IntegrationStatusProvider().items(db_session, dealership_id=tenant_id, now=NOW)
    notices = notifications.check_and_send_expiry_warnings(db_session, today=NOW.date())

    assert [item.params["provider"] for item in items] == ["auto-i-dat"]
    assert [notice.connection_id for notice in notices] == [real.id]


@pytest.mark.parametrize("name", _NOT_PRODUCTION)
def test_development_tests_and_the_staging_demo_keep_the_demo_provider(client, db_session, betrieb, deployment, name):
    tenant_id, _mock, _real = betrieb
    deployment(name)

    both = {"auto_i_dat", "auto_i_dat_mock"}
    assert _codes(client.get("/v1/integrations/providers", headers=_manager(tenant_id))) == both
    assert _codes(client.get("/v1/integrations/connections", headers=_manager(tenant_id))) == both
    items = IntegrationStatusProvider().items(db_session, dealership_id=tenant_id, now=NOW)
    assert {item.params["provider"] for item in items} == {"auto-i-dat", "auto-i-dat (mock)"}


def test_nexotec_staff_see_the_demo_provider_on_production_too(client, db_session, betrieb, deployment):
    tenant_id, mock, _real = betrieb
    deployment("production")
    staff = platform_admin_headers()

    both = {"auto_i_dat", "auto_i_dat_mock"}
    assert _codes(client.get("/v1/integrations/providers", headers=staff)) == both
    assert _codes(client.get(f"/v1/integrations/connections?tenantId={tenant_id}", headers=staff)) == both
    assert client.get(f"/v1/integrations/connections/{mock.id}", headers=staff).status_code == 200


# --- what a provider answered ---------------------------------------------------------


def test_a_licence_options_http_status_and_error_name_are_for_staff_only(client, db_session, betrieb):
    tenant_id, _mock, real = betrieb
    db_session.add(
        IntegrationEntitlementProbe(
            connection_id=real.id, capability_code="vin", outcome=ProbeOutcome.DECLINED, http_status=403,
            provider_error="Request was declined", probed_at=NOW,
        )
    )
    db_session.commit()
    path = f"/v1/integrations/connections/{real.id}"

    def probe(headers) -> tuple:
        [found] = client.get(path, headers=headers).json()["entitlementProbes"]
        return found["outcome"], found["httpStatus"], found["providerError"]

    assert probe(_manager(tenant_id)) == ("declined", None, None)
    assert probe(platform_admin_headers()) == ("declined", 403, "Request was declined")
    listed = client.get("/v1/integrations/connections", headers=_manager(tenant_id)).text
    # Every id and time taken out, not only the two connections': the tenant's and providers' ids and the
    # microsecond timestamps hold `403` now and then (KAN-1836).
    assert "Request was declined" not in listed and "403" not in without_ids_and_times(listed)


def test_a_test_that_passes_clears_the_last_failure(db_session, betrieb, monkeypatch):
    from app.integration.errors import ConnectionFailure, ProviderTransportError

    class _Unreachable(MockAutoIDatAdapter):
        def fetch_captions(self, lang):
            raise ProviderTransportError("The provider could not be reached (ConnectError).")

    _tenant_id, mock, _real = betrieb
    with monkeypatch.context() as patched:
        patched.setitem(gateway._ADAPTER_FACTORIES, "auto_i_dat_mock", lambda db, conn, actor, purpose: _Unreachable())
        failed = gateway.test_connection(db_session, connection=mock)
        assert (failed.status, failed.last_failure) == (ConnectionStatus.ERROR, ConnectionFailure.NO_ANSWER)

    passed = gateway.test_connection(db_session, connection=mock)

    assert (passed.status, passed.last_failure, passed.last_error) == (ConnectionStatus.CONNECTED, None, None)


def test_a_connection_that_is_switched_off_says_so(db_session, betrieb):
    _tenant_id, mock, _real = betrieb
    mock.enabled = False
    db_session.commit()

    assert gateway.test_connection(db_session, connection=mock).last_failure == "switched_off"


def test_a_test_access_on_production_says_so(db_session, betrieb, deployment):
    _tenant_id, _mock, real = betrieb
    deployment("production")

    assert gateway.test_connection(db_session, connection=real).last_failure == "test_access_only"


def test_a_reached_limit_is_never_told_as_wrong_credentials():
    """An AI provider's and Twilio's 429 and Meta's rate-limit codes are refusals like
    a wrong key; only their kind tells them apart."""

    import httpx

    from app.integration.adapters.ai_providers import OpenAiAdapter
    from app.integration.adapters.messaging_providers import MetaWhatsAppAdapter, TwilioSmsAdapter
    from app.integration.errors import ConnectionFailure, ProviderRejectedError

    def kind(refuse) -> ConnectionFailure:
        with pytest.raises(ProviderRejectedError) as caught:
            refuse()
        return caught.value.failure

    openai = OpenAiAdapter.__new__(OpenAiAdapter)
    twilio = TwilioSmsAdapter.__new__(TwilioSmsAdapter)
    meta = MetaWhatsAppAdapter.__new__(MetaWhatsAppAdapter)

    assert {
        kind(lambda: openai._raise_for_status(httpx.Response(429))),
        kind(lambda: twilio._raise_for_status(429, None)),
        kind(lambda: meta._raise_for_status(400, "130429")),
    } == {ConnectionFailure.ACCOUNT_LIMIT_REACHED}
    assert {
        kind(lambda: openai._raise_for_status(httpx.Response(401))),
        kind(lambda: twilio._raise_for_status(401, None)),
        kind(lambda: meta._raise_for_status(401, None)),
    } == {ConnectionFailure.CREDENTIALS_REFUSED}


def test_every_failure_of_a_connection_says_a_kind_of_its_own():
    """A new exception class inherits its parent's kind; only an unknown provider is «other»."""

    from app.integration.errors import ConnectionFailure, ProviderGatewayError

    def below(cls) -> set:
        return {cls, *(found for sub in cls.__subclasses__() for found in below(sub))}

    ours = {c for c in below(ProviderGatewayError) - {ProviderGatewayError} if c.__module__.startswith("app.")}
    assert {c.__name__ for c in ours if c.failure is ConnectionFailure.OTHER} == {"UnknownProviderError"}
    assert {c.failure for c in ours} == set(ConnectionFailure)


def test_the_list_hands_a_dealer_no_probes_http_status_or_error_name_field_by_field(client, db_session, betrieb):
    """KAN-1834: the list and the detail are one serializer (`api/connections.py::_connection_read`), gated by
    the caller's role alone, so the list never carries a probe's `httpStatus` or `providerError` for a dealer —
    read field by field here, not by searching the body's text."""

    tenant_id, _mock, real = betrieb
    db_session.add(
        IntegrationEntitlementProbe(
            connection_id=real.id, capability_code="vin", outcome=ProbeOutcome.DECLINED, http_status=403,
            provider_error="Request was declined", probed_at=NOW,
        )
    )
    db_session.commit()

    def probes(headers) -> list[tuple]:
        listed = client.get(f"/v1/integrations/connections?tenantId={tenant_id}", headers=headers)
        assert listed.status_code == 200, listed.text
        return [
            (p["outcome"], p["httpStatus"], p["providerError"])
            for item in listed.json()["items"]
            for p in item["entitlementProbes"]
        ]

    assert probes(_manager(tenant_id)) == [("declined", None, None)]
    assert probes(platform_admin_headers()) == [("declined", 403, "Request was declined")]


def test_an_id_holding_403_is_no_leak_of_the_status(client, db_session):
    """KAN-1834's failure, made certain: the Betrieb's random id held `403`, and the test searched the raw
    list for it. The list says no status (above); only the id did."""

    tenant_id = uuid.UUID("0f3a9c2e-c788-4031-9d2e-5a1b2c3d4e5f")
    real = _connection(db_session, _provider(db_session, "auto_i_dat", "auto-i-dat"), tenant_id)
    db_session.add(
        IntegrationEntitlementProbe(
            connection_id=real.id, capability_code="vin", outcome=ProbeOutcome.DECLINED, http_status=403,
            provider_error="Request was declined", probed_at=NOW,
        )
    )
    db_session.commit()

    listed = client.get("/v1/integrations/connections", headers=_manager(tenant_id)).text

    assert "403" in listed  # what the search of the raw text tripped over: the tenant's id
    assert "Request was declined" not in listed and "403" not in without_ids_and_times(listed)
