"""KAN-1873 (D-A-52, ADR-496): Nexotec staff set a Betrieb's Verwaltung up and never see who is away or at work.

Worktime is behind no module, so no module gate shuts its routes to staff. Each of its routes is therefore
either a screen of Verwaltung (`session_guard._ADMINISTRATION_MODULE_PREFIXES`, whose worktime part
`tests/platform/test_kan214_activation_gate.py` pins) or carries `refuse_staff_at_work`. A route added later
fails here until it is one of the two."""

import uuid

import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient

from app.core.auth import AccessRole, Principal, get_current_principal
from app.core.errors import register_error_handlers
from app.db import get_db
from app.main import app
from app.platform.identity.session_guard import _ADMINISTRATION_MODULE_PREFIXES
from app.worktime.api.guard import BASE, refuse_staff_at_work
from tests.identity_support import create_dealership
from tests.route_walk import api_routes


def _calls(dependant):
    for dependency in dependant.dependencies:
        yield dependency.call
        yield from _calls(dependency)


def _is_verwaltung(route) -> bool:
    return route.endpoint.__module__.startswith(_ADMINISTRATION_MODULE_PREFIXES)


def unguarded(routes) -> list[str]:
    return [
        f"{sorted(route.methods)} {path}"
        for path, route in routes
        if not _is_verwaltung(route) and refuse_staff_at_work not in _calls(route.dependant)
    ]


def _worktime():
    return [(path, route) for path, route in api_routes(app.routes) if route.endpoint.__module__.startswith("app.worktime.")]


def test_every_worktime_route_is_verwaltung_or_refuses_staff():
    assert len(_worktime()) >= 15
    assert unguarded(_worktime()) == []


def test_verwaltung_stays_open_to_staff():
    shut = [path for path, route in _worktime() if _is_verwaltung(route) and refuse_staff_at_work in _calls(route.dependant)]
    assert shut == []


def _router(**fields) -> APIRouter:
    router = APIRouter(**fields)

    @router.get(f"{BASE}/away")
    def away(dealership_id: uuid.UUID) -> dict[str, bool]:
        return {"seen": True}

    return router


def test_a_router_without_the_gate_is_found():
    assert unguarded(api_routes(_router().routes)) == [f"['GET'] {BASE}/away"]
    assert unguarded(api_routes(_router(dependencies=[Depends(refuse_staff_at_work)]).routes)) == []


@pytest.fixture()
def ask(client, db_session):
    """The gate on a router of its own: what the people's routers answer a principal."""

    betrieb, other = (uuid.UUID(create_dealership(client)) for _ in range(2))
    small = FastAPI()
    register_error_handlers(small)
    small.include_router(_router(dependencies=[Depends(refuse_staff_at_work)]))
    small.dependency_overrides[get_db] = lambda: db_session

    def call(*, roles=(), elsewhere=False, **fields) -> int:
        tenant = other if elsewhere else betrieb
        principal = Principal(
            user_id=uuid.uuid4(), tenant_id=tenant, group_id=uuid.uuid4(), memberships=frozenset({tenant}),
            active_location_id=None, roles=frozenset(roles), **{"is_dealer_manager": False, **fields},
        )
        small.dependency_overrides[get_current_principal] = lambda: principal
        return TestClient(small).get(f"/dealerships/{betrieb}/worktime/away").status_code

    return call


def test_staff_and_another_betrieb_get_404(ask):
    assert ask(roles={AccessRole.TECHNICIAN}) == 200
    assert ask(roles={AccessRole.SALES}, elsewhere=True, is_dealer_manager=True) == 404
    staff = {AccessRole.PLATFORM_ADMIN}
    assert ask(roles=staff) == 404
    assert ask(roles=staff | {AccessRole.AFTERSALES}, is_dealer_manager=True) == 404
    # In a support session of this Betrieb, and of no other (ADR-496).
    assert ask(roles=staff, acting_for=uuid.uuid4()) == 200
    assert ask(roles=staff, acting_for=uuid.uuid4(), elsewhere=True) == 404
