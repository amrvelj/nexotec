"""KAN-862 PR-2a (Anto, 2026-12-02: option 1, and «record only»; ADR-242 amended): the
configurator opens to a Betrieb with Aftersales, and the role `aftersales` writes `record`
configurations only.

A workshop order identifies a car without its VIN through the configurator's «find the car»
step (a `record` configuration). Its two routers — configuration and identification — carry
the gate «Sales or Aftersales» (`require_any_entitlement`). Two matrix rows: «Record
configurations» (sales, aftersales, inventory) lets a user into the write routes;
«Configurations» (sales, inventory) is still needed for anything `build` — so the aftersales
role never creates, changes, copies or re-syncs a `build` configuration (403
`configuration_build_not_permitted`), and Stock's and the offer's screens, which ask
«configurations», offer it nothing new. A Betrieb holding neither module gets 404 for everybody,
before any role check; a stale token 401; a Sales Betrieb is unchanged.
"""

from __future__ import annotations

import uuid

import pytest

from app.core.auth import AccessRole, create_access_token
from app.core.permissions import ModuleCode, require_any_entitlement
from tests.configuration_test_support import MANUAL_CODED_JSON, seed_manual_coded_lists, stock_configuration_id
from tests.platform.test_entitlements import _create_dealership, _set


def _headers(tenant_id: uuid.UUID, role: AccessRole, entitlements: set[str], *, version: int = 0, **extra: str) -> dict:
    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=tenant_id, group_id=uuid.uuid4(),
        roles=frozenset({role}), is_dealer_manager=False, entitlements=frozenset(entitlements),
        entitlements_version=version,
    )
    return {"Authorization": f"Bearer {token}", "Idempotency-Key": str(uuid.uuid4()), **extra}


def _body(mode: str = "record") -> dict:
    return {
        "source": "manual", "mode": mode, "matchMethod": "kontrollschild", **MANUAL_CODED_JSON,
        "brandDisplayName": "Subaru", "modelGroupName": "Justy", "variantName": "G3X", "licencePlate": "ZH 12345",
    }


def _reason(response) -> str:
    return response.json()["error"]["details"]["reason"]


@pytest.fixture()
def coded(db_session):
    seed_manual_coded_lists(db_session)


def test_an_aftersales_betrieb_creates_and_changes_a_record_configuration(client, coded):
    headers = _headers(uuid.uuid4(), AccessRole.AFTERSALES, {"aftersales"})

    created = client.post("/v1/configurations", json=_body(), headers=headers)
    assert created.status_code == 201, created.text
    config = created.json()
    assert client.get(f"/v1/configurations/{config['id']}", headers=headers).status_code == 200
    changed = client.patch(
        f"/v1/configurations/{config['id']}", json={"licencePlate": "ZH 54321"},
        headers={**headers, "If-Match": str(config["version"])},
    )
    assert changed.status_code == 200, changed.text


def test_the_aftersales_role_never_writes_a_build_configuration(client, coded):
    """Anto, 2026-12-02, «record only»: not created, not changed, not copied, its options and
    re-sync not touched, and a record one not turned into build."""

    tenant = uuid.uuid4()
    desk = _headers(tenant, AccessRole.AFTERSALES, {"sales", "aftersales"})
    sales = _headers(tenant, AccessRole.SALES, {"sales", "aftersales"})

    refused = client.post("/v1/configurations", json=_body("build"), headers=desk)
    assert refused.status_code == 403 and _reason(refused) == "configuration_build_not_permitted"

    build = client.post("/v1/configurations", json=_body("build"), headers=sales).json()
    path = f"/v1/configurations/{build['id']}"
    versioned = {**desk, "If-Match": str(build["version"])}
    for response in (
        client.patch(path, json={"licencePlate": "ZH 1"}, headers=versioned),
        client.patch(f"{path}/options", json={"options": []}, headers=versioned),
        client.post(f"{path}/copy", headers=desk),
        client.get(f"{path}/resync", headers=desk),
        client.patch(f"{path}/resync", json={"fields": ["ps"]}, headers=versioned),
    ):
        assert response.status_code == 403, response.text
        assert _reason(response) == "configuration_build_not_permitted"

    record = client.post("/v1/configurations", json=_body(), headers=desk).json()
    turned = client.patch(
        f"/v1/configurations/{record['id']}", json={"mode": "build"},
        headers={**desk, "If-Match": str(record["version"])},
    )
    assert turned.status_code == 403 and _reason(turned) == "configuration_build_not_permitted"


