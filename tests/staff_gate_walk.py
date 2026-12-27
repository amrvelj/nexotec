"""Which routes the module gate shuts to Nexotec staff (KAN-1711, ADR-NEW-1711), read off the route
itself — so a route added to a module's working router is judged without anyone naming it.

`require_entitlement` (and `require_any_entitlement`, a surface of two modules) is that gate: on a path
that names a Betrieb it answers staff 404.
`require_administration_entitlement` (Verwaltung) opens to staff, and a route with neither gate is
platform's own; what those answer is for the walk of
`tests/architecture/test_kan1705_dealership_reads_name_no_contact_for_staff.py` to judge. That the gate
really answers 404 on every route found here is asked route by route in
`tests/cross_context/test_kan1711_staff_reach_no_work_of_a_betrieb.py`.
"""

import re

from fastapi.routing import APIRoute

_WORKING_GATES = ("require_entitlement.", "require_any_entitlement.")
_BETRIEB_PATH = re.compile(r"^/v1/dealerships/\{[^}]+\}/")


def names_a_betrieb(path: str) -> bool:
    """`/v1/dealerships/{…}/…`: a route below a Betrieb's id."""

    return _BETRIEB_PATH.match(path) is not None


def shut_to_staff(path: str, route: APIRoute) -> bool:
    """A route below a Betrieb's id behind the working gate. The gate reads the path parameter by its
    name, so a route that calls it otherwise is not counted as shut."""

    return path.startswith("/v1/dealerships/{dealership_id}/") and any(
        getattr(dependency.call, "__qualname__", "").startswith(_WORKING_GATES)
        for dependency in route.dependant.dependencies
    )
