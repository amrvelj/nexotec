"""KAN-914 part 2, criteria 16 and 21 (D-A-47, D-A-52): what a Nexotec employee enters while taking
on a Betrieb, section by section of its Verwaltung — by the Betrieb's id in the path, from the
employee's own session, before the Betrieb is activated. Every write succeeds, belongs to the
dealer's Betrieb and names the employee, never the dealer, in the audit log with the values before
and after. One test per section, so a section that stops working names itself.

What stays the dealer's own act (criterion 20) is asked at the end and refused.
"""

import datetime as dt
import json
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.audit_model import AuditEvent
from app.core.permissions import ModuleCode
from app.platform.organisation.models.dealership import Dealership, DealershipStatus
from tests import setup_checklist_support as s
from tests.identity_support import new_email
from tests.platform_tenant_support import create_staff, staff_session_headers

_LOCALES = Path(__file__).resolve().parents[2] / "frontend/apps/dms/src/i18n/locales"
# The other three languages hold the same keys (`localeKeyParity.test.ts`).
FIELD_LABELS = frozenset(json.loads((_LOCALES / "de" / "staffChanges.json").read_text())["fields"])
SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 200"><rect width="600" height="200"/></svg>'


class Commissioning:
    """One employee working in one Betrieb that is still being set up."""

    def __init__(self, client, db) -> None:
        self.client, self.db = client, db
        self.id = s.pending_dealership(client, db, modules=(ModuleCode.SALES, ModuleCode.AFTERSALES, ModuleCode.PARTS))
        self.staff = create_staff(client, firstName="Petra", lastName="Support")
        self.headers = staff_session_headers(self.staff)
        self.wrote = False

    def call(self, method: str, path: str, *, version: int | None = None, ok: int = 200, **kwargs):
        headers = {**self.headers, **({"If-Match": str(version)} if version is not None else {}), **kwargs.pop("headers", {})}
        response = self.client.request(method, f"/v1/dealerships/{self.id}{path}", headers=headers, **kwargs)
        assert response.status_code == ok, (method, path, response.status_code, response.text)
        self.wrote = self.wrote or (method != "GET" and response.is_success)
        return response.json() if response.content else None

    def dealership(self) -> dict:
        return self.call("GET", "")

    def location(self) -> dict:
        return self.call("GET", "/locations")["items"][0]

    def staff_made_user(self) -> str:
        body = {
            "firstName": "Sandra", "lastName": "Meier", "email": new_email("sandra"), "role": "technician",
            "accessRoles": ["aftersales"], "isDealerManager": False,
        }
        return self.call("POST", "/users", json=body, ok=201)["id"]

    def audited(self, entity_type: str, action: str) -> AuditEvent:
        """The newest audit row of that write: the dealer's Betrieb as subject, the employee as actor."""

        self.db.expire_all()
        row = self.db.scalars(
            select(AuditEvent)
            .where(AuditEvent.tenant_id == self.id, AuditEvent.entity_type == entity_type, AuditEvent.action == action)
            .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
        ).first()
        assert row is not None, f"no audit row «{entity_type}» «{action}» on the Betrieb"
        assert str(row.actor_id) == self.staff["id"], (entity_type, action, row.actor_id)
        return row


@pytest.fixture()
def work(client, db_session) -> Commissioning:
    commissioning = Commissioning(client, db_session)
    yield commissioning
    rows = commissioning.call("GET", "/staff-changes?limit=100")["items"]
    # Criterion 19: «Änderungen durch Nexotec» holds each write and has a word for each field of it.
    assert rows or not commissioning.wrote
    unnamed = {(row["area"], change["field"]) for row in rows for change in row["changes"]} - {
        (row["area"], field) for row in rows for field in FIELD_LABELS
    }
    assert not unnamed, f"no label in staffChanges.json for {sorted(unnamed)}"
    assert "other" not in {row["area"] for row in rows}


def test_legal_identity_vat_and_the_registered_address(work):
    version = work.dealership()["version"]
    body = {"legalName": "Garage Neu AG", "vatLiable": True, "vatRate": "8.10", "confirmation": True}
    work.call("PATCH", "", version=version, json=body)
    row = work.audited("dealership", "update")
    assert row.before["legal_name"] == "Garage Musterbetrieb AG" and row.after["legal_name"] == "Garage Neu AG"
    assert (row.before["vat_rate"], row.after["vat_rate"]) == (None, "8.10")