def test_the_aftersales_role_never_writes_a_configuration_another_host_holds(client, db_session, coded):
    """Anto, «record only»: no «Konfiguration bearbeiten» on stock or deals — enforced on the
    server, because the configuration PATCH does not check its host. A stock car's `record`
    configuration is refused to the desk (403 `configuration_held_by_another_host`) and stays
    open to Stock; a copy of it is a new configuration, the desk's own."""

    tenant = uuid.uuid4()
    entitlements = {"sales", "aftersales"}
    inventory = _headers(tenant, AccessRole.INVENTORY, entitlements)
    config_id = stock_configuration_id(db_session, inventory)
    stock = client.post(
        "/v1/inventory/stock-items", json={"vehicleLabel": "Škoda Octavia", "condition": "used", "configurationId": config_id},
        headers=inventory,
    )
    assert stock.status_code == 201, stock.text
    config = client.get(f"/v1/configurations/{config_id}", headers=inventory).json()

    desk = _headers(tenant, AccessRole.AFTERSALES, entitlements)
    path = f"/v1/configurations/{config_id}"
    versioned = {**desk, "If-Match": str(config["version"])}
    for response in (
        client.patch(path, json={"licencePlate": "ZH 1"}, headers=versioned),
        client.patch(f"{path}/options", json={"options": []}, headers=versioned),
        client.get(f"{path}/resync", headers=desk),
        client.patch(f"{path}/resync", json={"fields": ["ps"]}, headers=versioned),
    ):
        assert response.status_code == 403, response.text
        assert _reason(response) == "configuration_held_by_another_host"

    copy = client.post(f"{path}/copy", headers=desk)
    assert copy.status_code == 201, copy.text
    changed = client.patch(
        path, json={"licencePlate": "ZH 2"},
        headers={**_headers(tenant, AccessRole.INVENTORY, entitlements), "If-Match": str(config["version"])},
    )
    assert changed.status_code == 200, changed.text


@pytest.mark.parametrize(
    ("role", "manager"), [(AccessRole.SALES, False), (AccessRole.INVENTORY, False), (AccessRole.AFTERSALES, True)]
)
def test_a_betrieb_without_sales_has_no_build_path(client, db_session, coded, role, manager):
    """Option 1 opened the identification and the `record` configuration to an Aftersales
    Betrieb, not Sales' `build` path: without Sales, no user who writes record configurations —
    the roles sales and inventory, the manager — reads, creates, changes, copies or re-syncs a
    `build` configuration: 404, as a module the Betrieb does not hold. Vehicle 360's tab stays
    Sales'."""

    from app.vehicle.models.configuration import ConfigurationMatchMethod, ConfigurationMode, ConfigurationSource
    from app.vehicle.schemas.configuration import ConfigurationCreate
    from app.vehicle.services import configuration as configuration_service
    from tests.configuration_test_support import MANUAL_CODED

    tenant = uuid.uuid4()
    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=tenant, group_id=uuid.uuid4(), roles=frozenset({role}),
        is_dealer_manager=manager, entitlements=frozenset({"aftersales"}),
    )
    headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": str(uuid.uuid4())}
    assert client.post("/v1/configurations", json=_body("build"), headers=headers).status_code == 404
    record = client.post("/v1/configurations", json=_body(), headers={**headers, "Idempotency-Key": str(uuid.uuid4())})
    assert record.status_code == 201, record.text

    # A build configuration left from a time the Betrieb held Sales.
    old = configuration_service.create_configuration(
        db_session, tenant_id=tenant, actor_id=None,
        data=ConfigurationCreate(
            source=ConfigurationSource.MANUAL, mode=ConfigurationMode.BUILD, **MANUAL_CODED,
            match_method=ConfigurationMatchMethod.MANUAL, brand_display_name="VW", model_group_name="ID.4",
            variant_name="Pro",
        ),
    )
    db_session.commit()
    path = f"/v1/configurations/{old.id}"
    versioned = {**headers, "If-Match": str(old.version)}
    for response in (
        client.patch(path, json={"licencePlate": "ZH 1"}, headers=versioned),
        client.patch(f"{path}/options", json={"options": []}, headers=versioned),
        client.post(f"{path}/copy", headers={**headers, "Idempotency-Key": str(uuid.uuid4())}),
        client.get(f"{path}/resync", headers=headers),
        client.patch(f"{path}/resync", json={"fields": ["ps"]}, headers=versioned),
        client.get(path, headers=headers),
        client.get(f"/v1/vehicle-mdm/{uuid.uuid4()}/configuration", headers=headers),
    ):
        assert response.status_code == 404, response.text


