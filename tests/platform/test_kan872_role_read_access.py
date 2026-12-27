"""KAN-872 PR-2 (ADR-348; Dealer Administration PRD, «Read access per role»): what each role may
read is the Betrieb's setting, per role and module — «darf lesen», «mit Preisen».

- No stored cell is the default, and the default is today's matrix: every route's gates decide
  for every role exactly as the matrix alone did (walked, not hand-listed).
- A role set to «no read» gets 403 on every route of the module, writes included (walked); a
  module the Betrieb is not licensed for stays 404 — the entitlement gate runs first.
- Kontakte and Fahrzeuge cannot be switched off; the manager reads everything; a user with several
  roles reads a module if any of them may.
- Every change is audited; it is copied from a sister Betrieb; the session reports
  `readableModules`; another Betrieb's setting is 404 and changes nothing here.
"""

from __future__ import annotations

import inspect
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole, Principal, create_access_token
from app.core.errors import ForbiddenError
from app.core.permissions import (
    ALWAYS_READABLE_MODULES,
    CAPABILITY_MATRIX,
    CONFIGURABLE_READ_MODULES,
    CONFIGURABLE_READ_ROLES,
    READ_MODULE_ROWS,
    ModuleCode,
    ReadModule,
    ReadSetting,
    default_is_partial,
    default_read_setting,
    may_read,
    readable_modules,
    writable_capabilities,
)
from app.platform.organisation.models.dealership import Dealership
from app.platform.organisation.models.module_entitlement import ModuleEntitlement
from app.platform.organisation.models.role_read_access import RoleReadAccess
from app.platform.organisation.schemas.role_read_access import SettableReadModule, SettableReadRole
from tests.identity_support import PasswordLogin, cookie_headers
from tests.identity_support import create_dealership as create_trading_dealership
from tests.identity_support import create_user as create_user_with_password
from tests.membership_support import bearer, create_dealership, create_user, grant, token
from tests.route_walk import api_routes
from tests.token_support import dealer_group_of, give_vat_rate

S, AS, P, I, F, T, AU = (
    AccessRole.SALES,
    AccessRole.AFTERSALES,
    AccessRole.PARTS,
    AccessRole.INVENTORY,
    AccessRole.FINANCE,
    AccessRole.TECHNICIAN,
    AccessRole.AUDITOR,
)
STOCK, SALES, VALUATIONS, WORKSHOP = ReadModule.STOCK, ReadModule.SALES, ReadModule.VALUATIONS, ReadModule.WORKSHOP


# --- helpers ------------------------------------------------------------------------------------


def _principal(*roles: AccessRole, manager: bool = False) -> Principal:
    tenant = uuid.uuid4()
    return Principal(
        user_id=uuid.uuid4(),
        tenant_id=tenant,
        group_id=uuid.uuid4(),
        memberships=frozenset({tenant}),
        active_location_id=None,
        roles=frozenset(roles),
        is_dealer_manager=manager,
    )


def _gates(dependant, found: list) -> list:
    """Every role gate of a route: (kind, the closure's variables, the gate itself)."""

    for dependency in dependant.dependencies:
        call = dependency.call
        name = getattr(call, "__qualname__", "")
        if name.startswith(("require_read.", "require_write.", "require_module_read.")):
            cells = call.__closure__ or ()
            env = dict(zip(call.__code__.co_freevars, (c.cell_contents for c in cells)))
            found.append((name.split(".")[0], env, call))
        _gates(dependency, found)
    return found


def _modules_of(route) -> set[ReadModule]:
    """The modules a route belongs to: its router's module gate, or a gate naming a module's row."""

    out: set[ReadModule] = set()
    for kind, env, _call in _gates(route.dependant, []):
        if kind == "require_module_read":
            out.add(env["module"])
        else:
            out.update(m for m, rows in READ_MODULE_ROWS.items() if env["capability"] in rows)
    return out


def _passes(call, principal: Principal, settings) -> bool:
    arguments = [principal] if len(inspect.signature(call).parameters) == 1 else [principal, settings]
    try:
        call(*arguments)
    except ForbiddenError:
        return False
    return True


