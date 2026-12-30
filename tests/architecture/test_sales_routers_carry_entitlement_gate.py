"""KAN-198 (D-A-04): every router of a licensed module carries the
entitlement gate, and carries it router-level, so no route can forget it.

The sales entitlement covers the sales, inventory and valuation contexts; the
configurator (vehicle configuration + identification) is «Sales or Aftersales»
since KAN-862 (below). A route added to
one of those packages without the gate fails here; a route of another context
that gains the gate by mistake fails too, because a gate on master data would
hide contacts or vehicles from a service-only Betrieb (D-A-10).

KAN-810 (D-A-04; Aftersales slice 1, check 42) and KAN-808 (ADR-221 T3): the
workshop order's routers (`app.aftersales.api`) and the planning context's routers
(`app.planning.api`) carry the `aftersales` gate the same way — router-level, every
route, and no other module's gate. When Sales books through the planner, a
two-module gate needs its own ADR.

KAN-862 (Anto, 2026-12-02, option 1; ADR-242 amended): the configurator — configuration and
identification — is the first two-module gate, «Sales or Aftersales»
(`require_any_entitlement`): the workshop order identifies a car without its VIN through it.
Every other route keeps its one module.

KAN-963 (ADR-258; Aftersales slice 2, rulings 190 and 195, read against D-A-04): the module switch
«Parts» is not the area `parts`. Every route of `app.parts.api` carries the `aftersales` gate —
articles, article groups, units, suppliers and the part on the order belong to every Betrieb with
Aftersales. The routers of the shelf and of the organised parts store (slice 2, section 3.19, right
column; `_PARTS_SWITCH_ROUTERS`) carry `parts` as a **second** gate, so both must be held. No route
carries `parts` alone, and none an «either» gate: a Betrieb with Parts and without Aftersales sees
nothing of the context.

KAN-914 part 2 (criterion 15, ADR-472): four of these routers are screens of Verwaltung —
the planner's resources, the service catalogue, the parts master data and (KAN-1435, ADR-526) the
valuations' deductions — and carry the same module
through `require_administration_entitlement`: platform staff are gated by the modules of the Betrieb
in the path, everyone else by the token. `_ADMINISTRATION_ROUTERS` names them, all of them and no
other: with that gate on a working router (articles, orders, the planner's day) staff would read a
dealer's work, against D-A-52. The working gate shuts such a route to them (KAN-1711, `reaches_work_of`).

The walk uses tests.route_walk (KAN-241): under FastAPI 0.141 `app.routes`
and `api_v1_router.routes` hold `_IncludedRouter` objects, not APIRoutes, so a
naive loop sees nothing and passes vacuously. The counts below pin that the
walk saw the routes it claims to guard.
"""

import inspect
from collections.abc import Iterable

import pytest
from fastapi import APIRouter
from fastapi.routing import APIRoute

from app.api import v1
from app.core.permissions import ModuleCode
from app.main import app
from tests.route_walk import api_routes

