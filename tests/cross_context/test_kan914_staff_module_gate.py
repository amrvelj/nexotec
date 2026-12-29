"""KAN-914 part 2, criterion 15 (ADR-472): on the three Verwaltung routers of a module —
planner resources, service catalogue, parts master data — platform staff are gated by the modules
of the Betrieb **in the path**; a dealer user stays gated by the token, and every other route of a
module stays shut for staff, whose own tenant holds no module (D-A-52)."""

import uuid

import pytest
from sqlalchemy import update

from app.core.auth import AccessRole
from app.core.permissions import ModuleCode
from app.main import app
from app.platform.organisation.models.dealership import Dealership
from app.platform.organisation.models.module_entitlement import ModuleEntitlement
from tests import parts_support as p
from tests.platform_tenant_support import create_staff, ensure_platform_tenant, staff_session_headers
from tests.route_walk import api_routes

# The reads of the three Verwaltung screens, below `/v1/dealerships/{id}`.
_ADMINISTRATION_READS = (
    "planning/workplace-types",
    "planning/resources",
    "aftersales/service-packages",
    "parts/units",
    "parts/article-groups",
    "parts/reasons",
)


@pytest.fixture()
def staff(client) -> dict[str, str]:
    return staff_session_headers(create_staff(client))


@pytest.mark.parametrize("path", _ADMINISTRATION_READS)
def test_staff_read_the_verwaltung_of_a_betrieb_that_holds_the_module(client, db_session, staff, path):
    dealership_id = p.betrieb(client, db_session)
    response = client.get(f"/v1/dealerships/{dealership_id}/{path}", headers=staff)
    assert response.status_code == 200, response.text


@pytest.mark.parametrize("path", _ADMINISTRATION_READS)
def test_staff_get_404_when_the_betrieb_in_the_path_lacks_the_module(client, db_session, staff, path):
    dealership_id = p.betrieb(client, db_session, modules=(ModuleCode.SALES,))
    assert client.get(f"/v1/dealerships/{dealership_id}/{path}", headers=staff).status_code == 404
    # The platform tenant holds nothing, and a Betrieb nobody has does not exist.
    for other in (ensure_platform_tenant(client), uuid.uuid4()):
        assert client.get(f"/v1/dealerships/{other}/{path}", headers=staff).status_code == 404


def test_the_gate_reads_the_betriebs_modules_at_the_request(client, db_session, staff):
    """Nothing staff carry has to be minted again when Nexotec licenses the module."""

    dealership_id = p.betrieb(client, db_session, modules=())
    path = f"/v1/dealerships/{dealership_id}/planning/resources"
    assert client.get(path, headers=staff).status_code == 404
    db_session.add(ModuleEntitlement(dealership_id=dealership_id, module=ModuleCode.AFTERSALES))
    db_session.commit()
    assert client.get(path, headers=staff).status_code == 200


def test_staff_write_the_three_lists_of_the_betrieb(client, db_session, staff):
    dealership_id = p.betrieb(client, db_session)
    base = f"/v1/dealerships/{dealership_id}"
    for path in ("planning/workplace-types", "planning/qualifications", "parts/units"):
        created = client.post(f"{base}/{path}", json={"name": "Von Nexotec"}, headers=staff)
        assert created.status_code == 201, (path, created.text)
        boss = p.headers(client, db_session, dealership_id, manager=True)
        names = [entry["name"] for entry in client.get(f"{base}/{path}", headers=boss).json()["items"]]
        assert "Von Nexotec" in names, path


def test_a_dealer_gains_no_module_through_the_path(client, db_session):
    """The token still decides for everyone but staff: neither his own Betrieb's lack of the module
    nor another Betrieb's holding it is changed by the id in the path."""

    without = p.betrieb(client, db_session, modules=(ModuleCode.SALES,))
    holds = p.betrieb(client, db_session)
    boss = p.headers(client, db_session, without, manager=True)
    for path in _ADMINISTRATION_READS:
        for target in (without, holds):
            assert client.get(f"/v1/dealerships/{target}/{path}", headers=boss).status_code == 404, (path, target)


def test_a_dealers_stale_token_is_still_refused(client, db_session):
    """The path gate keeps `require_entitlement`'s staleness check for a dealer: 401, sign in again."""

    dealership_id = p.betrieb(client, db_session)
    boss = p.headers(client, db_session, dealership_id, manager=True)
    db_session.execute(
        update(Dealership)
        .where(Dealership.id == dealership_id)
        .values(entitlements_version=Dealership.entitlements_version + 1)
    )
    db_session.commit()
    assert client.get(f"/v1/dealerships/{dealership_id}/planning/resources", headers=boss).status_code == 401


def test_a_role_without_the_reading_right_still_gets_403(client, db_session):
    dealership_id = p.betrieb(client, db_session)
    sales = p.headers(client, db_session, dealership_id, roles=frozenset({AccessRole.SALES}))
    assert client.post(
        f"/v1/dealerships/{dealership_id}/planning/qualifications", json={"name": "X"}, headers=sales
    ).status_code == 403


# The contexts whose every other route stays shut to staff.
_MODULE_PACKAGES = tuple(f"app.{name}.api." for name in ("sales", "inventory", "valuation", "aftersales", "planning", "parts"))
_OPENED = (
    "app.planning.api.resources",
    "app.aftersales.api.service_packages",
    "app.parts.api.master_data",
    "app.valuation.api.deduction_presets_admin",
)


def test_staff_stay_locked_out_of_every_working_screen_of_the_modules(client, db_session, staff):
    """D-A-52: orders, planner day, articles, suppliers, stock, offers and valuations of the chosen
    Betrieb do not open with its Verwaltung. Every list the modules serve is asked, found by walking
    the routes, with the Betrieb's id in the path where the route has one."""

    dealership_id = p.betrieb(client, db_session, modules=(ModuleCode.AFTERSALES, ModuleCode.PARTS, ModuleCode.SALES))
    asked = []
    for path, route in api_routes(app.routes):
        module = route.endpoint.__module__
        address = path.replace("{dealership_id}", str(dealership_id))
        if "GET" not in route.methods or not module.startswith(_MODULE_PACKAGES) or module in _OPENED or "{" in address:
            continue
        response = client.get(address, headers=staff)
        assert response.status_code == 404, (address, response.status_code, response.text)
        asked.append(path)
    assert len(asked) >= 20, asked
    assert "/v1/dealerships/{dealership_id}/parts/articles" in asked and "/v1/service-orders" in asked


def test_staff_cannot_write_an_article_of_the_betrieb(client, db_session, staff):
    dealership_id = p.betrieb(client, db_session, modules=p.WITH_PARTS)
    response = client.post(f"/v1/dealerships/{dealership_id}/parts/articles", json={}, headers=staff)
    assert response.status_code == 404, response.text