def _matrix_only(kind: str, env: dict, principal: Principal) -> bool:
    """The gate as it decided before KAN-872: the matrix alone, no module gate — except that finance
    reads every row of the four modules (its fixed cell, Anto 24.12.2026)."""

    if kind == "require_module_read":
        return True
    if kind == "require_write":
        return True  # unchanged by KAN-872; compared by calling it on both sides
    cap = env["cap"]
    if F in principal.roles and env.get("capability") in set().union(*READ_MODULE_ROWS.values()):
        return True
    if AccessRole.PLATFORM_ADMIN in principal.roles:
        return True
    if cap.read_roles is None or principal.roles & cap.read_roles:
        return True
    return cap.manager_can_read and principal.is_dealer_manager


def _app_routes():
    from app.main import app

    return [(path, route) for path, route in api_routes(app.routes) if route.endpoint.__name__ != "spa_catch_all"]


def _session(engine):
    return sessionmaker(bind=engine, expire_on_commit=False)()


def _entitle_everything(engine, dealership_id: str) -> None:
    session = _session(engine)
    try:
        held = set(
            session.scalars(
                select(ModuleEntitlement.module).where(ModuleEntitlement.dealership_id == uuid.UUID(dealership_id))
            ).all()
        )
        for module in ModuleCode:
            if module not in held:
                session.add(ModuleEntitlement(dealership_id=uuid.UUID(dealership_id), module=module))
        session.commit()
    finally:
        session.close()


def _headers(
    engine, dealership_id: str, *roles: AccessRole, manager: bool = False, entitlements: set[str] | None = None
) -> dict[str, str]:
    """A token as a session mints it for the Betrieb: its entitlements version; every module unless named."""

    session = _session(engine)
    try:
        version = session.get(Dealership, uuid.UUID(dealership_id)).entitlements_version
    finally:
        session.close()
    tok = create_access_token(
        user_id=uuid.uuid4(),
        tenant_id=uuid.UUID(dealership_id),
        group_id=dealer_group_of(dealership_id),
        roles=frozenset(roles),
        is_dealer_manager=manager,
        entitlements=entitlements if entitlements is not None else {m.value for m in ModuleCode},
        entitlements_version=version,
    )
    return bearer(tok)


def _betrieb(client, engine, name: str = "Garage Lesen AG") -> str:
    """A trading Betrieb, MFA off, licensed for every module, with its VAT rate (a purchase needs it, KAN-1693)."""

    dealership_id = create_trading_dealership(client, legalName=name)
    _entitle_everything(engine, dealership_id)
    give_vat_rate(dealership_id)
    return dealership_id


def _manager(engine, dealership_id: str) -> dict[str, str]:
    return _headers(engine, dealership_id, S, manager=True)


def _set(client, dealership_id: str, headers, role: str, module: str, *, may_read: bool, with_prices: bool):
    return client.put(
        f"/v1/dealerships/{dealership_id}/read-access/{role}/{module}",
        json={"mayRead": may_read, "withPrices": with_prices},
        headers=headers,
    )


def _cell(client, dealership_id: str, headers, role: str, module: str) -> dict:
    response = client.get(f"/v1/dealerships/{dealership_id}/read-access", headers=headers)
    assert response.status_code == 200, response.text
    return next(c for c in response.json()["items"] if c["role"] == role and c["module"] == module)


def _url(path: str, dealership_id: str) -> str:
    out = []
    for segment in path.split("/"):
        if segment == "{dealership_id}":
            out.append(dealership_id)
        elif segment.startswith("{"):
            out.append(str(uuid.uuid4()))
        else:
            out.append(segment)
    return "/".join(out)


# --- the defaults are today's matrix --------------------------------------------------------------


def test_the_settable_roles_and_modules_are_the_cores():
    assert [r.value for r in SettableReadRole] == [r.value for r in CONFIGURABLE_READ_ROLES]
    assert [m.value for m in SettableReadModule] == [m.value for m in CONFIGURABLE_READ_MODULES]
    assert ALWAYS_READABLE_MODULES == {ReadModule.CONTACTS, ReadModule.VEHICLES}