def test_without_sales_a_held_configuration_is_404_to_every_writer(client, db_session, coded):
    """A Betrieb that held Sales once and holds only Aftersales now: its stock car's configuration
    is a module it does not hold — 404 to read and to write, the manager included; its own record
    configuration it reads."""

    tenant = uuid.uuid4()
    inventory = _headers(tenant, AccessRole.INVENTORY, {"sales", "aftersales"})
    config_id = stock_configuration_id(db_session, inventory)
    created = client.post(
        "/v1/inventory/stock-items", json={"vehicleLabel": "Škoda Octavia", "condition": "used", "configurationId": config_id},
        headers=inventory,
    )
    assert created.status_code == 201, created.text
    version = client.get(f"/v1/configurations/{config_id}", headers=inventory).json()["version"]

    for role, manager in ((AccessRole.SALES, False), (AccessRole.AFTERSALES, True)):
        token = create_access_token(
            user_id=uuid.uuid4(), tenant_id=tenant, group_id=uuid.uuid4(), roles=frozenset({role}),
            is_dealer_manager=manager, entitlements=frozenset({"aftersales"}),
        )
        headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": str(uuid.uuid4())}
        assert client.get(f"/v1/configurations/{config_id}", headers=headers).status_code == 404
        patched = client.patch(
            f"/v1/configurations/{config_id}", json={"licencePlate": "ZH 9"}, headers={**headers, "If-Match": str(version)}
        )
        assert patched.status_code == 404, patched.text
        copied = client.post(
            f"/v1/configurations/{config_id}/copy", headers={**headers, "Idempotency-Key": str(uuid.uuid4())}
        )
        assert copied.status_code == 404, copied.text
        own = client.post("/v1/configurations", json=_body(), headers=headers).json()
        assert client.get(f"/v1/configurations/{own['id']}", headers=headers).status_code == 200


