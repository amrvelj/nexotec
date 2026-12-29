"""KAN-914 (D-A-46, D-A-49, D-A-51, D-A-56, ADR-470): what only a Verwaltung screen shows is
read and written by the Betriebs-Admin and platform staff, by no role — and every read a work
screen makes stays open to the people who work there.

Two halves, both through the real routes:
- every route behind a closed row of the permission matrix refuses a user who holds all seven
  functional roles and not the flag (403; 404 on the bank accounts, ADR-100). The routes are read
  from the application, so one added to a closed row tomorrow is held to it;
- each administration read a work screen makes answers a user of that screen's role without the
  flag. The list is the screens' own calls, named beside each.
"""

import re
import uuid

import pytest

from app.core.auth import AccessRole
from app.core.permissions import CAPABILITY_MATRIX
from app.main import app
from app.platform.organisation.models.dealership import Location
from tests.aftersales.service_order_support import headers, make_betrieb, set_setting
from tests.route_walk import api_routes

S, AS, P, I, F, AU, T = (
    AccessRole.SALES,
    AccessRole.AFTERSALES,
    AccessRole.PARTS,
    AccessRole.INVENTORY,
    AccessRole.FINANCE,
    AccessRole.AUDITOR,
    AccessRole.TECHNICIAN,
)
_EVERY_ROLE = tuple(role for role in AccessRole if role is not AccessRole.PLATFORM_ADMIN)

# D-A-51's list. The first two have no route of their own: legal identity is checked inside the
# Betrieb's PATCH, the usage of a connection is served under `integration_connections`.
CLOSED_ROWS = frozenset(
    {
        "dealership_legal_identity",
        "integration_usage",
        "dealership_settings",
        "banking_details",
        "publishing_profile",
        "branding",
        "document_templates",
        "number_ranges",
        "standard_texts",
        "sending_identities",
        "ai_prompts",
        "worktime_settings",  # KAN-1872
    }
)
_NO_ROUTE = frozenset({"dealership_legal_identity", "integration_usage"})


def _row_of(call) -> str | None:
    """The matrix row a dependency guards, read off `require_read`, `require_write` or the banking gates."""

    name = getattr(call, "__qualname__", "")
    if name.startswith(("require_banking_read.", "require_banking_write.")):
        return "banking_details"
    if not name.startswith(("require_read.", "require_write.")):
        return None
    cells = (cell.cell_contents for cell in call.__closure__ or ())
    return dict(zip(call.__code__.co_freevars, cells, strict=True)).get("capability")


def _closed_routes() -> list[tuple[str, str, str]]:
    """(row, method, path) of every route behind a closed row."""

    return [
        (row, method, path)
        for path, route in api_routes(app.routes)
        for dependency in route.dependant.dependencies
        if (row := _row_of(dependency.call)) in CLOSED_ROWS
        for method in sorted(route.methods - {"HEAD"})
    ]


@pytest.fixture()
def betrieb(client, db_session):
    return make_betrieb(client, db_session)


def _filled(path: str, betrieb) -> str:
    """The route's address in this Betrieb; every other id is one that names nothing — the gate
    answers before the row is looked for."""

    return re.sub(r"\{\w+\}", lambda _: str(uuid.uuid4()), path.replace("{dealership_id}", str(betrieb.id)))


def test_the_closed_rows_are_nobodys_but_the_flags():
    for row in CLOSED_ROWS:
        capability = CAPABILITY_MATRIX[row]
        assert (capability.read_roles, capability.write_roles) == (frozenset(), frozenset()), row
        assert capability.manager_can_read, row


def test_no_role_passes_a_route_behind_a_closed_row(client, betrieb):
    routes = _closed_routes()
    assert {row for row, _, _ in routes} == CLOSED_ROWS - _NO_ROUTE
    assert len(routes) > 40  # the walk saw them; it is not vacuous

    without_the_flag = headers(betrieb, *_EVERY_ROLE, if_match=1)
    answers = {
        (method, path): client.request(method, _filled(path, betrieb), headers=without_the_flag).status_code
        for _, method, path in routes
    }
    expected = {(method, path): 404 if row == "banking_details" else 403 for row, method, path in routes}
    assert answers == expected


# What each role held until KAN-914, one address per right that was withdrawn.
_WITHDRAWN = [
    (F, "GET", "/bank-accounts", 404),
    (AU, "GET", "/bank-accounts", 404),
    (F, "GET", "/mail/business-mailbox", 403),
    (AU, "GET", "/setting-values/parts.prices_entered/history", 403),
    (AU, "GET", "/settings", 403),
    (I, "GET", "/publishing-profile", 403),
    (I, "PATCH", "/publishing-profile", 403),
    (S, "GET", "/public-stock", 403),
    (S, "GET", "/standard-texts", 403),
    (S, "GET", "/ai-prompts", 403),
    (I, "GET", "/ai-prompts", 403),
    (T, "GET", "/branding", 403),
    (S, "GET", "/document-template", 403),
    (S, "GET", "/number-ranges", 403),
    (S, "GET", "/auth-config", 403),
    (AS, "GET", "/setting-areas", 403),
    (P, "GET", "/setting-areas/parts", 403),
]