def test_fiscal_defaults(work):
    version = work.call("GET", "/settings")["version"]
    work.call("PATCH", "/settings", version=version, json={"defaultPaymentTermsDays": 10})
    row = work.audited("dealership_settings", "update")
    assert (row.before, row.after) == ({"default_payment_terms_days": 30}, {"default_payment_terms_days": 10})


def test_bank_accounts(work):
    body = {"accountHolder": "Garage Neu AG", "bankName": "ZKB", "iban": "CH9300762011623852957"}
    account = work.call("POST", "/bank-accounts", json=body, ok=201)
    assert work.audited("dealership_bank_account", "create").after["iban"] == body["iban"]
    work.call("PATCH", f"/bank-accounts/{account['id']}", version=1, json={"label": "Hauptkonto"})
    row = work.audited("dealership_bank_account", "update")
    assert (row.before, row.after) == ({"label": None}, {"label": "Hauptkonto"})
    work.call("DELETE", f"/bank-accounts/{account['id']}", version=2, ok=204)
    assert work.audited("dealership_bank_account", "delete").before["iban"] == body["iban"]


def test_number_ranges_open_and_frozen(work):
    [offer] = [r for r in work.call("GET", "/number-ranges")["items"] if r["documentType"] == "offer"]
    changed = work.call("PATCH", "/number-ranges/offer", version=offer["version"], json={"startValue": 500})
    row = work.audited("number_range", "number_range_updated")
    assert (row.before["startValue"], row.after["startValue"]) == (offer["startValue"], 500)

    from app.platform.organisation.models.number_range import NumberRange

    frozen = work.db.get(NumberRange, row.entity_id)
    frozen.frozen_at = dt.datetime.now(dt.UTC)
    work.db.commit()
    refused = work.call("PATCH", "/number-ranges/offer", version=changed["version"], json={"startValue": 900}, ok=422)
    assert refused["error"]["details"]["reason"] == "number_range_reason_required"
    work.call(
        "PATCH", "/number-ranges/offer", version=changed["version"], json={"startValue": 900, "reason": "Altsystem"}
    )
    assert work.audited("number_range", "number_range_frozen_changed").reason == "Altsystem"


def test_locations_opening_hours_and_closures(work):
    address = {
        "addressStreet": "Technikumstrasse", "addressHouseNumber": "8", "addressPostalCode": "8400",
        "addressLocality": "Winterthur", "addressCanton": "ZH", "addressCountry": "CH",
    }
    created = work.call("POST", "/locations", json={"code": "WTH", "name": "Winterthur", **address}, ok=201)
    assert work.audited("location", "create").after["name"] == "Winterthur"
    work.call("PATCH", f"/locations/{created['id']}", version=created["version"], json={"phone": "+41521112233"})
    row = work.audited("location", "update")
    assert (row.before, row.after) == ({"phone": None}, {"phone": "+41521112233"})

    path = f"/locations/{created['id']}/opening-hours"
    now = work.call("GET", path)
    hours = {"perDepartment": False, "hours": [{"weekday": 1, "opensAt": "08:00", "closesAt": "17:00"}]}
    work.call("PUT", path, version=now["locationVersion"], json=hours)
    assert work.audited("location_opening_hours", "update").after is not None

    closure = {"startsOn": "2027-07-19", "endsOn": "2027-07-31", "reason": "Betriebsferien"}
    work.call("POST", f"/locations/{created['id']}/closures", json=closure, ok=201)
    assert work.audited("location_closure", "create").after["reason"] == "Betriebsferien"


def test_logo_colours_and_letterhead(work):
    version = work.dealership()["version"]
    branding = work.call(
        "PUT", "/branding/assets/primary", version=version, content=SVG, headers={"Content-Type": "image/svg+xml"}
    )
    assert work.audited("dealership", "branding_asset_set").after is not None
    work.call("PATCH", "/branding", version=branding["version"], json={"primaryColor": "#112233"})
    row = work.audited("dealership", "branding_updated")
    assert row.before["brand_primary_color"] != "#112233" and row.after["brand_primary_color"] == "#112233"
    template = work.call("GET", "/document-template")
    work.call("PATCH", "/document-template", version=template["version"], json={"headerNoteDe": "Ihre Garage in Zürich"})
    assert work.audited("document_template", "create").after["header_note_de"] == "Ihre Garage in Zürich"