_GATED_PACKAGES = ("app.sales.api.", "app.inventory.api.", "app.valuation.api.")
_GATED_MODULES = {"app.vehicle.api.configuration", "app.vehicle.api.identification"}
# KAN-555: the legacy transactions router is gone; the configurator's two among them; KAN-1378: the registration's;
# KAN-1777: the handover trial's, gone again with the trial; KAN-1435: the valuations' deductions in Verwaltung.
_GATED_ROUTERS = 16
_SALES = frozenset({ModuleCode.SALES})
_AFTERSALES = frozenset({ModuleCode.AFTERSALES})
# KAN-862: the configurator's gate — Sales or Aftersales.
_CONFIGURATOR = frozenset({ModuleCode.SALES, ModuleCode.AFTERSALES})
# KAN-810: the service orders; KAN-808: the planning context's routers — both behind `aftersales`.
# Each package keeps its own floor of routes and its own router count, as each side had alone.
# KAN-818 adds Aftersales' second router, the service catalogue — behind the same gate.
_AFTERSALES_GATED = {
    # (at least this many routes, exactly this many routers). KAN-814: the technician's clock, a third;
    # KAN-814 part 3: the desk's view of an order's clocks and its corrections (D3, D21), a fourth;
    # KAN-816: «Rechnungsbereit» (D11), a fifth; KAN-1668: how many orders a contact has, a sixth;
    # KAN-1529: the due dates and the garage's own kinds (build slice 11), a seventh;
    # KAN-1389: what a job needs and its hours to plan (build slice 6, 3.1), an eighth.
    "app.aftersales.api.": (21, 8),
    # KAN-808: the planner resources (S7); KAN-809: the planner page; KAN-1874: whom a booking
    # could take — a router each.
    "app.planning.api.": (20, 3),
}
_AFTERSALES_PACKAGES = tuple(_AFTERSALES_GATED)
# KAN-1504 (ADR-519, a ruled exception to rule 7): online booking's public routes, served from Aftersales'
# package without a principal — no token, so no entitlement gate. Whether the Betrieb holds `aftersales`
# is judged in the lookup of the page's code (`platform.public.resolve_public_page`, ruling 349). They carry
# no gate at all, and live under `/v1/public/` only (`test_public_routes_have_no_principal.py`).
_PUBLIC_ROUTERS = frozenset({"app.aftersales.api.public_booking"})
# KAN-963 (ADR-258): the context `parts`. `aftersales` on every route; `parts` as a second gate on
# the routers named here (module names), which serve what the module Parts adds.
# Every endpoint under `app.parts`, wherever in the package it is declared — not only `app.parts.api`:
# a route of Parts served from another module would otherwise count as «no other route» and have
# to be ungated.
_PARTS_PACKAGE = "app.parts."
_PARTS = frozenset({ModuleCode.PARTS})
_PARTS_SWITCH_ROUTERS: frozenset[str] = frozenset({"app.parts.api.article_shelf"})
# (at least this many routes, exactly this many routers). KAN-963: the master data — units, article
# groups and reasons, four routes each, and a unit sample's confirmation — behind `aftersales` alone;
# the suppliers (list, one, change), a second router, the same: a supplier belongs to every Betrieb
# with Aftersales, not to the module Parts. The article (grid schema, list, new, one, change), a
# third: section 3.19's left column, with the article groups' confirmation and default and «Listenpreis
# bestätigen». «Keep on the shelf» (a new stock article, keep, off the shelf at one or every location)
# sits on the first switch router, a fourth.
# KAN-1006 PR-2: T11 «Teile ohne Auftrag» (list, write-off), a fifth router behind `aftersales` alone:
# every Betrieb with Aftersales has the list (section 3.19).
_PARTS_GATED = (30, 5)
# KAN-914 part 2: the routers whose module gate asks the Betrieb in the path for platform staff.
_ADMINISTRATION_ROUTERS = frozenset(
    {
        "app.planning.api.resources",
        "app.aftersales.api.service_packages",
        "app.parts.api.master_data",
        "app.valuation.api.deduction_presets_admin",
    }
)


def _is_gated_module(module: str) -> bool:
    return module.startswith(_GATED_PACKAGES) or module in _GATED_MODULES


def _is_aftersales_module(module: str) -> bool:
    return module.startswith(_AFTERSALES_PACKAGES) and module not in _PUBLIC_ROUTERS


def _gate_function(dependency):
    # A resolved Dependant (route.dependant.dependencies) or a bare
    # `Depends(...)` marker (router.dependencies): both carry the callable.
    call = getattr(dependency, "call", None) or getattr(dependency, "dependency", None)
    return call if inspect.isfunction(call) else None


def _entitlement_of(dependency) -> frozenset[ModuleCode] | None:
    """The modules a `require_entitlement(...)`, `require_administration_entitlement(...)` or
    `require_any_entitlement(...)` dependency closes over (any one of them opens the route), else None."""

    call = _gate_function(dependency)
    qualname = getattr(call, "__qualname__", "")
    if qualname.startswith(("require_entitlement.", "require_administration_entitlement.")):
        return frozenset({inspect.getclosurevars(call).nonlocals["module"]})
    if qualname.startswith("require_any_entitlement."):
        return frozenset(inspect.getclosurevars(call).nonlocals["modules"])
    return None


def _expected_gate(module: str) -> frozenset[ModuleCode]:
    return _CONFIGURATOR if module in _GATED_MODULES else _SALES


def _gate_of(route: APIRoute) -> frozenset[ModuleCode] | None:
    for dependency in route.dependant.dependencies:
        module = _entitlement_of(dependency)
        if module is not None:
            return module
    return None


