"""KAN-869 (decision 7, KAN-814 criterion 2, check 25 widened): a user whose only role is
`technician` reads no price, cost, margin or valuation figure in any response — «a right, not a
hidden column». Anto, 2026-11-29 and 2026-11-30: the money rows (stock items and their
purchase, condition, VIN correction, Wagenbuch, marketplace publishing, reservation; sales deals,
offers, contracts and their figures; valuations) read «every role but technician»; contacts,
vehicle MDM / the catalogue, configurations, the public stock list and the publishing profile
stay readable for him (ruled exceptions below).

What this proves, by reading the routes (no database): every route of the app, whatever its
method, whose `require_read` / `require_write` / `require_access_role` gates a technician-only,
non-manager principal passes is walked, and its response model is searched field by field,
nested ones too, with check 25's money search (`tests/money_search.py`). A route that names no
matrix row is reachable by every signed-in user, the technician included — that is how the
money rows leaked before this ticket. A route he reaches that declares no response model is
listed with what it answers, since the search cannot read it.

An exception names its route and the exact fields allowed there, so a new money field on a
listed route still fails. A new exception is a ruling of Anto's (business) or a reasoned false
positive, never a silent entry; a listed field or route that is gone leaves the list.
"""

from __future__ import annotations

from app.core.auth import AccessRole
from app.core.permissions import CAPABILITY_MATRIX, may_write
from tests.money_search import models_in, money_fields
from tests.route_walk import api_routes

TECHNICIAN_ONLY = frozenset({AccessRole.TECHNICIAN})

_CATALOGUE_SPEC = frozenset(
    {
        "VehicleSpecBlockRead.base_price",
        "VehicleSpecBlockRead.base_price_year",
        "VehicleSpecBlockRead.price_is_net",
        "VehicleSpecBlockRead.battery_capacity_kwh",
        "VehicleSpecBlockRead.consumption_extra_urban",
        "VehicleSpecBlockRead.consumption_mixed",
        "VehicleSpecBlockRead.consumption_urban",
        "VehicleSpecBlockRead.energy_consumption_kwh",
        "VehicleSpecBlockRead.total_kw",
        "VehicleSpecBlockRead.total_ps",
        "VehicleSpecBlockRead.weight_total_kg",
    }
)
_CATALOGUE_OPTIONS = frozenset(
    {
        "CatalogueColourRead.price",
        "CatalogueOptionRead.price",
        "CatalogueOptionRelationRead.price_in_combination",
        "CatalogueTyreSpecRead.rim_width",
    }
)
_VARIANT = _CATALOGUE_SPEC | {
    "CatalogueVariantPrice.amount",
    "CatalogueVariantPrice.is_net",
    "CatalogueVariantRead.current_price",
}
_CONFIGURATION = _CATALOGUE_SPEC | {
    "ConfigurationOptionRead.price",
    "ConfigurationRead.exterior_colour_surcharge",
    "ConfigurationRead.interior_colour_surcharge",
    "ConfigurationRead.wheels_surcharge",
    "ConfigurationTyreSpecRead.rim_width",
    # KAN-1265 PR 9b (ADR-417): the same option prices and surcharges, read as the lines a host
    # snapshot itemises — no figure the ruled fields above do not already carry.
    "ConfigurationRead.price_lines",
    "ConfigurationPriceLineRead.price",
}
_FINANCING = (
    "delivery_fee_chf",
    "financing_down_payment_chf",
    "financing_effective_rate_pct",
    "financing_nominal_rate_pct",
    "financing_residual_value_chf",
    "price_display_wording",
)
_CONTACT = frozenset({"ContactRead.credit_limit", "ContactRead.vat_registered", "ContactRead.vat_status_confirmed"})
_DEALERSHIP = frozenset({"DealershipRead.vat_liable", "DealershipRead.vat_number", "DealershipRead.vat_rate"})


def _page(model: str) -> frozenset[str]:
    return frozenset({f"{model}.total", f"{model}.total_is_estimate"})


