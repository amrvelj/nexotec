"""KAN-872 PR-4 (ADR-348; Dealer Administration PRD, «Read access per role»): what the settings
screen and the app's menus read.

- A cell says whether «darf lesen, ohne Preise» can be stored for it, so the screen offers what the
  write takes and keeps no role table of its own (ADR-104).
- The session's `readableModules` leaves out a module the Betrieb is not licensed for, and names the
  rows of a readable module the session may not read (the partial default of parts and the auditor
  on Werkstatt), so no menu entry opens on a refusal. The SPA's own table of screens names only
  rows and licences the server knows.
"""

from __future__ import annotations

import re
import uuid
from pathlib import Path

import pytest
from sqlalchemy.orm import sessionmaker

from app.core.auth import AccessRole
from app.core.permissions import (
    ALWAYS_READABLE_MODULES,
    CONFIGURABLE_READ_MODULES,
    CONFIGURABLE_READ_ROLES,
    MARGIN_FIGURE,
    READ_MODULE_ENTITLEMENT,
    READ_MODULE_ROWS,
    ModuleCode,
    ReadModule,
)
from app.platform.organisation.models.module_entitlement import ModuleEntitlement
from tests.identity_support import PasswordLogin, cookie_headers, create_dealership, create_user
from tests.membership_support import bearer
from tests.token_support import dealer_group_of

SALES_MODULES = {"stock", "sales", "valuations"}
ALWAYS = {"contacts", "vehicles"}


def _license(engine, dealership_id: str, *modules: ModuleCode) -> None:
    """The Betrieb holds exactly these modules."""

    session = sessionmaker(bind=engine)()
    try:
        session.query(ModuleEntitlement).filter(ModuleEntitlement.dealership_id == uuid.UUID(dealership_id)).delete()
        session.add_all(ModuleEntitlement(dealership_id=uuid.UUID(dealership_id), module=module) for module in modules)
        session.commit()
    finally:
        session.close()


def _manager(dealership_id: str) -> dict[str, str]:
    from app.core.auth import create_access_token

    return bearer(create_access_token(
        user_id=uuid.uuid4(), tenant_id=uuid.UUID(dealership_id), group_id=dealer_group_of(dealership_id),
        roles=frozenset({AccessRole.SALES}), is_dealer_manager=True,
    ))


@pytest.fixture
def login(client, mailbox) -> PasswordLogin:
    return PasswordLogin(client, mailbox)


def _me(client, login, dealership_id: str, *roles: str, manager: bool = False) -> dict:
    user = create_user(client, dealership_id, accessRoles=list(roles), isDealerManager=manager)
    response = client.get("/v1/auth/me", headers=cookie_headers(login.session_cookie(user)))
    assert response.status_code == 200, response.text
    return response.json()


def _modules(me: dict) -> set[str]:
    return {entry["module"] for entry in me["readableModules"]}


# --- the screen's cells ---------------------------------------------------------------------------


def test_a_cell_says_whether_without_prices_can_be_stored(client):
    """Walked over every cell: the flag is exactly what the PUT takes."""

    dealership_id = create_dealership(client)
    manager = _manager(dealership_id)
    items = client.get(f"/v1/dealerships/{dealership_id}/read-access", headers=manager).json()["items"]
    assert len(items) == len(CONFIGURABLE_READ_ROLES) * len(ReadModule)
    offered = set()
    for item in items:
        key = (item["role"], item["module"])
        if item["alwaysReadable"]:
            assert item["withoutPricesAvailable"] is False, key
            continue
        put = client.put(
            f"/v1/dealerships/{dealership_id}/read-access/{item['role']}/{item['module']}",
            json={"mayRead": True, "withPrices": False},
            headers=manager,
        )
        assert put.status_code == (200 if item["withoutPricesAvailable"] else 422), (key, put.text)
        if item["withoutPricesAvailable"]:
            assert put.json()["withoutPricesAvailable"] is True, key
            offered.add(key)
    # Who only reads along: the auditor and the technician everywhere; never finance, never sales in Verkauf.
    assert {("auditor", m.value) for m in CONFIGURABLE_READ_MODULES} <= offered
    assert not {key for key in offered if key[0] == "finance"}
    assert ("sales", "sales") not in offered and ("sales", "workshop") in offered


# --- the session ----------------------------------------------------------------------------------