def test_the_default_per_role_and_module_is_the_prds_table():
    """The PRD's «Default (no row stored)» column: Bestand, Verkauf, Bewertungen every role but the
    technician; Werkstatt aftersales, parts, finance, auditor (the technician keeps his phone,
    which is no read of the module); Kontakte and Fahrzeuge every role — all with prices. Finance's
    Werkstatt was «ohne Preise» until Anto's ruling of 24.12.2026: Finanzen reads every figure."""

    expected = {
        STOCK: {S, AS, P, I, F, AU},
        SALES: {S, AS, P, I, F, AU},
        VALUATIONS: {S, AS, P, I, F, AU},
        WORKSHOP: {AS, P, F, AU},
        ReadModule.CONTACTS: set(CONFIGURABLE_READ_ROLES),
        ReadModule.VEHICLES: set(CONFIGURABLE_READ_ROLES),
    }
    for module, readers in expected.items():
        for role in CONFIGURABLE_READ_ROLES:
            reads = role in readers
            prices = reads
            assert default_read_setting(role, module) == ReadSetting(may_read=reads, with_prices=prices), (role, module)


@pytest.mark.parametrize("role", CONFIGURABLE_READ_ROLES)
def test_every_rows_default_read_is_the_matrix_cell(role):
    """Finance excepted: its fixed cell opens every row of the four modules that has a reader
    (Anto, 24.12.2026), the planner and the purchase prices of parts among them."""

    module_rows = set().union(*READ_MODULE_ROWS.values())
    for name, cap in CAPABILITY_MATRIX.items():
        matrix = cap.read_roles is None or role in cap.read_roles
        if role is F and name in module_rows:
            matrix = True
        assert may_read(name, roles=frozenset({role}), is_dealer_manager=False) is matrix, name


def test_every_module_row_opens_to_some_role():
    """A stored «may read» opens a row to a role, never a manager-only row: none is listed."""

    for module, rows in READ_MODULE_ROWS.items():
        assert rows, module
        for row in rows:
            assert CAPABILITY_MATRIX[row].read_roles, (module, row)
    assert "workshop_clock" not in set().union(*READ_MODULE_ROWS.values())


@pytest.mark.parametrize("manager", [False, True])
@pytest.mark.parametrize("role", CONFIGURABLE_READ_ROLES)
def test_with_no_stored_cell_every_route_decides_as_the_matrix_alone(role, manager):
    """Walk every route: with no cell stored, each of its role gates — the module gate included —
    lets a principal through exactly when the matrix alone did."""

    principal = _principal(role, manager=manager)
    walked = 0
    for path, route in _app_routes():
        gates = _gates(route.dependant, [])
        if not gates:
            continue
        walked += 1
        now = all(_passes(call, principal, {}) for _kind, _env, call in gates)
        before = all(
            _matrix_only(kind, env, principal) and (kind != "require_write" or _passes(call, principal, {}))
            for kind, env, call in gates
        )
        assert now is before, f"{sorted(route.methods)} {path}"
    assert walked > 300


# --- «no read» is 403 on every route of the module -------------------------------------------------


# The role whose «no read» each walk proves: one that reads — and writes — the module by default.
_WALKERS = {STOCK: I, SALES: S, VALUATIONS: S, WORKSHOP: AS}
_LISTINGS = {STOCK: "/v1/inventory/stock-items", SALES: "/v1/sales/offers", VALUATIONS: "/v1/valuations",
             WORKSHOP: "/v1/service-orders"}


