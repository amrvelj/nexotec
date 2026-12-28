"""KAN-1799 — «Verbindung testen» answers in words for every provider the gateway knows.

`gateway.test_connection` knew AI and messaging connections (they check themselves) and
marketplaces (refused); every other connection got the vehicle-data access check,
`fetch_captions("de")`. A mail connection (`calendar_mail`) has no such method, so its test was an
unhandled `AttributeError`: an HTTP 500, and the dealer learned nothing.

A mail connection proves itself where it is used — the sign-in that grants the mailbox and the
send — and has no read that checks it without a user's grant, so its test is refused in words,
as a marketplace's is: a 409 with `details.reason` `connection_test_not_available`, nothing
logged, the connection untouched.

The second test goes over every provider registered with the gateway, with no credentials
stored: none of them may end in an unhandled error. A provider registered later fails
`test_every_registered_provider_is_named_here` until it is named here with its category.
"""

import uuid

import pytest
from fastapi.testclient import TestClient

import app.main  # noqa: F401  — registers every adapter with the gateway
from app.core.auth import AccessRole, create_access_token
from app.integration.adapters.mail_base import MAIL_CATEGORY
from app.integration.models.call_log import IntegrationCallLog
from app.integration.models.connection import (
    ConnectionEnvironment,
    ConnectionScope,
    ConnectionStatus,
    IntegrationConnection,
)
from app.integration.models.provider import IntegrationProvider
from app.integration.schemas.connection import ConnectionCreate
from app.integration.services import connections as connection_service
from app.integration.services import gateway
from app.main import app as fastapi_app
from tests.token_support import dealer_group_of

# Every provider code the gateway builds an adapter for, with the category its seed gives it.
CATEGORY_OF = {
    "anthropic": "ai",
    "azure_openai": "ai",
    "mistral": "ai",
    "openai": "ai",
    "auto_i_dat": "vehicle_data",
    "auto_i_dat_mock": "vehicle_data",
    "autoscout24": "marketplace",
    "google_business_profile": "marketplace",
    "google_workspace_mail": MAIL_CATEGORY,
    "microsoft_365_mail": MAIL_CATEGORY,
    "meta_whatsapp": "messaging",
    "twilio": "messaging",
}


def _connection(db_session, *, provider_code: str, category: str) -> IntegrationConnection:
    provider = IntegrationProvider(
        provider_code=provider_code,
        category=category,
        display_name=f"Provider {provider_code}",
        auth_type="oauth2",
        required_secret_slots=[],
        capability_codes=[],
    )
    db_session.add(provider)
    db_session.commit()
    # A mailbox's and the Business Profile's connection is Nexotec's own, held once by the platform.
    platform = category == MAIL_CATEGORY or provider_code == "google_business_profile"
    return connection_service.create_connection(
        db_session,
        tenant_id=None if platform else uuid.uuid4(),
        data=ConnectionCreate(
            provider_id=provider.id,
            display_name=f"Connection {provider_code}",
            environment=ConnectionEnvironment.SANDBOX,
            scope=ConnectionScope.PLATFORM if platform else ConnectionScope.TENANT,
            config={},
        ),
        actor_id=uuid.uuid4(),
    )


def _test(connection: IntegrationConnection):
    # The shared `client` fixture re-raises server exceptions; this one answers the 500 a dealer sees.
    http = TestClient(fastapi_app, raise_server_exceptions=False)
    # Nexotec's staff test a platform connection; a Betrieb's own is tested by its manager.
    if connection.tenant_id is None:
        tid = uuid.uuid4()
        token = create_access_token(
            user_id=uuid.uuid4(),
            tenant_id=tid,
            group_id=dealer_group_of(str(tid)),
            roles=frozenset({AccessRole.PLATFORM_ADMIN}),
            is_dealer_manager=False,
        )
    else:
        token = create_access_token(
            user_id=uuid.uuid4(),
            tenant_id=connection.tenant_id,
            group_id=dealer_group_of(str(connection.tenant_id)),
            roles=frozenset(),
            is_dealer_manager=True,
        )
    return http.post(f"/v1/integrations/connections/{connection.id}/test", headers={"Authorization": f"Bearer {token}"})


@pytest.mark.parametrize("provider_code", ["microsoft_365_mail", "google_workspace_mail"])
def test_testing_a_mail_connection_is_refused_in_words_not_a_500(client, db_session, provider_code):
    connection = _connection(db_session, provider_code=provider_code, category=MAIL_CATEGORY)

    response = _test(connection)

    assert response.status_code == 409, response.text
    error = response.json()["error"]
    assert error["details"]["reason"] == "connection_test_not_available"
    assert f"Provider {provider_code}" in error["message"]
    db_session.refresh(connection)
    assert connection.status == ConnectionStatus.NOT_CONFIGURED  # untouched
    assert connection.last_error is None
    assert db_session.query(IntegrationCallLog).filter_by(connection_id=connection.id).count() == 0


def test_every_registered_provider_is_named_here():
    assert sorted(gateway._ADAPTER_FACTORIES) == sorted(CATEGORY_OF)


@pytest.mark.parametrize("provider_code", sorted(CATEGORY_OF))
def test_no_registered_provider_ends_its_test_in_an_unhandled_error(client, db_session, provider_code):
    connection = _connection(db_session, provider_code=provider_code, category=CATEGORY_OF[provider_code])

    response = _test(connection)

    assert response.status_code in (200, 409), response.text
    if response.status_code == 409:
        assert response.json()["error"]["details"]["reason"] == "connection_test_not_available"
