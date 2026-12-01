"""KAN-869 (decision 7, KAN-814 criterion 2, check 25 widened): a user whose only role is
`technician` reads no price, cost, margin or valuation figure in any response — «a right, not a
hidden column». Anto, 2026-11-29 and 2026-11-30: the money rows (stock items and their
purchase, condition, VIN correction, Wagenbuch, marketplace publishing, reservation; sales deals,
offers, contracts and their figures; valuations) read «every role but technician»; contacts,
vehicle MDM / the catalogue, configurations, the public stock list and the publishing profile
stay readable for him (ruled exceptions below).

What this proves, by reading the routes (no database): every GET route of the app whose
`require_read` / `require_write` gates a technician-only, non-manager principal passes is walked,
and its response model is searched field by field, nested ones too, with check 25's money search
(`tests/aftersales/test_kan814_clock.py`). A route that names no matrix row is reachable by every
signed-in user, the technician included — that is how the money rows leaked before this ticket.
A route on the list below is a ruling or a field that only looks like money; a new one is a
ruling of Anto's (business) or a reasoned false positive, never a silent entry.
"""

from __future__ import annotations

from app.core.auth import AccessRole
from app.core.permissions import CAPABILITY_MATRIX, may_write
from tests.aftersales.test_kan814_clock import _models_in, _money_fields
from tests.route_walk import api_routes

TECHNICIAN_ONLY = frozenset({AccessRole.TECHNICIAN})

# Anto's rulings (KAN-869, 2026-11-30): what the technician keeps although it carries a price.
_RULED: dict[str, str] = {
    "/v1/contacts": "contacts stay readable (credit limit included; Anto 2026-11-30)",
    "/v1/contacts/{contact_id}": "contacts stay readable (credit limit included; Anto 2026-11-30)",
    "/v1/vehicle-mdm/lookup": "vehicle MDM stays readable (list price; Anto 2026-11-30)",
    "/v1/vehicle-mdm/search": "vehicle MDM stays readable; `total` is a count",
    "/v1/vehicle-mdm/{vehicle_id}/catalogue-specification": "the catalogue stays readable (option prices; Anto 2026-11-30)",
    "/v1/catalogue/facets": "the catalogue stays readable (numeric facet ranges)",
    "/v1/catalogue/variants": "the catalogue stays readable (list prices; Anto 2026-11-30)",
    "/v1/catalogue/variants/{model_variant_id}": "the catalogue stays readable (list price; Anto 2026-11-30)",
    "/v1/catalogue/variants/{model_variant_id}/specification": "the catalogue stays readable (option prices)",
    "/v1/configurations/{configuration_id}": "configurations stay readable (surcharges are list prices; Anto 2026-11-30)",
    "/v1/vehicle-mdm/{vehicle_id}/configuration": "configurations stay readable (Anto 2026-11-30)",
    "/v1/dealerships/{dealership_id}/public-stock": "the public stock list is what the website shows (Anto 2026-11-30)",
    "/v1/dealerships/{dealership_id}/publishing-profile": "the publishing profile is public (delivery fee; Anto 2026-11-30)",
    "/v1/dealerships/{dealership_id}/publishing-profile/effective": "the publishing profile is public (Anto 2026-11-30)",
}

# Fields the money search finds that are no money (technical reading, KAN-869).
_NOT_MONEY: dict[str, str] = {
    "/v1/dealerships": "`vat_number` is an identifier, `vat_liable` a flag, `vat_rate` the statutory rate",
    "/v1/dealerships/{dealership_id}": "`vat_number` is an identifier, `vat_liable` a flag, `vat_rate` the statutory rate",
    "/v1/dealerships/{dealership_id}/branding": "`price_tag` is where the price badge is placed, not a price",
    "/v1/dealerships/{dealership_id}/settings": "`cash_rounding` is the rounding step of a total, not a figure",
    "/v1/dealerships/{dealership_id}/setting-areas/{area}": "a setting's declared bounds (`minimum`, `maximum`, `divides`)",
    "/v1/platform/ui-translations": "`total` is a count of keys",
}


def _gates(dependant, found: list) -> list:
    for dependency in dependant.dependencies:
        call = dependency.call
        name = getattr(call, "__qualname__", "")
        if name.startswith(("require_read.", "require_write.")) or "banking" in name:
            cells = getattr(call, "__closure__", None) or ()
            found.append((name.split(".")[0], dict(zip(call.__code__.co_freevars, (c.cell_contents for c in cells)))))
        _gates(dependency, found)
    return found


def technician_reaches(route) -> bool:
    """Whether a technician-only, non-manager principal passes every matrix gate of the route."""

    for kind, env in _gates(route.dependant, []):
        if kind == "require_read":
            cap = env["cap"]
            if not (cap.read_roles is None or TECHNICIAN_ONLY & cap.read_roles):
                return False
        elif kind == "require_write":
            if not may_write(env["capability"], roles=TECHNICIAN_ONLY, is_dealer_manager=False):
                return False
        else:  # the banking rows: 404 for a technician
            return False
    return True


def _money_on_reachable_routes() -> tuple[int, list[str], set[str]]:
    from app.main import app

    walked, problems, listed = 0, [], set()
    for path, route in api_routes(app.routes):
        if "GET" not in route.methods or route.response_model is None or not technician_reaches(route):
            continue
        walked += 1
        found = [field for model in _models_in(route.response_model) for field in _money_fields(model)]
        if not found:
            continue
        if path in _RULED or path in _NOT_MONEY:
            listed.add(path)
            continue
        problems += [f"{path}: {field}" for field in found]
    return walked, problems, listed


def test_no_route_a_technician_reaches_carries_money():
    walked, problems, listed = _money_on_reachable_routes()
    assert walked > 50  # the walk reaches the routes; it is not vacuous
    assert not problems, "\n".join(problems)
    # A listed route that no longer carries a money-looking field, or that he no longer reaches, leaves the list.
    assert set(_RULED) | set(_NOT_MONEY) == listed


def test_the_money_rows_exclude_the_technician_and_no_one_else():
    every_other_role = frozenset(AccessRole) - {AccessRole.TECHNICIAN, AccessRole.PLATFORM_ADMIN}
    for row in (
        "stock_items", "stock_acquisition", "stock_condition", "stock_vin_correction", "wagenbuch",
        "marketplace_publishing", "stock_reservation", "sales_offers", "sales_contracts", "contract_lifecycle",
        "commercial_figures", "valuations", "valuation_use_reversal",
    ):
        assert CAPABILITY_MATRIX[row].read_roles == every_other_role, row
    for row in ("contacts", "vehicle_mdm", "configurations", "publishing_profile"):
        assert CAPABILITY_MATRIX[row].read_roles is None, row