@pytest.mark.parametrize("module", CONFIGURABLE_READ_MODULES)
def test_a_role_set_to_no_read_gets_403_on_every_route_of_the_module(client, engine, module):
    dealership_id = _betrieb(client, engine)
    role = _WALKERS[module]
    headers = _headers(engine, dealership_id, role)
    routes = [(path, route) for path, route in _app_routes() if module in _modules_of(route)]
    reads = [(p, r) for p, r in routes if "GET" in r.methods]
    assert len(routes) >= 5 and reads, module  # the walk finds the module; it is not vacuous

    # Red first: by default the role reads the module — its lists answer, never 403.
    listing = _LISTINGS[module]
    assert client.get(_url(listing, dealership_id), headers=headers).status_code == 200, listing

    assert _set(client, dealership_id, _manager(engine, dealership_id), role.value, module.value,
                may_read=False, with_prices=False).status_code == 200

    refused = []
    for path, route in routes:
        for method in sorted(route.methods - {"HEAD"}):
            response = client.request(method, _url(path, dealership_id), headers=headers)
            if response.status_code != 403:
                refused.append(f"{method} {path}: {response.status_code}")
    assert refused == []


def test_a_module_switched_off_stays_404_whatever_the_setting(client, engine):
    dealership_id = _betrieb(client, engine)
    manager = _manager(engine, dealership_id)
    assert _set(client, dealership_id, manager, "inventory", "stock", may_read=False, with_prices=False).status_code == 200
    without_sales = {"aftersales", "parts", "finance", "reporting"}

    refused_role = _headers(engine, dealership_id, I, entitlements=without_sales)
    reading_role = _headers(engine, dealership_id, AS, entitlements=without_sales)

    assert client.get("/v1/inventory/stock-items", headers=refused_role).status_code == 404
    assert client.get("/v1/inventory/stock-items", headers=reading_role).status_code == 404
    assert client.get("/v1/inventory/stock-items", headers=_headers(engine, dealership_id, I)).status_code == 403


def test_the_setting_opens_a_module_to_a_role_the_matrix_kept_out(client, engine):
    """«May read» covers every row of the module: the technician set to read the stock reads it,
    and a salesperson set to read the workshop reads its orders and the planner."""

    dealership_id = _betrieb(client, engine)
    manager = _manager(engine, dealership_id)
    technician = _headers(engine, dealership_id, T)
    salesperson = _headers(engine, dealership_id, S)
    assert client.get("/v1/inventory/stock-items", headers=technician).status_code == 403
    assert client.get("/v1/service-orders", headers=salesperson).status_code == 403

    assert _set(client, dealership_id, manager, "technician", "stock", may_read=True, with_prices=True).status_code == 200
    assert _set(client, dealership_id, manager, "sales", "workshop", may_read=True, with_prices=True).status_code == 200

    assert client.get("/v1/inventory/stock-items", headers=technician).status_code == 200
    assert client.get("/v1/service-orders", headers=salesperson).status_code == 200
    assert client.get(f"/v1/dealerships/{dealership_id}/planning/day", headers=salesperson).status_code != 403
    # Writing stays the matrix's: reading the workshop gives no write of it.
    created = client.post("/v1/service-orders", json={}, headers=salesperson)
    assert created.status_code == 403


def test_purchase_prices_of_parts_open_only_with_prices():
    with_prices = {(S, WORKSHOP): ReadSetting(may_read=True, with_prices=True)}
    without = {(S, WORKSHOP): ReadSetting(may_read=True, with_prices=False)}
    roles = frozenset({S})

    assert may_read("parts_articles", roles=roles, is_dealer_manager=False, settings=without)
    assert not may_read("parts_purchase_prices", roles=roles, is_dealer_manager=False, settings=without)
    assert may_read("parts_purchase_prices", roles=roles, is_dealer_manager=False, settings=with_prices)


# --- the fixed modules, the manager, several roles ---------------------------------------------------