# Anto's rulings (KAN-869, 2026-11-30): what the technician keeps although it carries a price,
# by route ("METHOD path") and the exact fields allowed there.
_RULED: dict[str, tuple[frozenset[str], str]] = {
    "GET /v1/contacts": (
        _CONTACT | _page("ContactPage"),
        "contacts stay readable, the credit limit included (Anto 2026-11-30); `total` is a count",
    ),
    "GET /v1/contacts/{contact_id}": (_CONTACT, "contacts stay readable, the credit limit included (Anto 2026-11-30)"),
    "GET /v1/vehicle-mdm/lookup": (
        _CATALOGUE_SPEC
        | {"CatalogueVariantPrice.amount", "CatalogueVariantPrice.is_net", "SharedVehicleIdentity.list_price"},
        "vehicle MDM stays readable, the list price included (Anto 2026-11-30); the rest are technical data",
    ),
    "GET /v1/vehicle-mdm/{vehicle_id}/catalogue-specification": (
        _CATALOGUE_OPTIONS,
        "the catalogue stays readable, option prices included (Anto 2026-11-30)",
    ),
    "GET /v1/catalogue/variants": (
        _VARIANT | _page("CatalogueVariantPage"),
        "the catalogue stays readable, list prices included (Anto 2026-11-30)",
    ),
    "GET /v1/catalogue/variants/{model_variant_id}": (
        _VARIANT,
        "the catalogue stays readable, the list price included (Anto 2026-11-30)",
    ),
    "GET /v1/catalogue/variants/{model_variant_id}/specification": (
        _CATALOGUE_OPTIONS,
        "the catalogue stays readable, option prices included (Anto 2026-11-30)",
    ),
    "POST /v1/catalogue/variants/{model_variant_id}/details/reload": (
        _CATALOGUE_OPTIONS,
        "the catalogue's reload answers its specification (Anto 2026-11-30)",
    ),
    "GET /v1/configurations/{configuration_id}": (
        _CONFIGURATION,
        "configurations stay readable; surcharges are list prices (Anto 2026-11-30)",
    ),
    "GET /v1/vehicle-mdm/{vehicle_id}/configuration": (
        _CONFIGURATION,
        "configurations stay readable (Anto 2026-11-30)",
    ),
    "GET /v1/dealerships/{dealership_id}/public-stock": (
        frozenset({"PublicStockListingRead.price_chf", "PublicStockRead.total"}),
        "the public stock list is what the website shows (Anto 2026-11-30); `total` is a count",
    ),
    "GET /v1/dealerships/{dealership_id}/publishing-profile": (
        frozenset(
            f"{model}.{field}" for model in ("PublishingProfileRead", "LocationOverrideRead") for field in _FINANCING
        ),
        "the publishing profile is public: delivery fee and financing example (Anto 2026-11-30)",
    ),
    "GET /v1/dealerships/{dealership_id}/publishing-profile/effective": (
        frozenset(f"EffectiveProfileRead.{field}" for field in _FINANCING),
        "the publishing profile is public (Anto 2026-11-30)",
    ),
}

# Fields the money search finds that are no money (technical reading, KAN-869).
_NOT_MONEY: dict[str, tuple[frozenset[str], str]] = {
    "GET /v1/dealerships/{dealership_id}": (
        _DEALERSHIP,
        "`vat_number` is an identifier, `vat_liable` a flag, `vat_rate` the statutory rate",
    ),
    "GET /v1/dealerships/{dealership_id}/branding": (
        frozenset({"BrandingPlacements.price_tag"}),
        "where the price badge is placed, not a price",
    ),
    "GET /v1/dealerships/{dealership_id}/settings": (
        frozenset({"DealershipSettingsRead.cash_rounding"}),
        "the rounding step of a total, not a figure",
    ),
    "GET /v1/dealerships/{dealership_id}/setting-areas/{area}": (
        frozenset(
            {"SettingDeclarationRead.divides", "SettingDeclarationRead.maximum", "SettingDeclarationRead.minimum"}
        ),
        "a setting's declared bounds",
    ),
    "GET /v1/platform/ui-translations": (_page("UiTranslationKeyPage"), "`total` is a count of keys"),
    "GET /v1/vehicle-mdm/search": (_page("VehicleMdmPage"), "`total` is a count"),
    "GET /v1/catalogue/facets": (
        frozenset({"CatalogueNumericFacet.max", "CatalogueNumericFacet.min"}),
        "a numeric facet's range (power, year)",
    ),
}

# Routes he reaches that declare no response model: what each answers instead.
_NO_MODEL: dict[str, str] = {
    "GET /v1/readyz": "the readiness probe",
    "GET /v1/dealerships/{dealership_id}/branding/assets/{kind}": "a logo image",
    "GET /v1/dealerships/{dealership_id}/branding/locations/{location_id}/logo": "a logo image",
    "GET /v1/dealerships/{dealership_id}/branding/preview": "the document header as a PDF, with a title only",
    "GET /v1/dealerships/{dealership_id}/publishing-profile/agb": "the published terms (public)",
    "GET /v1/dealerships/{dealership_id}/publishing-profile/images/{image_id}": "a published image (public)",
    "GET /v1/document-links/current": "the contact's document: unauthenticated, the link's token is the whole authority (ADR-193)",
    "GET /v1/document-links/current/logo": "the sender's logo, by the link's token",
    "POST /v1/integrations/messaging/twilio-status": "200, no body: a provider's delivery report (KAN-217 PR-8)",
    "GET /v1/integrations/messaging/{connection_id}/meta-webhook": "Meta's challenge echoed as text (KAN-217 PR-8)",
    "POST /v1/integrations/messaging/{connection_id}/meta-webhook": "200, no body: a provider's delivery report",
    "GET /v1/me/signature": "his own signature image",
    "GET /v1/me/photo": "his own photo",
    "POST /v1/auth/password-reset/request": "202, no body",
    "POST /v1/auth/password-reset/confirm": "204, no body",
    "DELETE /v1/dealerships/{dealership_id}/standard-texts/{category}/{text_id}": "204, no body",
    "DELETE /v1/integrations/mail/own-mailbox/{mailbox_id}": "204, no body",
    "DELETE /v1/me/preferences/{scope}": "204, no body",
    "DELETE /v1/me/grid-layouts": "204, no body",
    "DELETE /v1/me/push-subscriptions/{subscription_id}": "204, no body",
    "DELETE /v1/auth/sessions/{session_id}": "204, no body",
    "DELETE /v1/auth/mfa/totp": "204, no body",
    "DELETE /v1/auth/mfa/passkeys/{passkey_id}": "204, no body",
}