def test_standard_texts(work):
    body = {"language": "de", "title": "Gruss", "body": "Freundliche Grüsse", "appliesTo": "offer", "slot": "footer"}
    text = work.call("POST", "/standard-texts/document", json=body, ok=201)
    assert work.audited("standard_text", "create").after["title"] == "Gruss"
    work.call("PATCH", f"/standard-texts/document/{text['id']}", version=text["version"], json={"title": "Schluss"})
    row = work.audited("standard_text", "update")
    assert (row.before["title"], row.after["title"]) == ("Gruss", "Schluss")
    work.call("DELETE", f"/standard-texts/document/{text['id']}", version=text["version"] + 1, ok=204)
    assert work.audited("standard_text", "delete").before is not None


def test_stored_values_and_sign_in_rules(work):
    work.call("PUT", "/setting-values/labour_rates.time_unit", version=0, json={"value": {"choice": "hours"}})
    assert work.audited("setting_value", "setting.edit").after is not None
    config = work.call("GET", "/auth-config")
    work.call("PUT", "/auth-config", version=config["version"], json={"mfaEnforced": not config["mfaEnforced"]})
    row = work.audited("dealership", "auth_config_set")
    assert row.before != row.after


def test_contact_groups_and_address_entry(work, db_session):
    from app.platform.reference.models.reference_data import ReferenceList, ReferenceValue

    ref = ReferenceList(list_code="contact_group")
    db_session.add(ref)
    db_session.flush()
    db_session.add(ReferenceValue(
        list_id=ref.id, value_code="fleet", label_de="Flotte", label_fr="Flotte", label_it="Flotta", label_en="Fleet",
        sort_order=1, active=True,
    ))
    db_session.commit()
    work.call("PUT", "/contact-groups/fleet", json={"enabled": True})
    assert work.audited("dealership", "update").after is not None
    version = work.call("GET", "/settings")["version"]
    work.call("PATCH", "/settings", version=version, json={"addressAutocompleteEnabled": False})
    assert work.audited("dealership_settings", "update").after == {"address_autocomplete_enabled": False}


def test_labour_categories_and_rates(work):
    work.call("PUT", "/setting-values/labour_rates.rates_entered", version=0, json={"value": {"choice": "net"}})
    category = work.call("POST", "/labour-rate-categories", json={"name": "Mechanik"}, ok=201)
    assert work.audited("labour_rate_category", "create").after["name"] == "Mechanik"
    rate = {"amount": "140.00", "entered": "net", "locationId": work.location()["id"], "validFrom": "2031-01-01"}
    work.call("POST", f"/labour-rate-categories/{category['id']}/rates", json=rate, ok=201)
    assert work.audited("labour_rate", "create").after is not None


def test_planner_resources(work):
    kind = work.call("POST", "/planning/workplace-types", json={"name": "Hebebühne"}, ok=201)
    assert work.audited("planning_workplace_type", "create").after["name"] == "Hebebühne"
    body = {"kind": "workplace", "name": "Lift 1", "locationId": work.location()["id"], "workplaceTypeId": kind["id"]}
    lift = work.call("POST", "/planning/resources", json=body, ok=201)
    assert work.audited("planning_resource", "create").after["name"] == "Lift 1"
    work.call("PATCH", f"/planning/resources/{lift['id']}", version=lift["version"], json={"name": "Lift A"})
    row = work.audited("planning_resource", "update")
    assert (row.before["name"], row.after["name"]) == ("Lift 1", "Lift A")
    person = {"kind": "person", "userId": work.staff_made_user(), "locationId": work.location()["id"]}
    sandra = work.call("POST", "/planning/resources", json=person, ok=201)
    assert work.audited("planning_resource", "create").after["userId"] == sandra["userId"]