def test_contacts_and_vehicles_cannot_be_switched_off(client, engine):
    dealership_id = _betrieb(client, engine)
    manager = _manager(engine, dealership_id)

    for module in ("contacts", "vehicles"):
        assert _set(client, dealership_id, manager, "technician", module, may_read=False, with_prices=False).status_code == 422
        cell = _cell(client, dealership_id, manager, "technician", module)
        assert cell == {"role": "technician", "module": module, "mayRead": True, "withPrices": True,
                        "isDefault": True, "alwaysReadable": True, "isPartial": False, "isFixed": False,
                        "withoutPricesAvailable": False}
    assert _set(client, dealership_id, manager, "platform_admin", "stock", may_read=False, with_prices=False).status_code == 422

    session = _session(engine)
    try:
        session.add(RoleReadAccess(dealership_id=uuid.UUID(dealership_id), role=T, module=ReadModule.CONTACTS,
                                   may_read=False, with_prices=False))
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()
    finally:
        session.close()
    # Still readable whatever is stored elsewhere.
    assert client.get("/v1/contacts", headers=_headers(engine, dealership_id, T)).status_code == 200


def test_prices_without_reading_are_refused(client, engine):
    dealership_id = _betrieb(client, engine)
    response = _set(client, dealership_id, _manager(engine, dealership_id), "sales", "stock",
                    may_read=False, with_prices=True)
    assert response.status_code == 422


def test_the_manager_reads_every_module_whatever_his_roles_are_set_to(client, engine):
    dealership_id = _betrieb(client, engine)
    manager = _manager(engine, dealership_id)
    for role in CONFIGURABLE_READ_ROLES:
        for module in CONFIGURABLE_READ_MODULES:
            assert _set(client, dealership_id, manager, role.value, module.value,
                        may_read=False, with_prices=False).status_code == (422 if role is F else 200)

    assert client.get("/v1/inventory/stock-items", headers=manager).status_code == 200
    assert client.get("/v1/sales/offers", headers=manager).status_code == 200
    assert client.get("/v1/service-orders", headers=manager).status_code == 200
    assert client.get("/v1/inventory/stock-items", headers=_headers(engine, dealership_id, S)).status_code == 403
    assert readable_modules(roles=frozenset({S}), is_dealer_manager=True) == {m: True for m in ReadModule}


def test_a_user_with_several_roles_reads_a_module_if_any_role_may(client, engine):
    dealership_id = _betrieb(client, engine)
    manager = _manager(engine, dealership_id)
    both = _headers(engine, dealership_id, S, T)
    assert _set(client, dealership_id, manager, "sales", "stock", may_read=False, with_prices=False).status_code == 200

    # Neither role reads the stock now (the technician by default).
    assert client.get("/v1/inventory/stock-items", headers=both).status_code == 403

    assert _set(client, dealership_id, manager, "technician", "stock", may_read=True, with_prices=True).status_code == 200
    assert client.get("/v1/inventory/stock-items", headers=both).status_code == 200

    settings = {(S, STOCK): ReadSetting(False, False), (T, STOCK): ReadSetting(True, False)}
    assert readable_modules(roles=frozenset({S, T}), is_dealer_manager=False, settings=settings)[STOCK] is False
    # With prices if any role reading the module has them.
    settings[(S, STOCK)] = ReadSetting(True, True)
    assert readable_modules(roles=frozenset({S, T}), is_dealer_manager=False, settings=settings)[STOCK] is True


# --- who sets it, the audit, the copy, the other Betrieb ---------------------------------------------


def test_only_the_manager_sets_or_reads_it(client, engine):
    dealership_id = _betrieb(client, engine)
    for role in CONFIGURABLE_READ_ROLES:
        headers = _headers(engine, dealership_id, role)
        assert _set(client, dealership_id, headers, "sales", "stock", may_read=False, with_prices=False).status_code == 403
        assert client.get(f"/v1/dealerships/{dealership_id}/read-access", headers=headers).status_code == 403


def test_the_read_lists_every_role_and_module_with_the_defaults(client, engine):
    dealership_id = _betrieb(client, engine)
    response = client.get(f"/v1/dealerships/{dealership_id}/read-access", headers=_manager(engine, dealership_id))

    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert len(items) == len(CONFIGURABLE_READ_ROLES) * len(ReadModule)
    assert all(item["isDefault"] for item in items)
    technician_workshop = next(i for i in items if i["role"] == "technician" and i["module"] == "workshop")
    assert (technician_workshop["mayRead"], technician_workshop["withPrices"]) == (False, False)