def _gates(dependant, found: list) -> list:
    for dependency in dependant.dependencies:
        call = dependency.call
        name = getattr(call, "__qualname__", "")
        if name.startswith(("require_read.", "require_write.", "require_access_role.")) or "banking" in name:
            cells = getattr(call, "__closure__", None) or ()
            found.append((name.split(".")[0], dict(zip(call.__code__.co_freevars, (c.cell_contents for c in cells)))))
        _gates(dependency, found)
    return found


def technician_reaches(route) -> bool:
    """Whether a technician-only, non-manager principal passes every role gate of the route."""

    for kind, env in _gates(route.dependant, []):
        if kind == "require_read":
            cap = env["cap"]
            if not (cap.read_roles is None or TECHNICIAN_ONLY & cap.read_roles):
                return False
        elif kind == "require_write":
            if not may_write(env["capability"], roles=TECHNICIAN_ONLY, is_dealer_manager=False):
                return False
        elif kind == "require_access_role":
            if not TECHNICIAN_ONLY & env["allowed_set"]:
                return False
        else:  # the banking rows: 404 for a technician
            return False
    return True


def _leaf(finding: str) -> str:
    """`ContactPage.items → ContactRead.credit_limit (a Decimal …)` -> `ContactRead.credit_limit`."""

    return finding.split(" → ")[-1].split(" (")[0]


def _walk() -> tuple[int, list[str], set[str]]:
    from app.main import app

    walked, problems, listed = 0, [], set()
    for path, route in api_routes(app.routes):
        if route.endpoint.__name__ == "spa_catch_all" or not technician_reaches(route):
            continue  # the SPA's files, never data
        for method in sorted(route.methods - {"HEAD"}):
            key = f"{method} {path}"
            walked += 1
            if route.response_model is None:
                if key in _NO_MODEL:
                    listed.add(key)
                else:
                    problems.append(f"{key}: no response model to search — say what it answers in _NO_MODEL")
                continue
            found = {_leaf(f) for model in models_in(route.response_model) for f in money_fields(model)}
            allowed, _reason = _RULED.get(key) or _NOT_MONEY.get(key) or (frozenset(), "")
            problems += [f"{key}: {field}" for field in sorted(found - allowed)]
            problems += [f"{key}: {field} is listed but no longer found" for field in sorted(allowed - found)]
            if allowed:
                listed.add(key)
    return walked, problems, listed


def test_no_route_a_technician_reaches_carries_money():
    walked, problems, listed = _walk()
    assert walked > 100  # the walk reaches the routes; it is not vacuous
    assert not problems, "\n".join(problems)
    # A listed route he no longer reaches leaves the list.
    assert set(_RULED) | set(_NOT_MONEY) | set(_NO_MODEL) == listed


def test_the_walk_sees_the_gates():
    """Proved red: a money row's route is refused him, and a platform staff route too."""

    from app.main import app

    reach = {f"{min(route.methods)} {path}": technician_reaches(route) for path, route in api_routes(app.routes)}
    assert reach["GET /v1/sales/offers"] is False
    assert reach["GET /v1/valuations"] is False
    assert reach["POST /v1/dealerships"] is False  # onboarding: platform staff only
    assert reach["GET /v1/technician/today"] is True


def test_the_money_rows_exclude_the_technician_and_no_one_else():
    every_other_role = frozenset(AccessRole) - {AccessRole.TECHNICIAN, AccessRole.PLATFORM_ADMIN}
    for row in (
        "stock_items",
        "stock_acquisition",
        "stock_condition",
        "stock_vin_correction",
        "wagenbuch",
        "marketplace_publishing",
        "stock_reservation",
        "sales_offers",
        "sales_contracts",
        "contract_lifecycle",
        "commercial_figures",
        "valuations",
        "valuation_use_reversal",
    ):
        assert CAPABILITY_MATRIX[row].read_roles == every_other_role, row
    for row in ("contacts", "vehicle_mdm", "configurations", "publishing_profile"):
        assert CAPABILITY_MATRIX[row].read_roles is None, row