def test_breaks_and_pattern_templates(work):
    znueni = {"name": "Znüni", "startsAt": "09:00", "endsAt": "09:20", "weekdays": [1, 2, 3, 4, 5], "locationId": None,
              "countsAsWorkingTime": False}
    kept = work.call("POST", "/worktime/breaks", json=znueni, ok=201)
    assert work.audited("worktime_break", "create").after["name"] == "Znüni"
    work.call("PUT", f"/worktime/breaks/{kept['id']}", version=1, json={**znueni, "endsAt": "09:15", "countsAsWorkingTime": True})
    row = work.audited("worktime_break", "update")
    assert (row.before["endsAt"], row.after["endsAt"]) == ("09:20", "09:15")
    day = {"weekday": 1, "startsAt": "07:30", "endsAt": "12:00"}
    full = {"name": "Vollzeit", "stamps": True, "twoWeeks": False, "isFullTime": True, "days": [day]}
    template = work.call("POST", "/worktime/templates", json=full, ok=201)
    assert work.audited("worktime_template", "create").after["name"] == "Vollzeit"
    work.call("DELETE", f"/worktime/templates/{template['id']}", version=1, ok=204)
    assert work.audited("worktime_template", "delete").before["name"] == "Vollzeit"


def test_absence_categories(work):
    [holidays, *others] = work.call("GET", "/worktime/absence-categories")["items"]
    path = f"/worktime/absence-categories/{holidays['id']}"
    # Nexotec's set is copied by nobody in particular: no change of the employee who looked first.
    assert work.call("GET", "/staff-changes")["items"] == []
    work.call("POST", f"{path}/confirmation", version=1)
    assert work.audited("worktime_absence_category", "confirm").after["name"] == "Ferien"
    entry = {key: holidays[key] for key in (
        "name", "nameTranslations", "countsAsWorkingTime", "takesHolidayDays", "isActive", "sortOrder"
    )}
    work.call("PUT", path, version=2, json={**entry, "colour": "cyan", "needsApproval": False, "visibleToAll": False})
    [change, _confirmed] = work.call("GET", "/staff-changes")["items"]
    assert (change["area"], change["subject"], {c["field"] for c in change["changes"]}) == (
        "working_time", "Ferien", {"colour", "needsApproval", "visibleToAll"}
    )
    work.call("DELETE", f"/worktime/absence-categories/{others[0]['id']}", version=1, ok=204)
    assert work.audited("worktime_absence_category", "delete").before["name"] == "Krankheit"


def test_a_users_working_pattern(work):
    user_id = work.staff_made_user()
    path = f"/worktime/people/{user_id}/patterns"
    monday = {"weekday": 1, "startsAt": "07:30", "endsAt": "12:00"}
    pattern = {"validFrom": "2099-01-05", "stamps": True, "twoWeeks": False, "days": [monday]}
    kept = work.call("POST", path, version=0, json=pattern, ok=201)["upcoming"][0]
    row = work.audited("worktime_person", "create")
    assert (row.before, row.after["userId"], row.after["validFrom"]) == (None, user_id, "2099-01-05")
    work.call("PUT", f"{path}/{kept['id']}", version=1, json={**pattern, "stamps": False})
    row = work.audited("worktime_person", "update")
    assert (row.before["stamps"], row.after["stamps"]) == (True, False)
    [change, entered] = [r for r in work.call("GET", "/staff-changes")["items"] if r["area"] == "working_time"]
    assert (change["subject"], [c["field"] for c in change["changes"]]) == ("Sandra Meier", ["stamps"])
    assert (entered["kind"], entered["subject"]) == ("created", "Sandra Meier")
    work.call("DELETE", f"{path}/{kept['id']}", version=2)
    assert work.audited("worktime_person", "delete").before["validFrom"] == "2099-01-05"


def test_service_catalogue(work):
    body = {"name": "Radwechsel", "positions": [{"kind": "text", "text": "Räder einlagern"}]}
    package = work.call("POST", "/aftersales/service-packages", json=body, ok=201)
    assert work.audited("service_package", "create").after["name"] == "Radwechsel"
    work.call("PUT", f"/aftersales/service-packages/{package['id']}", version=package["version"], json={"name": "Reifenwechsel"})
    row = work.audited("service_package", "update")
    assert (row.before["name"], row.after["name"]) == ("Radwechsel", "Reifenwechsel")
    # KAN-1389: a kind of work, beside the catalogue.
    kind = work.call("POST", "/aftersales/work-kinds", json={"name": "Diagnose", "needs": {"noWorkplaceNeeded": True}},
                     ok=201)
    assert work.audited("service_work_kind", "create").after["noWorkplaceNeeded"] is True
    work.call("PUT", f"/aftersales/work-kinds/{kind['id']}", version=kind["version"], json={"name": "Fehlersuche"})
    assert work.audited("service_work_kind", "update").after["name"] == "Fehlersuche"


