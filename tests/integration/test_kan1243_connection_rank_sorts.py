"""KAN-1243: Providers › connections sorts «Status» and «Umgebung» by a rank.

«Status» ascending puts the connections that need attention first — failing,
expired, not set up — then the ones switched off on purpose, the healthy ones
last; descending is the reverse. «Umgebung» ascending is production before
sandbox. Both are ranks, not the stored English codes (which would order
connected < disabled < error < expired), and the response is unchanged.
"""

import pytest

from app.integration.models.connection import (
    ConnectionEnvironment,
    ConnectionScope,
    ConnectionStatus,
)
from app.integration.models.provider import IntegrationProvider
from app.integration.schemas.connection import ConnectionCreate
from app.integration.services import connections as connection_service
from tests.identity_support import platform_admin_headers

URL = "/v1/integrations/connections"

ATTENTION_FIRST = [
    ConnectionStatus.ERROR,
    ConnectionStatus.EXPIRED,
    ConnectionStatus.NOT_CONFIGURED,
    ConnectionStatus.DISABLED,
    ConnectionStatus.CONNECTED,
]


@pytest.fixture
def connections(db_session):
    """One platform connection per status, created in code order so that a
    sort by the stored code or by creation would give a different answer."""

    rows = {}
    for status in sorted(ConnectionStatus, key=lambda s: s.value):
        provider = IntegrationProvider(
            provider_code=f"kan1243_{status.value}", category="marketplace", display_name=status.value,
            auth_type="password", required_secret_slots=[], required_config_keys=[], capability_codes=[],
            supports_sandbox=True,
        )
        db_session.add(provider)
        db_session.commit()
        environment = ConnectionEnvironment.SANDBOX if status in (
            ConnectionStatus.CONNECTED, ConnectionStatus.ERROR
        ) else ConnectionEnvironment.PRODUCTION
        connection = connection_service.create_connection(
            db_session, tenant_id=None,
            data=ConnectionCreate(
                provider_id=provider.id, display_name=f"Verbindung {status.value}", environment=environment,
                config={}, scope=ConnectionScope.PLATFORM,
            ),
            actor_id=None,
        )
        connection.status = status
        db_session.commit()
        rows[status] = connection
    return rows


def _items(client, sort: str, *, limit: int = 100) -> list[dict]:
    items: list[dict] = []
    cursor = None
    while True:
        params = {"sort": sort, "limit": str(limit)}
        if cursor:
            params["cursor"] = cursor
        response = client.get(URL, params=params, headers=platform_admin_headers())
        assert response.status_code == 200, response.text
        body = response.json()
        items.extend(body["items"])
        cursor = body["nextCursor"]
        if not cursor:
            return items


@pytest.mark.parametrize("limit", [100, 1])
def test_status_ascending_puts_the_connections_needing_attention_first(client, connections, limit):
    assert [item["status"] for item in _items(client, "status:asc", limit=limit)] == [s.value for s in ATTENTION_FIRST]


@pytest.mark.parametrize("limit", [100, 2])
def test_status_descending_is_the_reverse(client, connections, limit):
    assert [item["status"] for item in _items(client, "status:desc", limit=limit)] == [
        s.value for s in reversed(ATTENTION_FIRST)
    ]


@pytest.mark.parametrize("limit", [100, 1])
def test_environment_ascending_is_production_before_sandbox(client, connections, limit):
    items = _items(client, "environment:asc", limit=limit)
    environments = [item["environment"] for item in items]
    assert environments == ["production"] * 3 + ["sandbox"] * 2
    # Ties keep the id order, across pages too.
    production_ids = [item["id"] for item in items[:3]]
    assert production_ids == sorted(production_ids)


def test_environment_descending_is_sandbox_first(client, connections):
    environments = [item["environment"] for item in _items(client, "environment:desc", limit=2)]
    assert environments == ["sandbox"] * 2 + ["production"] * 3


def test_the_response_still_carries_the_stored_codes(client, connections):
    item = next(i for i in _items(client, "status:asc") if i["id"] == str(connections[ConnectionStatus.ERROR].id))
    assert item["status"] == "error"
    assert item["environment"] == "sandbox"
    assert "gridStatusRank" not in item and "gridEnvironmentRank" not in item


def test_the_environment_sorts_by_its_rank_not_by_its_code():
    """`production` < `sandbox` holds alphabetically too, so the order tests above cannot tell a rank
    from the code: the sort field itself is the rank expression (ADR-392)."""

    from app.integration.api.connections import CONNECTION_SORT_FIELDS
    from app.integration.models.connection import (
        CONNECTION_ENVIRONMENT_RANK,
        IntegrationConnection,
    )

    assert CONNECTION_SORT_FIELDS["environment"] is IntegrationConnection.grid_environment_rank  # type: ignore[attr-defined]
    assert CONNECTION_SORT_FIELDS["status"] is IntegrationConnection.grid_status_rank  # type: ignore[attr-defined]
    assert sorted(CONNECTION_ENVIRONMENT_RANK, key=CONNECTION_ENVIRONMENT_RANK.__getitem__) == [
        ConnectionEnvironment.PRODUCTION,
        ConnectionEnvironment.SANDBOX,
    ]