def test_vehicle_360s_specification_tab_stays_sales(client, db_session, coded):
    """The configuration linked to a car: 200 with Sales, 404 without (option 1 opened the
    identification and the record configuration, not Vehicle 360's tab)."""

    from app.vehicle.models.configuration import ConfigurationMatchMethod, ConfigurationMode, ConfigurationSource
    from app.vehicle.schemas.configuration import ConfigurationCreate
    from app.vehicle.services import configuration as configuration_service
    from app.vehicle.services import vehicle_mdm as vehicle_mdm_service
    from tests.configuration_test_support import MANUAL_CODED
    from tests.vin_support import unique_vin

    tenant = uuid.uuid4()
    vin = unique_vin()
    vehicle = vehicle_mdm_service.create_vehicle_mdm(db_session, vin=vin, catalogue_variant_id=None)
    db_session.commit()
    config = configuration_service.create_configuration(
        db_session, tenant_id=tenant, actor_id=None,
        data=ConfigurationCreate(
            source=ConfigurationSource.MANUAL, mode=ConfigurationMode.RECORD, **MANUAL_CODED,
            match_method=ConfigurationMatchMethod.MANUAL, brand_display_name="VW", model_group_name="Golf",
            variant_name="1.5", vin=vin,
        ),
    )
    db_session.commit()
    assert config.vehicle_id == vehicle.id
    path = f"/v1/vehicle-mdm/{vehicle.id}/configuration"
    assert client.get(path, headers=_headers(tenant, AccessRole.SALES, {"sales"})).status_code == 200
    assert client.get(path, headers=_headers(tenant, AccessRole.AFTERSALES, {"aftersales"})).status_code == 404


def test_an_aftersales_betrieb_reaches_the_identification(client):
    response = client.get(
        "/v1/vehicle-identification", params={"q": "123.456.789"},
        headers=_headers(uuid.uuid4(), AccessRole.AFTERSALES, {"aftersales"}),
    )
    assert response.status_code == 200, response.text


def test_a_technician_still_cannot_write_a_configuration(client, coded):
    response = client.post(
        "/v1/configurations", json=_body(), headers=_headers(uuid.uuid4(), AccessRole.TECHNICIAN, {"aftersales"})
    )
    assert response.status_code == 403, response.text


@pytest.mark.parametrize("entitlements", [set(), {"parts"}, {"finance", "reporting"}])
def test_a_betrieb_with_neither_module_gets_404_before_any_role_check(client, entitlements):
    """A technician, who may not write, gets the 404 too: the gate runs first and confirms nothing."""

    for role in (AccessRole.AFTERSALES, AccessRole.TECHNICIAN):
        headers = _headers(uuid.uuid4(), role, entitlements)
        assert client.post("/v1/configurations", json=_body(), headers=headers).status_code == 404
        assert client.get("/v1/vehicle-identification", params={"q": "x"}, headers=headers).status_code == 404


def test_a_token_minted_before_the_entitlements_changed_is_refused(client):
    body = _create_dealership(client)
    tenant = uuid.UUID(body["id"])
    _set(client, body["id"], ["aftersales"], if_match=1)  # version 1
    old = _headers(tenant, AccessRole.AFTERSALES, {"aftersales"}, version=1)
    assert client.get("/v1/vehicle-identification", params={"q": "123.456.789"}, headers=old).status_code == 200

    _set(client, body["id"], ["aftersales", "sales"], if_match=2)  # version 2: the token is stale
    response = client.get("/v1/vehicle-identification", params={"q": "123.456.789"}, headers=old)
    assert response.status_code == 401, response.text


def test_a_sales_betrieb_is_unchanged(client, coded):
    tenant = uuid.uuid4()
    for mode in ("build", "record"):
        headers = _headers(tenant, AccessRole.SALES, {"sales"})
        assert client.post("/v1/configurations", json=_body(mode), headers=headers).status_code == 201


def test_the_fence_names_sales_stock_and_valuation_and_never_the_workshop():
    """The workshop's own host writes the configuration its order holds: never fenced."""

    from app import configuration_host_registry as registry
    from app.inventory.public import referenced_configuration_ids as stock
    from app.sales.public import referenced_configuration_ids as sales
    from app.valuation.public import referenced_configuration_ids as valuation

    assert set(registry.HOSTS_FENCING_RECORD_WRITERS) == {sales, stock, valuation}
    assert all("aftersales" not in host.__module__ for host in registry.HOSTS_FENCING_RECORD_WRITERS)


def test_a_two_module_gate_names_two_modules():
    with pytest.raises(ValueError):
        require_any_entitlement(ModuleCode.SALES)
