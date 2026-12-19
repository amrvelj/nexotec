"""KAN-1239: every column of the platform's connection grid sorts on the server.

`GET /v1/integrations/connections?sort=` takes one field per column of the
grid — «Betrieb» (`dealershipLabel`), name, provider, environment, status and
last verified — besides the created/updated stamps it always took. «Betrieb»
sorts by the connection's copy of its Betrieb's legal name (rule 2's
three-column pattern, `tenant_label`): written when the connection is created,
refreshed nightly by `integration.dealership_labels` through
`app.platform.public`. A platform-scoped connection has no Betrieb; it sorts
last in either direction, as every NULL does (FR-UI-01).
"""

import datetime as dt
import uuid

import pytest

from app.core.base import utcnow
from app.integration.models.connection import (
    CONNECTION_ENVIRONMENT_RANK,
    CONNECTION_STATUS_RANK,
    ConnectionEnvironment,
    ConnectionScope,
    ConnectionStatus,
    IntegrationConnection,
)
from app.integration.models.provider import IntegrationProvider
from app.integration.public import oldest_dealership_label_age_seconds, refresh_dealership_labels
from app.integration.schemas.connection import ConnectionCreate
from app.integration.services import connections as connection_service
from app.platform.organisation.models.dealership import DealerGroup, Dealership, FranchiseType
from tests.dealership_support import valid_uid
from tests.identity_support import platform_admin_headers
from tests.text_sort_support import text_sort_order

URL = "/v1/integrations/connections"


def _dealership(db_session, legal_name: str) -> Dealership:
    group = DealerGroup(name=f"Group {uuid.uuid4().hex[:6]}")
    db_session.add(group)
    db_session.flush()
    dealership = Dealership(
        dealer_group_id=group.id, legal_name=legal_name, franchise_type=FranchiseType.INDEPENDENT,
        address_street="Bahnhofstrasse", address_house_number="1", address_postal_code="8001",
        address_locality="Zürich", address_canton="ZH", phone="+41441234567", uid=valid_uid(),
    )
    db_session.add(dealership)
    db_session.commit()
    return dealership


def _provider(db_session, code: str) -> IntegrationProvider:
    provider = IntegrationProvider(
        provider_code=code, category="marketplace", display_name=code, auth_type="password",
        required_secret_slots=[], required_config_keys=[], capability_codes=[], supports_sandbox=True,
    )
    db_session.add(provider)
    db_session.commit()
    return provider


def _create(db_session, *, provider, tenant_id, name, environment, scope=ConnectionScope.TENANT) -> IntegrationConnection:
    return connection_service.create_connection(
        db_session, tenant_id=tenant_id,
        data=ConnectionCreate(
            provider_id=provider.id, display_name=name, environment=environment, config={}, scope=scope,
        ),
        actor_id=None,
    )


@pytest.fixture
def grid(db_session):
    """Four connections: two Betriebe (one named with an umlaut, so the word
    collation shows), one platform-scoped connection, each column's values
    distinct where the column allows."""

    zurich = _dealership(db_session, "Zürich Garage AG")
    arni = _dealership(db_session, "Ärni Auto AG")
    beta = _dealership(db_session, "beta Motors GmbH")
    p_b, p_a, p_c = (_provider(db_session, code) for code in ("kan1239_b", "kan1239_a", "kan1239_c"))
    rows = {
        "zurich": _create(db_session, provider=p_b, tenant_id=zurich.id, name="Delta", environment=ConnectionEnvironment.PRODUCTION),
        "arni": _create(db_session, provider=p_a, tenant_id=arni.id, name="alpha", environment=ConnectionEnvironment.SANDBOX),
        "beta": _create(db_session, provider=p_c, tenant_id=beta.id, name="Échelle", environment=ConnectionEnvironment.PRODUCTION),
        "platform": _create(
            db_session, provider=p_a, tenant_id=None, name="Charlie", environment=ConnectionEnvironment.PRODUCTION,
            scope=ConnectionScope.PLATFORM,
        ),
    }
    now = utcnow()
    for key, status, verified in (
        ("zurich", ConnectionStatus.ERROR, now - dt.timedelta(days=3)),
        ("arni", ConnectionStatus.CONNECTED, now - dt.timedelta(days=1)),
        ("beta", ConnectionStatus.DISABLED, None),
        ("platform", ConnectionStatus.EXPIRED, now - dt.timedelta(days=2)),
    ):
        rows[key].status = status
        rows[key].last_verified_at = verified
    db_session.commit()
    return {"rows": rows, "dealerships": {"zurich": zurich, "arni": arni, "beta": beta}}