def test_every_change_is_audited_with_who_before_and_after(client, engine):
    dealership_id = _betrieb(client, engine)
    manager_id = uuid.uuid4()
    manager = bearer(create_access_token(
        user_id=manager_id, tenant_id=uuid.UUID(dealership_id), group_id=dealer_group_of(dealership_id),
        roles=frozenset({S}), is_dealer_manager=True,
    ))

    first = _set(client, dealership_id, manager, "sales", "stock", may_read=False, with_prices=False)
    again = _set(client, dealership_id, manager, "sales", "stock", may_read=False, with_prices=False)
    second = _set(client, dealership_id, manager, "sales", "stock", may_read=True, with_prices=True)
    assert (first.status_code, again.status_code, second.status_code) == (200, 200, 200)

    session = _session(engine)
    try:
        rows = list(session.scalars(
            select(AuditEvent)
            .where(AuditEvent.entity_id == uuid.UUID(dealership_id), AuditEvent.action == "update")
            .order_by(AuditEvent.created_at, AuditEvent.id)
        ).all())
    finally:
        session.close()
    audited = [row for row in rows if "role_read_access" in (row.after or {})]
    assert len(audited) == 2  # the same state again writes nothing
    assert all(row.actor_id == manager_id and row.tenant_id == uuid.UUID(dealership_id) for row in audited)
    assert audited[0].before == {"role_read_access": {"role": "sales", "module": "stock", "mayRead": True,
                                                     "withPrices": True, "isDefault": True,
                                                     "isPartial": False}}
    assert audited[0].after == {"role_read_access": {"role": "sales", "module": "stock", "mayRead": False,
                                                    "withPrices": False, "isDefault": False,
                                                    "isPartial": False}}
    assert audited[1].before["role_read_access"]["mayRead"] is False
    assert audited[1].after["role_read_access"] == {"role": "sales", "module": "stock", "mayRead": True,
                                                    "withPrices": True, "isDefault": False,
                                                    "isPartial": False}


def test_another_betriebs_setting_is_404_and_changes_nothing_here(client, engine):
    here = _betrieb(client, engine, "Garage Hier AG")
    there = _betrieb(client, engine, "Garage Dort AG")
    manager_here = _manager(engine, here)

    assert client.get(f"/v1/dealerships/{there}/read-access", headers=manager_here).status_code == 404
    assert _set(client, there, manager_here, "sales", "stock", may_read=False, with_prices=False).status_code == 404

    assert _set(client, there, _manager(engine, there), "sales", "stock", may_read=False, with_prices=False).status_code == 200
    assert client.get("/v1/inventory/stock-items", headers=_headers(engine, here, S)).status_code == 200
    assert client.get("/v1/inventory/stock-items", headers=_headers(engine, there, S)).status_code == 403
    assert _cell(client, here, manager_here, "sales", "stock")["isDefault"] is True


def _copy(client, target: str, headers, source: str, *, dry_run: bool):
    return client.post(
        f"/v1/dealerships/{target}/copy-configuration",
        json={"sourceDealershipId": source, "subsets": ["role_read_access"], "dryRun": dry_run},
        headers={**headers, "Idempotency-Key": str(uuid.uuid4())},
    )