def test_every_module_of_the_setting_names_the_entitlement_that_licenses_it():
    assert set(READ_MODULE_ENTITLEMENT) == set(CONFIGURABLE_READ_MODULES)
    assert not set(READ_MODULE_ENTITLEMENT) & ALWAYS_READABLE_MODULES


def test_the_session_leaves_out_a_module_the_betrieb_does_not_hold(client, engine, login):
    dealership_id = create_dealership(client)
    _license(engine, dealership_id, ModuleCode.AFTERSALES)
    assert _modules(_me(client, login, dealership_id, "aftersales")) == {"workshop"} | ALWAYS
    # The manager reads every module of his Betrieb, not one it does not hold.
    assert _modules(_me(client, login, dealership_id, "sales", manager=True)) == {"workshop"} | ALWAYS

    _license(engine, dealership_id, ModuleCode.SALES)
    assert _modules(_me(client, login, dealership_id, "aftersales")) == SALES_MODULES | ALWAYS

    # Kontakte and Fahrzeuge belong to no licence.
    _license(engine, dealership_id)
    assert _modules(_me(client, login, dealership_id, "finance")) == ALWAYS


def test_the_session_names_the_rows_a_partial_default_does_not_read(client, engine, login):
    """Parts reads Werkstatt's orders and parts by default, not the planner (ADR-349): the module is
    readable, the planner's row is not. A stored «darf lesen» opens the whole module."""

    dealership_id = create_dealership(client)
    _license(engine, dealership_id, ModuleCode.AFTERSALES, ModuleCode.SALES)
    planner_rows = ["planner", "planner_resources", "service_packages"]

    def workshop(me: dict) -> dict:
        return next(entry for entry in me["readableModules"] if entry["module"] == "workshop")

    for role in ("parts", "auditor"):
        assert workshop(_me(client, login, dealership_id, role))["unreadableCapabilities"] == planner_rows, role
    for role in ("aftersales", "finance"):
        assert workshop(_me(client, login, dealership_id, role))["unreadableCapabilities"] == [], role
    assert workshop(_me(client, login, dealership_id, "parts", manager=True))["unreadableCapabilities"] == []

    stored = client.put(
        f"/v1/dealerships/{dealership_id}/read-access/parts/workshop",
        json={"mayRead": True, "withPrices": True},
        headers=_manager(dealership_id),
    )
    assert stored.status_code == 200, stored.text
    assert workshop(_me(client, login, dealership_id, "parts"))["unreadableCapabilities"] == []


# --- the app's table of module screens ------------------------------------------------------------

_SCREEN = re.compile(r"'(/[a-z]+)': \{ module: '([a-z]+)', row: '([a-z_]+)', licence: '([a-z]+)', labelKey: '[^']+' \}")


def test_every_module_screen_of_the_spa_asks_a_row_and_a_licence_of_its_module():
    """The sidebar, the route guard, the global search and the readings one module's page makes in
    another all follow `moduleScreens.ts`: a row that is not the module's would hide a screen the
    API answers, or offer one it refuses."""

    source = (Path(__file__).parent.parent.parent / "frontend/apps/dms/src/auth/moduleScreens.ts").read_text()
    block = source.split("MODULE_SCREENS = {", 1)[1].split("} as const", 1)[0]
    screens = _SCREEN.findall(block)

    assert len(screens) == block.count("module: '")
    assert {module for _, module, _, _ in screens} == {module.value for module in CONFIGURABLE_READ_MODULES}
    for path, module, row, licence in screens:
        assert row in READ_MODULE_ROWS[ReadModule(module)], path
        assert licence == READ_MODULE_ENTITLEMENT[ReadModule(module)].value, path


def test_the_margins_modules_are_the_spas():
    """`MARGIN_FIGURE_MODULES` in `useReadsWithPrices.ts` hides the margin's column and tile of a
    grid that has no served schema: it names the modules of the server's own mark."""

    source = (Path(__file__).parent.parent.parent / "frontend/apps/dms/src/auth/useReadsWithPrices.ts").read_text()
    names = re.findall(r"'([a-z]+)'", source.split("MARGIN_FIGURE_MODULES = [", 1)[1].split("]", 1)[0])
    assert {ReadModule(name) for name in names} == set(MARGIN_FIGURE.modules)