def _ids(client, sort: str, *, limit: int = 100) -> list[str]:
    ids: list[str] = []
    cursor = None
    while True:
        params = {"sort": sort, "limit": str(limit)}
        if cursor:
            params["cursor"] = cursor
        response = client.get(URL, params=params, headers=platform_admin_headers())
        assert response.status_code == 200, response.text
        body = response.json()
        ids.extend(item["id"] for item in body["items"])
        cursor = body["nextCursor"]
        if not cursor:
            return ids


def _expected(rows: dict[str, IntegrationConnection], key, *, descending: bool) -> list[str]:
    with_value = [r for r in rows.values() if key(r) is not None]
    without = [r for r in rows.values() if key(r) is None]
    # Ties broken by id ascending whatever the direction (`paginate_query_sorted`).
    ordered = sorted(sorted(with_value, key=lambda r: r.id), key=key, reverse=descending)
    # NULLs last in either direction.
    return [str(r.id) for r in ordered] + [str(r.id) for r in sorted(without, key=lambda r: r.id)]


# --- the label is written and refreshed ----------------------------------------------


def test_a_connection_copies_its_betriebs_name_when_created(grid):
    rows = grid["rows"]
    assert rows["zurich"].tenant_label == "Zürich Garage AG"
    assert rows["zurich"].tenant_label_refreshed_at is not None
    assert rows["arni"].tenant_label == "Ärni Auto AG"
    assert rows["platform"].tenant_label is None and rows["platform"].tenant_label_refreshed_at is None


def test_a_connection_of_an_unknown_betrieb_keeps_no_label(db_session):
    provider = _provider(db_session, "kan1239_x")
    connection = _create(
        db_session, provider=provider, tenant_id=uuid.uuid4(), name="Ghost", environment=ConnectionEnvironment.PRODUCTION
    )
    assert connection.tenant_label is None and connection.tenant_label_refreshed_at is None


def test_the_nightly_refresh_follows_a_renamed_betrieb_without_a_version_bump(db_session, grid):
    rows, dealerships = grid["rows"], grid["dealerships"]
    zurich = rows["zurich"]
    version, stamp = zurich.version, zurich.tenant_label_refreshed_at
    dealerships["zurich"].legal_name = "Aarau Garage AG"
    db_session.commit()

    assert refresh_dealership_labels(db_session) == 1

    db_session.expire_all()
    assert zurich.tenant_label == "Aarau Garage AG"
    assert zurich.version == version
    assert zurich.tenant_label_refreshed_at >= stamp
    # A current label is only restamped; the platform row has nothing to refresh.
    assert rows["arni"].tenant_label == "Ärni Auto AG"
    assert rows["platform"].tenant_label is None
    assert oldest_dealership_label_age_seconds(db_session) is not None
    assert refresh_dealership_labels(db_session) == 0


def test_the_refresh_leaves_a_connection_naming_no_betrieb_alone(db_session):
    provider = _provider(db_session, "kan1239_y")
    connection = _create(
        db_session, provider=provider, tenant_id=uuid.uuid4(), name="Ghost", environment=ConnectionEnvironment.PRODUCTION
    )
    connection.tenant_label = "Old name"
    connection.tenant_label_refreshed_at = utcnow() - dt.timedelta(days=5)
    db_session.commit()
    stamp = connection.tenant_label_refreshed_at

    assert refresh_dealership_labels(db_session) == 0

    db_session.expire_all()
    assert connection.tenant_label == "Old name"
    assert connection.tenant_label_refreshed_at == stamp
    assert oldest_dealership_label_age_seconds(db_session) >= 5 * 86400 - 60