def _gates_of(route: APIRoute) -> list[frozenset[ModuleCode]]:
    """Every entitlement gate of the route, in order — a route of the module Parts carries two."""

    return [gate for dependency in route.dependant.dependencies if (gate := _entitlement_of(dependency)) is not None]


def parts_gate_problems(
    routes: Iterable[tuple[str, str, list[frozenset[ModuleCode]]]], *, switch_routers: frozenset[str]
) -> list[str]:
    """`routes` is (label, endpoint module, the route's gates). ADR-258: `aftersales` everywhere,
    `parts` in addition on the switch's routers, never alone, never «either»."""

    problems: list[str] = []
    for label, module, gates in routes:
        expected = [_AFTERSALES, _PARTS] if module in switch_routers else [_AFTERSALES]
        if sorted(gates, key=sorted) != sorted(expected, key=sorted):
            wanted = " and ".join("/".join(sorted(code.value for code in gate)) for gate in expected)
            got = " and ".join("/".join(sorted(code.value for code in gate)) for gate in gates) or "no gate"
            problems.append(f"{label} ({module}): gated with {got}, expected {wanted}")
    return problems


def _walk() -> list[tuple[str, APIRoute]]:
    routes = list(api_routes(app.routes))
    assert len(routes) > 100, "the route walk saw almost nothing — tests/route_walk.py no longer matches FastAPI"
    return routes


def test_every_route_of_a_sales_module_router_is_gated_with_sales():
    gated_routes = [(path, route) for path, route in _walk() if _is_gated_module(route.endpoint.__module__)]
    assert len(gated_routes) >= 70, len(gated_routes)
    ungated = [
        f"{sorted(route.methods)} {path}"
        for path, route in gated_routes
        if _gate_of(route) != _expected_gate(route.endpoint.__module__)
    ]
    assert ungated == [], ungated


@pytest.mark.parametrize("package", sorted(_AFTERSALES_GATED))
def test_every_route_of_an_aftersales_or_planning_router_is_gated_with_aftersales(package):
    gated_routes = [
        (path, route)
        for path, route in _walk()
        if route.endpoint.__module__.startswith(package) and route.endpoint.__module__ not in _PUBLIC_ROUTERS
    ]
    assert len(gated_routes) >= _AFTERSALES_GATED[package][0], len(gated_routes)
    ungated = [
        f"{sorted(route.methods)} {path}"
        for path, route in gated_routes
        if _gate_of(route) != _AFTERSALES
    ]
    assert ungated == [], ungated


def test_the_public_routers_carry_no_gate_and_serve_only_the_public_prefix():
    """ADR-519: the exception is exactly the public routers — every route of them under `/v1/public/`
    and without any entitlement gate, router-level or its own."""

    public = [(path, route) for path, route in _walk() if route.endpoint.__module__ in _PUBLIC_ROUTERS]
    assert {route.endpoint.__module__ for _, route in public} == _PUBLIC_ROUTERS
    assert [f"{sorted(route.methods)} {path}" for path, route in public if not path.startswith("/v1/public/")] == []
    assert [f"{sorted(route.methods)} {path}" for path, route in public if _gates_of(route)] == []


def test_only_the_verwaltung_routers_ask_the_betrieb_in_the_path_for_staff():
    """ADR-472, both ways: every route of the four routers carries the gate that opens them to
    platform staff, on a route that names the Betrieb in its path, and no other route carries it."""

    by_path = {
        (path, route.endpoint.__module__)
        for path, route in _walk()
        for dependency in route.dependant.dependencies
        if getattr(_gate_function(dependency), "__qualname__", "").startswith("require_administration_entitlement.")
    }
    assert {module for _, module in by_path} == _ADMINISTRATION_ROUTERS
    assert [path for path, _ in by_path if "{dealership_id}" not in path] == []
    without = [
        f"{sorted(route.methods)} {path}"
        for path, route in _walk()
        if route.endpoint.__module__ in _ADMINISTRATION_ROUTERS and (path, route.endpoint.__module__) not in by_path
    ]
    assert without == [], without