@pytest.mark.parametrize(("role", "method", "path", "refusal"), _WITHDRAWN)
def test_a_withdrawn_right_is_refused_to_the_role_and_kept_by_the_flag(client, betrieb, role, method, path, refusal):
    address = f"/v1/dealerships/{betrieb.id}{path}"
    body = {"json": {"websiteDomain": "garage-muster.ch"}} if method == "PATCH" else {}

    refused = client.request(method, address, headers=headers(betrieb, role, if_match=1), **body)
    assert refused.status_code == refusal, refused.text

    # The flag opens it whatever the person's role is — the auditor who is given it included (D-A-56).
    admin = client.request(method, address, headers=headers(betrieb, role, manager=True, if_match=1), **body)
    assert admin.status_code == 200, admin.text


# The administration reads the work screens make: role, address below the Betrieb, the caller.
_WORK_READS = [
    (AS, "/locations", "PlannerDayPage, ServiceOrderCreateDialog"),
    (AS, "/planning/resources", "PlannerDayPage, BookingDialog, usePlannerResources"),
    (AS, "/planning/technician-types", "PlannerDayPage"),
    (AS, "/planning/workplace-types", "PlannerDayPage"),
    (AS, "/planning/day?locationId={location}&date={today}", "PlannerDayPage"),
    (AS, "/labour-rate-categories", "PositionDialog"),
    (AS, "/aftersales/service-packages", "PositionDialog"),
    (AS, "", "PositionDialog: the Betrieb's VAT rate"),
    (P, "/parts/units", "ArticleDialog"),
    (P, "/parts/article-groups", "ArticleDialog"),
    (P, "/parts/suppliers", "ArticleDialog"),
    (P, "/parts/reasons", "WriteOffDialog"),
    (P, "/locations?active=true", "ArticleDialog, ArticleShelfDialogs, WriteOffDialog"),
    (P, "", "ArticleDialog: the Betrieb's VAT rate"),
    (P, "/parts/price-entry?locationId={location}", "ArticleDialog"),
    (I, "/locations", "StockIntakeFactsStep"),
    (S, "/contact-groups", "useContactGroups: list, detail and form of a contact"),
    (S, "/address-autocomplete", "useAddressAutocompleteConfig: every address form"),
    (AU, "/audit-log", "the auditor keeps the audit log (D-A-56 takes the configuration only)"),
    (T, "/status", "useStatusPage: the account menu's «Status», every user's"),
]


@pytest.mark.parametrize(("role", "path", "caller"), _WORK_READS, ids=lambda value: str(value).split(":")[0])
def test_a_work_screen_still_reads_what_it_needs_without_the_flag(client, betrieb, role, path, caller):
    address = f"/v1/dealerships/{betrieb.id}{path}".format(location=betrieb.location_id, today="2026-12-28")
    response = client.get(address, headers=headers(betrieb, role))
    assert response.status_code == 200, f"{caller}: {response.text}"


def test_the_new_row_is_read_by_every_role_and_switched_by_the_flag_alone(client, betrieb):
    for role in _EVERY_ROLE:
        for path in ("contact-groups", "address-autocomplete"):
            read = client.get(f"/v1/dealerships/{betrieb.id}/{path}", headers=headers(betrieb, role))
            assert read.status_code == 200, (role, path)
    switched = client.put(
        f"/v1/dealerships/{betrieb.id}/contact-groups/fleet", json={"enabled": True}, headers=headers(betrieb, *_EVERY_ROLE)
    )
    assert switched.status_code == 403, switched.text


def test_the_location_a_role_reads_names_no_bank_account(client, db_session, betrieb):
    """A location stays every role's to read; the account it prints on it is banking (ADR-100)."""

    location = db_session.get(Location, betrieb.location_id)
    account = client.post(
        f"/v1/dealerships/{betrieb.id}/bank-accounts",
        json={"iban": "CH9300762011623852957", "accountHolder": "Muster AG", "bankName": "Musterbank"},
        headers=headers(betrieb, manager=True),
    )
    assert account.status_code == 201, account.text
    location.bank_account_override_id = uuid.UUID(account.json()["id"])
    db_session.commit()

    address = f"/v1/dealerships/{betrieb.id}/locations/{betrieb.location_id}"
    assert client.get(address, headers=headers(betrieb, F)).json()["bankAccountOverrideId"] is None
    assert client.get(address, headers=headers(betrieb, manager=True)).json()["bankAccountOverrideId"] == account.json()["id"]


def test_the_price_entry_of_the_article_dialog(client, db_session, betrieb):
    """P7 for the parts store, location by location, without the settings store's routes."""

    def entered(query: str = "", *roles: AccessRole):
        return client.get(f"/v1/dealerships/{betrieb.id}/parts/price-entry{query}", headers=headers(betrieb, *(roles or (P,))))

    here = f"?locationId={betrieb.location_id}"
    assert entered().json() == {"entered": "gross"}  # not set: «inkl. MWST» (KAN-1268)
    set_setting(db_session, betrieb.id, "parts.prices_entered", "net", location_id=betrieb.location_id)
    assert entered(here).json() == {"entered": "net"}
    assert entered().json() == {"entered": "gross"}

    foreign = entered(f"?locationId={uuid.uuid4()}")
    assert foreign.status_code == 422
    assert foreign.json()["error"]["details"]["reason"] == "unknown_location"
    # The row is the articles' own: a role without it is refused, another Betrieb is not there.
    assert entered("", T).status_code == 403
    other = client.get(f"/v1/dealerships/{uuid.uuid4()}/parts/price-entry", headers=headers(betrieb, P))
    assert other.status_code == 404