# --- every column sorts on the server ---------------------------------------------------


@pytest.mark.parametrize("direction", ["asc", "desc"])
def test_the_betrieb_column_sorts_by_the_label_under_the_collation_nulls_last(client, db_session, grid, direction):
    rows = grid["rows"]
    labels = [r.tenant_label for r in rows.values() if r.tenant_label is not None]
    order = text_sort_order(db_session, labels, descending=direction == "desc")
    by_label = {r.tenant_label: str(r.id) for r in rows.values() if r.tenant_label is not None}
    expected = [by_label[label] for label in order] + [str(rows["platform"].id)]

    assert _ids(client, f"dealershipLabel:{direction}") == expected
    # The keyset cursor carries the label (and the NULL) across pages.
    assert _ids(client, f"dealershipLabel:{direction}", limit=1) == expected


@pytest.mark.parametrize("direction", ["asc", "desc"])
def test_the_name_column_sorts_under_the_collation(client, db_session, grid, direction):
    rows = grid["rows"]
    order = text_sort_order(db_session, [r.display_name for r in rows.values()], descending=direction == "desc")
    by_name = {r.display_name: str(r.id) for r in rows.values()}

    assert _ids(client, f"displayName:{direction}", limit=2) == [by_name[name] for name in order]


@pytest.mark.parametrize(
    ("field", "key"),
    [
        ("providerCode", lambda r: r._provider_code),
        # KAN-1243: by rank, not by the stored code (`test_kan1243_connection_rank_sorts.py`).
        ("environment", lambda r: CONNECTION_ENVIRONMENT_RANK[r.environment]),
        ("status", lambda r: CONNECTION_STATUS_RANK[r.status]),
        ("lastVerifiedAt", lambda r: r.last_verified_at),
    ],
)
@pytest.mark.parametrize("direction", ["asc", "desc"])
def test_each_further_column_sorts_on_the_server(client, db_session, grid, field, key, direction):
    rows = grid["rows"]
    codes = {p.id: p.provider_code for p in db_session.query(IntegrationProvider).all()}
    for row in rows.values():
        row._provider_code = codes[row.provider_id]

    expected = _expected(rows, key, descending=direction == "desc")

    assert _ids(client, f"{field}:{direction}") == expected
    assert _ids(client, f"{field}:{direction}", limit=1) == expected


def test_an_unknown_sort_field_is_still_refused(client, grid):
    response = client.get(URL, params={"sort": "tenantId:asc"}, headers=platform_admin_headers())
    assert response.status_code == 422
    assert "dealershipLabel" in response.json()["error"]["details"]["allowed"]


# --- the search runs on the server (KAN-1239 criterion 3) ------------------------------------


def _search(client, q: str, *, sort: str | None = None, limit: int = 100) -> tuple[list[str], int]:
    ids: list[str] = []
    cursor = None
    total = None
    while True:
        params = {"q": q, "limit": str(limit)}
        if sort:
            params["sort"] = sort
        if cursor:
            params["cursor"] = cursor
        response = client.get(URL, params=params, headers=platform_admin_headers())
        assert response.status_code == 200, response.text
        body = response.json()
        total = body["total"] if total is None else total
        ids.extend(item["id"] for item in body["items"])
        cursor = body["nextCursor"]
        if not cursor:
            return ids, total


def test_the_response_carries_the_betrieb_label(client, grid):
    rows = grid["rows"]
    items = {item["id"]: item for item in client.get(URL, headers=platform_admin_headers()).json()["items"]}
    assert items[str(rows["zurich"].id)]["tenantLabel"] == "Zürich Garage AG"
    assert items[str(rows["platform"].id)]["tenantLabel"] is None


def test_the_search_matches_the_name_case_insensitively(client, grid):
    rows = grid["rows"]
    assert _search(client, "ÉCHELLE") == ([str(rows["beta"].id)], 1)
    assert _search(client, "elt") == ([str(rows["zurich"].id)], 1)


