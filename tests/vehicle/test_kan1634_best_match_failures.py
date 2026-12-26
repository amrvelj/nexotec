"""KAN-1634: a failed best-match call says what failed. Only a provider
answer without a match reads `no_best_match` («keine Übereinstimmung
gefunden»); a 403 is `not_entitled` («Abfrage vom Anbieter abgelehnt»), a
connection without its client id `provider_not_configured`, an outage, a
timeout or an open breaker `provider_unavailable`."""

import uuid
from decimal import Decimal

import pytest

from app.core.errors import UnprocessableEntityError
from app.integration.adapters.auto_i_dat_mock import MockAutoIDatAdapter
from app.integration.errors import ProviderTransportError
from app.integration.public import (
    ProviderConfigurationError,
    ProviderNotEntitledError,
    ProviderRequestError,
    ProviderTimeoutError,
)
from app.integration.services.resilience import CircuitOpenError
from app.vehicle.services import identification as svc
from app.vehicle.services.identification_types import NewPriceSource
from tests.postgres_only import NEEDS_ITS_OWN_CONNECTION
from tests.vehicle.test_vehicle_identification import _bearer, _connected_tenant


def _failing(exc: Exception):
    def find_best_match(self, **_kwargs):
        raise exc

    return find_best_match


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        (KeyError("no vehicle"), "no_best_match"),
        (ProviderRequestError("FahrzeugeMatch: HTTP 422", http_status=422), "no_best_match"),
        (ProviderNotEntitledError("FahrzeugeMatch"), "not_entitled"),
        (ProviderConfigurationError("The connection has no clientId."), "provider_not_configured"),
        (ProviderTimeoutError("ReadTimeout"), "provider_unavailable"),
        (ProviderTransportError("ConnectError"), "provider_unavailable"),
        (CircuitOpenError(uuid.uuid4()), "provider_unavailable"),
    ],
    ids=["no-match", "request-refused", "declined-403", "not-configured", "timeout", "transport", "breaker-open"],
)
def test_a_failed_best_match_names_what_failed(db_session, monkeypatch, failure, reason):
    tenant_id = _connected_tenant(db_session, seed=False)
    monkeypatch.setattr(MockAutoIDatAdapter, "find_best_match", _failing(failure))

    with pytest.raises(UnprocessableEntityError) as refused:
        svc.propose_best_match(
            db_session, tenant_id=tenant_id, actor_id=None, type_approval_number="2CD456",
            new_price=Decimal(48900), new_price_source=NewPriceSource.DOCUMENT,
        )

    assert refused.value.details == {"reason": reason}


@NEEDS_ITS_OWN_CONNECTION
def test_a_declined_best_match_reaches_the_screen_as_declined_not_as_no_match(client, db_session, monkeypatch):
    tenant_id = _connected_tenant(db_session, seed=False)
    monkeypatch.setattr(MockAutoIDatAdapter, "find_best_match", _failing(ProviderNotEntitledError("FahrzeugeMatch")))

    response = client.get(
        "/v1/vehicle-identification/best-match",
        params={"typeApprovalNumber": "2CD456", "newPrice": "48900", "newPriceSource": "document"},
        headers=_bearer(tenant_id),
    )

    assert response.status_code == 422, response.text
    assert response.json()["error"]["details"]["reason"] == "not_entitled"