def test_it_is_copied_from_a_sister_betrieb(client, engine):
    source = create_dealership(client, "Garage Quelle AG")
    target = create_dealership(client, "Garage Ziel AG", group_of=source)
    user = create_user(client, source)
    assert grant(client, source, user, target, is_dealer_manager=True).status_code == 201
    in_source = bearer(token(tenant_id=source, user_id=user["id"], is_dealer_manager=True))
    in_target = bearer(token(tenant_id=target, user_id=user["id"], is_dealer_manager=True))

    assert _set(client, source, in_source, "technician", "stock", may_read=True, with_prices=True).status_code == 200
    assert _set(client, source, in_source, "sales", "workshop", may_read=True, with_prices=True).status_code == 200
    assert _set(client, target, in_target, "sales", "workshop", may_read=False, with_prices=False).status_code == 200
    assert _set(client, target, in_target, "auditor", "sales", may_read=False, with_prices=False).status_code == 200

    preview = _copy(client, target, in_target, source, dry_run=True)
    assert preview.status_code == 200, preview.text
    assert _cell(client, target, in_target, "technician", "stock")["isDefault"] is True  # the dry run wrote nothing

    copied = _copy(client, target, in_target, source, dry_run=False)
    assert copied.status_code == 200, copied.text
    outcomes = {item["key"]: item["outcome"] for item in copied.json()["items"]}
    assert outcomes == {"technician.stock": "created", "sales.workshop": "overwritten"}
    assert outcomes == {item["key"]: item["outcome"] for item in preview.json()["items"]}

    technician_stock = _cell(client, target, in_target, "technician", "stock")
    assert (technician_stock["mayRead"], technician_stock["withPrices"], technician_stock["isDefault"]) == (True, True, False)
    assert _cell(client, target, in_target, "sales", "workshop")["mayRead"] is True
    # A cell the source leaves at the default leaves the target's as it is.
    assert _cell(client, target, in_target, "auditor", "sales")["mayRead"] is False

    again = _copy(client, target, in_target, source, dry_run=False)
    assert {item["outcome"] for item in again.json()["items"]} == {"unchanged"}


# --- the session ----------------------------------------------------------------------------------


@pytest.fixture
def login(client, mailbox) -> PasswordLogin:
    return PasswordLogin(client, mailbox)


def test_the_session_reports_the_readable_modules(client, engine, login):
    dealership_id = create_trading_dealership(client)
    _entitle_everything(engine, dealership_id)
    technician = create_user_with_password(client, dealership_id, accessRoles=["technician"], isDealerManager=False)
    salesperson = create_user_with_password(client, dealership_id, accessRoles=["sales"], isDealerManager=False)

    technician_cookie = cookie_headers(login.session_cookie(technician))
    sales_cookie = cookie_headers(login.session_cookie(salesperson))
    me = client.get("/v1/auth/me", headers=technician_cookie)
    assert me.status_code == 200, me.text
    assert me.json()["readableModules"] == [
        {"module": "contacts", "withPrices": True, "unreadableCapabilities": []},
        {"module": "vehicles", "withPrices": True, "unreadableCapabilities": []},
    ]
    sales_me = client.get("/v1/auth/me", headers=sales_cookie).json()
    assert {m["module"] for m in sales_me["readableModules"]} == {"stock", "sales", "valuations", "contacts", "vehicles"}
    assert "stock_items" in sales_me["writableCapabilities"]

    manager = _manager(engine, dealership_id)
    assert _set(client, dealership_id, manager, "technician", "stock", may_read=True, with_prices=True).status_code == 200
    assert _set(client, dealership_id, manager, "sales", "stock", may_read=False, with_prices=False).status_code == 200

    me = client.get("/v1/auth/me", headers=technician_cookie).json()
    assert {"module": "stock", "withPrices": True, "unreadableCapabilities": []} in me["readableModules"]
    sales_me = client.get("/v1/auth/me", headers=sales_cookie).json()
    assert "stock" not in {m["module"] for m in sales_me["readableModules"]}
    # Its routes answer 403, so the session no longer offers the stock's actions.
    assert not set(sales_me["writableCapabilities"]) & READ_MODULE_ROWS[STOCK]
    assert sales_me["writableCapabilities"] == writable_capabilities(
        roles=frozenset({S}), is_dealer_manager=False, settings={(S, STOCK): ReadSetting(False, False)}
    )