def test_no_other_route_carries_an_entitlement_gate():
    other_routes = [
        (path, route)
        for path, route in _walk()
        if not _is_gated_module(route.endpoint.__module__)
        and not _is_aftersales_module(route.endpoint.__module__)
        and not route.endpoint.__module__.startswith(_PARTS_PACKAGE)
    ]
    assert len(other_routes) >= 70, len(other_routes)
    gated = [f"{sorted(route.methods)} {path}" for path, route in other_routes if _gate_of(route) is not None]
    assert gated == [], gated


def test_every_parts_route_needs_aftersales_and_the_switch_routers_need_parts_too():
    parts_routes = [(path, route) for path, route in _walk() if route.endpoint.__module__.startswith(_PARTS_PACKAGE)]
    assert len(parts_routes) >= _PARTS_GATED[0], len(parts_routes)
    served = {route.endpoint.__module__ for _, route in parts_routes}
    assert _PARTS_SWITCH_ROUTERS <= served, f"switch routers that serve no route: {sorted(_PARTS_SWITCH_ROUTERS - served)}"

    problems = parts_gate_problems(
        [(f"{sorted(route.methods)} {path}", route.endpoint.__module__, _gates_of(route)) for path, route in parts_routes],
        switch_routers=_PARTS_SWITCH_ROUTERS,
    )

    assert problems == [], problems


def test_a_parts_route_gated_the_wrong_way_would_fail():
    either = frozenset({ModuleCode.AFTERSALES, ModuleCode.PARTS})
    problems = parts_gate_problems(
        [
            ("GET /articles", "app.parts.api.articles", [_AFTERSALES]),
            ("GET /units", "app.parts.api.master_data", []),
            ("GET /suppliers", "app.parts.api.suppliers", [_PARTS]),
            ("GET /reasons", "app.parts.api.master_data", [either]),
            ("POST /articles", "app.parts.api.articles", [_AFTERSALES, _PARTS]),
            ("PUT /shelf", "app.parts.api.shelf_articles", [_PARTS, _AFTERSALES]),
            ("GET /stock", "app.parts.api.shelf_articles", [_AFTERSALES]),
            ("GET /count", "app.parts.api.shelf_articles", [_PARTS]),
        ],
        switch_routers=frozenset({"app.parts.api.shelf_articles"}),
    )

    assert problems == [
        "GET /units (app.parts.api.master_data): gated with no gate, expected aftersales",
        "GET /suppliers (app.parts.api.suppliers): gated with parts, expected aftersales",
        "GET /reasons (app.parts.api.master_data): gated with aftersales/parts, expected aftersales",
        "POST /articles (app.parts.api.articles): gated with aftersales and parts, expected aftersales",
        "GET /stock (app.parts.api.shelf_articles): gated with aftersales, expected aftersales and parts",
        "GET /count (app.parts.api.shelf_articles): gated with parts, expected aftersales and parts",
    ]


def test_the_gate_is_a_router_level_dependency():
    """Router-level, not per route: `APIRouter(dependencies=[...])` places the
    gate on every route of the router, ahead of the route's own dependencies."""

    checked = 0
    parts = 0
    aftersales = dict.fromkeys(_AFTERSALES_GATED, 0)
    for name in dir(v1):
        router = getattr(v1, name)
        if not isinstance(router, APIRouter) or router is v1.api_v1_router:
            continue
        module = router.routes[0].endpoint.__module__ if router.routes else ""
        if module in _PUBLIC_ROUTERS:
            assert not [d for d in router.dependencies if _entitlement_of(d) is not None], name
            continue
        if _is_gated_module(module):
            assert any(_entitlement_of(d) == _expected_gate(module) for d in router.dependencies), name
            checked += 1
        for package in _AFTERSALES_GATED:
            if module.startswith(package):
                assert any(_entitlement_of(d) == _AFTERSALES for d in router.dependencies), name
                aftersales[package] += 1
        if module.startswith(_PARTS_PACKAGE):
            gates = [gate for d in router.dependencies if (gate := _entitlement_of(d)) is not None]
            assert parts_gate_problems([(name, module, gates)], switch_routers=_PARTS_SWITCH_ROUTERS) == [], name
            parts += 1
    assert checked == _GATED_ROUTERS, checked
    assert parts == _PARTS_GATED[1], parts
    assert aftersales == {package: routers for package, (_, routers) in _AFTERSALES_GATED.items()}, aftersales