def test_the_search_matches_the_providers_code_and_name(client, db_session, grid):
    rows = grid["rows"]
    ids, total = _search(client, "kan1239_A", sort="createdAt:asc")
    assert (ids, total) == ([str(rows["arni"].id), str(rows["platform"].id)], 2)
    provider = db_session.query(IntegrationProvider).filter_by(provider_code="kan1239_c").one()
    provider.display_name = "Marktplatz Ost"
    db_session.commit()
    assert _search(client, "markt") == ([str(rows["beta"].id)], 1)


def test_the_search_matches_the_betriebs_label(client, grid):
    rows = grid["rows"]
    assert _search(client, "ärni") == ([str(rows["arni"].id)], 1)
    assert _search(client, "garage ag") == ([str(rows["zurich"].id)], 1)


def test_a_blank_search_filters_nothing(client, grid):
    assert len(_search(client, "   ")[0]) == 4
    assert len(_search(client, "")[0]) == 4


def test_like_wildcards_in_the_search_are_matched_literally(client, db_session, grid):
    rows = grid["rows"]
    # `_` would match any character and `%` anything: "kan1239_" names all three providers either way,
    # so the literal test is on names that differ only there.
    rows["zurich"].display_name = "100% Delta"
    rows["arni"].display_name = "alpha_1"
    db_session.commit()
    assert _search(client, "%") == ([str(rows["zurich"].id)], 1)
    assert _search(client, "a_1") == ([str(rows["arni"].id)], 1)
    assert _search(client, "a%1")[0] == []


@pytest.mark.parametrize("direction", ["asc", "desc"])
def test_the_search_combines_with_the_sort_paging_and_count(client, db_session, grid, direction):
    rows = grid["rows"]
    # "ag" is in two Betrieb labels («Zürich Garage AG», «Ärni Auto AG») and in no other column.
    matching = [rows["zurich"], rows["arni"]]
    order = text_sort_order(db_session, [r.tenant_label for r in matching], descending=direction == "desc")
    by_label = {r.tenant_label: str(r.id) for r in matching}
    expected = [by_label[label] for label in order]

    assert _search(client, " ag ", sort=f"dealershipLabel:{direction}", limit=1) == (expected, 2)


# KAN-477: the endpoint was touched (KAN-1239), so its two snake_case filters gain their camelCase
# names; the snake_case ones shipped first keep working, hidden from the schema.
@pytest.mark.parametrize(
    ("camel", "legacy"), [("tenantId", "tenant_id"), ("providerCode", "provider_code")]
)
def test_the_tenant_and_provider_filters_answer_to_both_spellings(client, grid, camel, legacy):
    rows, dealerships = grid["rows"], grid["dealerships"]
    value = str(dealerships["arni"].id) if camel == "tenantId" else "kan1239_c"
    expected = [str(rows["arni"].id)] if camel == "tenantId" else [str(rows["beta"].id)]
    for name in (camel, legacy):
        response = client.get(URL, params={name: value}, headers=platform_admin_headers())
        assert response.status_code == 200, response.text
        assert [item["id"] for item in response.json()["items"]] == expected, name


def test_the_camel_case_filter_wins_over_the_legacy_one(client, grid):
    rows, dealerships = grid["rows"], grid["dealerships"]
    params = {"tenantId": str(dealerships["arni"].id), "tenant_id": str(dealerships["zurich"].id)}
    response = client.get(URL, params=params, headers=platform_admin_headers())
    assert [item["id"] for item in response.json()["items"]] == [str(rows["arni"].id)]


def test_only_the_camel_case_names_are_in_the_schema():
    from app.main import app

    operation = app.openapi()["paths"]["/v1/integrations/connections"]["get"]
    names = {p["name"] for p in operation["parameters"] if p["in"] == "query"}
    assert {"tenantId", "providerCode"} <= names
    assert not {"tenant_id", "provider_code"} & names