def test_parts_master_data(work):
    unit = work.call("POST", "/parts/units", json={"name": "Dose"}, ok=201)
    work.call("PATCH", f"/parts/units/{unit['id']}", version=unit["version"], json={"name": "Dosen"})
    row = work.audited("parts_unit", "update")
    assert (row.before["name"], row.after["name"]) == ("Dose", "Dosen")
    work.call("POST", "/parts/article-groups", json={"name": "Reifen"}, ok=201)
    assert work.audited("parts_article_group", "create").after["name"] == "Reifen"
    work.call("POST", "/parts/reasons", json={"name": "Bruch", "kind": "write_off"}, ok=201)
    assert work.audited("parts_reason", "create").after["name"] == "Bruch"


def test_the_valuations_deductions(work):
    """KAN-1435: the list «Abzüge»; the page «Änderungen durch Nexotec» names the row and what became of it."""

    path = "/valuations/deduction-presets"
    row = work.call("POST", path, json={"label": "Kratzer", "amount": "600.00"}, ok=201)
    row = work.call("PATCH", f"{path}/{row['id']}", version=row["version"], json={"amount": "650.00"})
    changed = work.audited("valuation_deduction_preset", "deduction_preset_changed")
    assert (changed.before["amount"], changed.after["amount"]) == ("600.00", "650.00")
    work.call("DELETE", f"{path}/{row['id']}", version=row["version"], ok=204)

    listed = work.call("GET", "/staff-changes?limit=100")["items"]
    assert [(item["area"], item["kind"], item["subject"]) for item in listed if item["area"] == "valuations"] == [
        ("valuations", kind, "Kratzer") for kind in ("removed", "changed", "created")
    ]


def test_users_and_the_flag(work):
    body = {
        "firstName": "Maria", "lastName": "Chefin", "email": new_email("maria"), "role": "gm",
        "accessRoles": ["sales"], "isDealerManager": True,
    }
    boss = work.call("POST", "/users", json=body, ok=201)
    assert work.audited("user", "create").after is not None
    second = work.call("POST", "/users", json={**body, "firstName": "Beat", "email": new_email("beat"), "isDealerManager": False}, ok=201)
    work.call("PATCH", f"/users/{second['id']}", version=second["version"], json={"department": "Werkstatt", "phone": "+41791112233"})
    row = work.audited("user", "update")
    # Contact details are named as changed, without their values (KAN-201's rule).
    assert (row.before, row.after) == ({"department": None}, {"department": "Werkstatt", "changed": ["phone"]})
    assert boss["isDealerManager"] is True
    work.call("PUT", f"/users/{second['id']}/manager-flag", version=second["version"] + 1, json={"isDealerManager": True})
    row = work.audited("user", "manager_flag_set")
    assert (row.before["is_dealer_manager"], row.after["is_dealer_manager"]) == (False, True)


def test_publishing_and_reading_rights_and_prompts(work):
    profile = work.call("GET", "/publishing-profile")
    work.call("PATCH", "/publishing-profile", version=profile["version"], json={"deliveryFeeChf": "250.00"})
    assert work.audited("publishing_profile", "update").after is not None
    work.call("PUT", "/read-access/sales/workshop", json={"mayRead": False, "withPrices": False})
    assert work.audited("dealership", "update").after is not None


# --- the dealer's own act (criterion 20) -------------------------------------------------------------


def test_confirming_accepting_and_activating_stay_the_dealers(work):
    headers = {**work.headers, "If-Match": str(work.dealership()["version"])}
    for path in ("/number-range-confirmations", "/activation"):
        response = work.client.post(f"/v1/dealerships/{work.id}{path}", headers=headers)
        assert response.status_code == 403, (path, response.text)
        assert response.json()["error"]["details"]["reason"] == "manager_only"
    accepted = work.client.post(
        f"/v1/dealerships/{work.id}/legal-acceptances", json={"legalDocumentId": str(uuid.uuid4())}, headers=work.headers
    )
    assert accepted.status_code == 403, accepted.text
    assert work.db.get(Dealership, work.id).status is DealershipStatus.PENDING_ONBOARDING

