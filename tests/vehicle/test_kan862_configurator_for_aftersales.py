"""KAN-862 PR-2a (Anto, 2026-12-02, option 1; ADR-242 amended): the configurator opens to a
Betrieb with Aftersales.

A workshop order identifies a car without its VIN through the configurator's «find the car»
step (a `record` configuration). Its two routers — configuration and identification — carry
the gate «Sales or Aftersales» (`require_any_entitlement`), and the role `aftersales` writes
configurations. A Betrieb holding neither module still gets 404 for everybody; a technician
still cannot write; a Sales Betrieb is unchanged.
"""

from __future__ import annotations

import uuid

import pytest

from app.core.auth import AccessRole, create_access_token
from app.core.permissions import ModuleCode, require_any_entitlement
from tests.configuration_test_support import MANUAL_CODED_JSON, seed_manual_coded_lists


def _headers(tenant_id: uuid.UUID, role: AccessRole, entitlements: set[str]) -> dict[str, str]:
    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=tenant_id, group_id=uuid.uuid4(),
        roles=frozenset({role}), is_dealer_manager=False, entitlements=frozenset(entitlements),
    )
    return {"Authorization": f"Bearer {token}", "Idempotency-Key": str(uuid.uuid4())}


def _record_body() -> dict:
    return {
        "source": "manual", "mode": "record", "matchMethod": "kontrollschild", **MANUAL_CODED_JSON,
        "brandDisplayName": "Subaru", "modelGroupName": "Justy", "variantName": "G3X", "licencePlate": "ZH 12345",
    }


def test_an_aftersales_betrieb_creates_and_changes_a_record_configuration(client, db_session):
    seed_manual_coded_lists(db_session)
    tenant = uuid.uuid4()
    headers = _headers(tenant, AccessRole.AFTERSALES, {"aftersales"})

    created = client.post("/v1/configurations", json=_record_body(), headers=headers)
    assert created.status_code == 201, created.text
    config = created.json()
    read = client.get(f"/v1/configurations/{config['id']}", headers=headers)
    assert read.status_code == 200, read.text
    changed = client.patch(
        f"/v1/configurations/{config['id']}", json={"licencePlate": "ZH 54321"},
        headers={**headers, "If-Match": str(config["version"])},
    )
    assert changed.status_code == 200, changed.text


def test_an_aftersales_betrieb_reaches_the_identification(client, db_session):
    tenant = uuid.uuid4()
    response = client.get(
        "/v1/vehicle-identification", params={"q": "123.456.789"},
        headers=_headers(tenant, AccessRole.AFTERSALES, {"aftersales"}),
    )
    assert response.status_code == 200, response.text


def test_a_technician_still_cannot_write_a_configuration(client, db_session):
    seed_manual_coded_lists(db_session)
    response = client.post(
        "/v1/configurations", json=_record_body(),
        headers=_headers(uuid.uuid4(), AccessRole.TECHNICIAN, {"aftersales"}),
    )
    assert response.status_code == 403, response.text


@pytest.mark.parametrize("entitlements", [set(), {"parts"}, {"finance", "reporting"}])
def test_a_betrieb_with_neither_module_gets_404(client, db_session, entitlements):
    tenant = uuid.uuid4()
    headers = _headers(tenant, AccessRole.AFTERSALES, entitlements)
    assert client.post("/v1/configurations", json=_record_body(), headers=headers).status_code == 404
    assert client.get("/v1/vehicle-identification", params={"q": "x"}, headers=headers).status_code == 404


def test_a_sales_betrieb_is_unchanged(client, db_session):
    seed_manual_coded_lists(db_session)
    response = client.post(
        "/v1/configurations", json=_record_body(), headers=_headers(uuid.uuid4(), AccessRole.SALES, {"sales"})
    )
    assert response.status_code == 201, response.text


def test_a_two_module_gate_names_two_modules():
    with pytest.raises(ValueError):
        require_any_entitlement(ModuleCode.SALES)