def test_may_read_without_prices_is_stored_now_that_the_figures_are_withheld(client, engine):
    """PR-2 refused «darf lesen, ohne Preise» (422) while it would have opened the module with its
    figures (ADR-349). PR-3 withholds them (ADR-370), so the cell is stored, audited and reported;
    what it withholds: `test_kan872_private_figures.py`."""

    dealership_id = _betrieb(client, engine)
    manager = _manager(engine, dealership_id)
    stored = _set(client, dealership_id, manager, "technician", "stock", may_read=True, with_prices=False)
    assert stored.status_code == 200, stored.text
    cell = _cell(client, dealership_id, manager, "technician", "stock")
    assert (cell["isDefault"], cell["mayRead"], cell["withPrices"]) == (False, True, False)


def test_a_cell_goes_back_to_its_default_and_the_matrix_decides_again(client, engine):
    """The review of 2026-12-11: closing a partial default (the auditor's Werkstatt) could be undone
    only «mit Preisen», which opens the planner the default never showed. DELETE puts the cell back.
    (Finance was the example until it became fixed, 24.12.2026.)"""

    dealership_id = _betrieb(client, engine)
    manager = _manager(engine, dealership_id)
    auditor = _headers(engine, dealership_id, AU)
    shown = _cell(client, dealership_id, manager, "auditor", "workshop")
    assert (shown["mayRead"], shown["isDefault"], shown["isPartial"]) == (True, True, True)
    assert client.get("/v1/service-orders", headers=auditor).status_code == 200

    assert _set(client, dealership_id, manager, "auditor", "workshop", may_read=False, with_prices=False).status_code == 200
    assert client.get("/v1/service-orders", headers=auditor).status_code == 403

    reset = client.delete(f"/v1/dealerships/{dealership_id}/read-access/auditor/workshop", headers=manager)
    assert reset.status_code == 200, reset.text
    assert (reset.json()["mayRead"], reset.json()["isDefault"], reset.json()["isPartial"]) == (True, True, True)
    assert client.get("/v1/service-orders", headers=auditor).status_code == 200
    # The default again, read from the database: the planner stays shut to the auditor, as the matrix keeps it.
    assert client.get(f"/v1/dealerships/{dealership_id}/planning/day", headers=auditor).status_code == 403
    session = sessionmaker(bind=engine)()
    try:
        assert session.scalars(select(RoleReadAccess).where(
            RoleReadAccess.dealership_id == uuid.UUID(dealership_id))).all() == []
        reset_rows = [row for row in session.scalars(select(AuditEvent).where(
            AuditEvent.entity_id == uuid.UUID(dealership_id), AuditEvent.action == "update")).all()
            if (row.after or {}).get("role_read_access", {}).get("isDefault") is True]
    finally:
        session.close()
    assert len(reset_rows) == 1
    assert reset_rows[0].before["role_read_access"]["mayRead"] is False
    # Nothing stored, nothing to reset: still 200, nothing written.
    assert client.delete(f"/v1/dealerships/{dealership_id}/read-access/auditor/workshop", headers=manager).status_code == 200
    assert client.delete(f"/v1/dealerships/{dealership_id}/read-access/auditor/workshop",
                         headers=_headers(engine, dealership_id, S)).status_code == 403


def test_a_default_that_reads_part_of_a_module_says_so(client, engine):
    """The third review of 2026-12-11: parts and the auditor read Werkstatt's orders by default but
    not the planner; a stored «darf lesen» opens the whole module. The default is reported as
    partial, so it is never shown as the same state as a stored cell (ADR-349)."""

    partial = {(role, module) for role in CONFIGURABLE_READ_ROLES for module in ReadModule
               if default_is_partial(role, module)}
    assert partial == {(AccessRole.PARTS, WORKSHOP), (AccessRole.AUDITOR, WORKSHOP)}
    dealership_id = _betrieb(client, engine)
    manager = _manager(engine, dealership_id)
    cell = _cell(client, dealership_id, manager, "parts", "workshop")
    assert (cell["mayRead"], cell["isDefault"], cell["isPartial"]) == (True, True, True)
    assert _set(client, dealership_id, manager, "parts", "workshop", may_read=True, with_prices=True).status_code == 200
    stored = _cell(client, dealership_id, manager, "parts", "workshop")
    assert (stored["isDefault"], stored["isPartial"]) == (False, False)
