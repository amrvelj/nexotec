"""KAN-872 (ADR-348): what a role may read is the Betrieb's setting, and a role that may not read a
module gets 403 on **every** route of it — writes included. The rows' own `require_read` gates
read the setting too, but a write route names only its write row; the module gate
(`require_module_read`) on every router of the module is what closes those.

Every route served from a module's API packages carries its module's gate, after the entitlement
gate (a module switched off stays 404 for everyone, D-A-04) — and no other route carries one.
The ruled exceptions: the technician's phone (`app.aftersales.api.workshop`): his own work,
not a read of the workshop (ADR-348; KAN-869 is his default); and online booking's public routes
(`app.aftersales.api.public_booking`, ADR-519), which carry no principal at all.
"""

from __future__ import annotations

from app.core.permissions import READ_MODULE_ENTITLEMENT, ReadModule
from tests.route_walk import api_routes

_MODULE_OF_PACKAGE = {
    "app.inventory.api.": ReadModule.STOCK,
    "app.sales.api.": ReadModule.SALES,
    "app.valuation.api.": ReadModule.VALUATIONS,
    "app.aftersales.api.": ReadModule.WORKSHOP,
    "app.planning.api.": ReadModule.WORKSHOP,
    "app.parts.api.": ReadModule.WORKSHOP,
}
_NOT_GATED = {
    "app.aftersales.api.workshop": "the technician's phone — his own work, not a read of the workshop",
    # KAN-1504 (ADR-519): a stranger's page, no principal, so no role to read with; its tenant and the module
    # are judged in the lookup of the page's code (`test_public_routes_have_no_principal.py`).
    "app.aftersales.api.public_booking": "online booking's public page — no principal, no role, no module read",
}


# `require_administration_entitlement` is `require_entitlement` on a module's own Verwaltung router
# (KAN-914 part 2, ADR-472): the same licence, asked of the Betrieb in the path for staff.
_LICENCE_GATES = ("require_entitlement", "require_administration_entitlement")
_GATES = (*_LICENCE_GATES, "require_any_entitlement", "require_module_read")


def _expected(module_name: str) -> ReadModule | None:
    if module_name in _NOT_GATED:
        return None
    return next((m for prefix, m in _MODULE_OF_PACKAGE.items() if module_name.startswith(prefix)), None)


def _order(route) -> list[tuple[str, object]]:
    out = []
    for dependency in route.dependant.dependencies:
        name = getattr(dependency.call, "__qualname__", "")
        kind = name.split(".")[0]
        if kind in _GATES:
            cells = dependency.call.__closure__ or ()
            env = dict(zip(dependency.call.__code__.co_freevars, (c.cell_contents for c in cells)))
            out.append((kind, env.get("module")))
    return out


def _problems(routes) -> tuple[int, list[str]]:
    checked, problems = 0, []
    for path, route in routes:
        expected = _expected(route.endpoint.__module__)
        gates = _order(route)
        modules = [module for kind, module in gates if kind == "require_module_read"]
        where = f"{sorted(route.methods)} {path} ({route.endpoint.__module__})"
        if expected is None:
            if modules:
                problems.append(f"{where}: carries a module read gate it should not")
            continue
        checked += 1
        if modules != [expected]:
            problems.append(f"{where}: module read gate {modules}, expected [{expected}]")
            continue
        kinds = [kind for kind, _ in gates]
        if kinds.index("require_module_read") < max(
            (i for i, kind in enumerate(kinds) if kind != "require_module_read"), default=-1
        ):
            problems.append(f"{where}: the module read gate runs before the entitlement gate")
    return checked, problems


def test_every_route_of_a_module_carries_its_read_gate_after_the_entitlement_gate():
    from app.main import app

    checked, problems = _problems(api_routes(app.routes))
    assert checked > 150  # the walk reaches the modules' routes; it is not vacuous
    assert problems == []


def test_the_sessions_licence_of_a_module_is_its_routers():
    """PR-4: the session's `readableModules` leaves out a module the Betrieb does not hold
    (`READ_MODULE_ENTITLEMENT`). That map names the licence every route of the module asks (the
    shelf routes ask PARTS on top)."""

    from app.main import app

    asked: dict[ReadModule, set] = {}
    for _path, route in api_routes(app.routes):
        gates = _order(route)
        licences = {module for kind, module in gates if kind in _LICENCE_GATES}
        for module in (module for kind, module in gates if kind == "require_module_read"):
            asked[module] = asked.get(module, licences) & licences
    assert asked == {module: {licence} for module, licence in READ_MODULE_ENTITLEMENT.items()}


def test_the_guard_sees_a_router_without_the_gate():
    """Proved red: a module router without the gate, and the gate on a router of no module."""

    from fastapi import APIRouter, Depends, FastAPI

    from app.core.permissions import ModuleCode, require_entitlement, require_module_read

    def endpoint():
        return None

    endpoint.__module__ = "app.inventory.api.fake"
    bare = APIRouter(dependencies=[Depends(require_entitlement(ModuleCode.SALES))])
    bare.add_api_route("/fake", endpoint)

    def other():
        return None

    other.__module__ = "app.contact.api.fake"
    stray = APIRouter(dependencies=[Depends(require_module_read(ReadModule.STOCK))])
    stray.add_api_route("/stray", other)

    def early():
        return None

    early.__module__ = "app.sales.api.fake"
    wrong_order = APIRouter(
        dependencies=[Depends(require_module_read(ReadModule.SALES)), Depends(require_entitlement(ModuleCode.SALES))]
    )
    wrong_order.add_api_route("/early", early)

    fake = FastAPI()
    for router in (bare, stray, wrong_order):
        fake.include_router(router)
    _checked, problems = _problems(api_routes(fake.routes))
    assert len(problems) == 3, problems
