"""KAN-914 part 2, criterion 18 (D-A-53): until a Betrieb is activated Nexotec staff enter its
legal identity, VAT, fiscal defaults and bank accounts freely; once it is no longer
`pending_onboarding` each of those writes needs a stated reason, which the audit row keeps. Every
other staff write, and every write of the dealer's own people, needs none."""

import uuid

import pytest
from sqlalchemy import select, update

from app.core.audit_model import AuditEvent
from app.platform.organisation.models.dealership import Dealership, DealershipStatus
from tests import setup_checklist_support as s
from tests.dealership_support import valid_uid
from tests.identity_support import create_dealership
from tests.platform_tenant_support import create_staff, staff_session_headers

ACCOUNT = {"accountHolder": "Garage Musterbetrieb AG", "bankName": "ZKB", "iban": "CH9300762011623852957"}
WHY = "Tippfehler des Händlers, Telefon vom 12.12."


@pytest.fixture()
def staff(client) -> dict:
    return create_staff(client, firstName="Petra", lastName="Support")


@pytest.fixture()
def headers(staff) -> dict[str, str]:
    return staff_session_headers(staff)


def _set_status(db, dealership_id, status: DealershipStatus) -> None:
    db.execute(update(Dealership).where(Dealership.id == uuid.UUID(str(dealership_id))).values(status=status))
    db.commit()


@pytest.fixture()
def active(client) -> str:
    """A trading Betrieb whose `activated_at` is null, as KAN-214's migration left every Betrieb that
    traded already: «after activation» is the status, never the timestamp."""

    return create_dealership(client)


@pytest.fixture()
def pending(client, db_session) -> str:
    dealership_id = create_dealership(client)
    _set_status(db_session, dealership_id, DealershipStatus.PENDING_ONBOARDING)
    return dealership_id


def _dealership(client, dealership_id, headers) -> dict:
    return client.get(f"/v1/dealerships/{dealership_id}", headers=headers).json()


def _patch_dealership(client, dealership_id, headers, body):
    version = _dealership(client, dealership_id, headers)["version"]
    return client.patch(f"/v1/dealerships/{dealership_id}", json=body, headers={**headers, "If-Match": str(version)})


def _patch_settings(client, dealership_id, headers, body):
    version = client.get(f"/v1/dealerships/{dealership_id}/settings", headers=headers).json()["version"]
    return client.patch(
        f"/v1/dealerships/{dealership_id}/settings", json=body, headers={**headers, "If-Match": str(version)}
    )


def _create_account(client, dealership_id, headers, **body):
    return client.post(f"/v1/dealerships/{dealership_id}/bank-accounts", json={**ACCOUNT, **body}, headers=headers)


def _refused(response) -> None:
    assert response.status_code == 422, response.text
    assert response.json()["error"]["details"]["reason"] == "staff_reason_required"


def _last_audit(db, dealership_id, entity_type) -> AuditEvent:
    db.expire_all()
    return db.scalars(
        select(AuditEvent)
        .where(AuditEvent.tenant_id == uuid.UUID(str(dealership_id)), AuditEvent.entity_type == entity_type)
        .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
    ).first()


IDENTITY_CHANGES = [
    {"legalName": "Garage Neu AG", "confirmation": True},
    {"vatLiable": True, "confirmation": True},
    {"uid": valid_uid(914), "confirmation": True},
    {"vatRate": "8.10"},
]


@pytest.mark.parametrize("body", IDENTITY_CHANGES, ids=lambda b: next(iter(b)))
def test_after_activation_staff_state_why_they_change_identity_or_vat(
    client, db_session, active, staff, headers, body
):
    _refused(_patch_dealership(client, active, headers, body))
    _refused(_patch_dealership(client, active, headers, {**body, "auditNote": "   "}))
    unchanged = _dealership(client, active, headers)
    saved = _patch_dealership(client, active, headers, {**body, "auditNote": f" {WHY} "})
    assert saved.status_code == 200, saved.text
    assert saved.json()["version"] == unchanged["version"] + 1  # neither refusal wrote anything
    row = _last_audit(db_session, active, "dealership")
    assert (row.reason, str(row.actor_id), row.action) == (WHY, staff["id"], "update")
    assert row.before is not None and row.after is not None


@pytest.mark.parametrize("body", IDENTITY_CHANGES, ids=lambda b: next(iter(b)))
def test_until_activation_staff_enter_identity_and_vat_freely(client, pending, headers, body):
    response = _patch_dealership(client, pending, headers, body)
    assert response.status_code == 200, response.text


@pytest.mark.parametrize("status", [DealershipStatus.SUSPENDED, DealershipStatus.OFFBOARDED])
def test_a_betrieb_that_stopped_trading_is_past_its_activation(client, db_session, active, headers, status):
    _set_status(db_session, active, status)
    _refused(_patch_dealership(client, active, headers, {"vatRate": "8.10"}))


def test_a_field_sent_with_its_own_value_is_no_change(client, active, headers):
    now = _dealership(client, active, headers)
    response = _patch_dealership(
        client, active, headers, {"legalName": now["legalName"], "vatLiable": now["vatLiable"], "vatRate": now["vatRate"]}
    )
    assert response.status_code == 200, response.text


def test_every_other_staff_write_to_the_betrieb_needs_no_reason(client, active, headers):
    for body in ({"phone": "+41443334455"}, {"tradeName": "Garage Blau"}, {"website": "www.garage-blau.ch"}):
        response = _patch_dealership(client, active, headers, body)
        assert response.status_code == 200, (body, response.text)


FISCAL_CHANGES = [
    {"currency": "EUR"},
    {"cashRounding": "0.10"},
    {"defaultPaymentTermsDays": 10},
    {"fiscalYearStart": "07-01"},
    {"accountingSystem": "Abacus"},
    {"mandant": "12"},
    {"chartOfAccountsVariant": "kaefer"},
    {"periodLockPolicy": "year_end_close"},
]


@pytest.mark.parametrize("body", FISCAL_CHANGES, ids=lambda b: next(iter(b)))
def test_after_activation_staff_state_why_they_change_a_fiscal_default(
    client, db_session, active, staff, headers, body
):
    _refused(_patch_settings(client, active, headers, body))
    saved = _patch_settings(client, active, headers, {**body, "reason": WHY})
    assert saved.status_code == 200, saved.text
    row = _last_audit(db_session, active, "dealership_settings")
    assert (row.reason, str(row.actor_id)) == (WHY, staff["id"])
    assert set(row.after) == set(row.before) and len(row.after) == 1


def test_the_fiscal_defaults_are_free_until_activation(client, pending, headers):
    for body in FISCAL_CHANGES:
        response = _patch_settings(client, pending, headers, body)
        assert response.status_code == 200, (body, response.text)


def test_the_address_suggestions_are_no_fiscal_default(client, active, headers):
    response = _patch_settings(client, active, headers, {"addressAutocompleteEnabled": False})
    assert response.status_code == 200, response.text


def test_every_settings_field_is_a_fiscal_default_or_named_as_none():
    """A new column of the settings row has to be decided: does staff state a reason for it?"""

    from app.platform.organisation.schemas.dealership_settings import DealershipSettingsUpdate
    from app.platform.organisation.services.dealership_settings import FISCAL_FIELDS

    assert set(DealershipSettingsUpdate.model_fields) - {"reason"} - FISCAL_FIELDS == {"address_autocomplete_enabled"}


def test_after_activation_staff_state_why_they_write_a_bank_account(client, db_session, active, staff, headers):
    _refused(_create_account(client, active, headers))
    created = _create_account(client, active, headers, reason=WHY)
    assert created.status_code == 201, created.text
    account = created.json()
    path = f"/v1/dealerships/{active}/bank-accounts/{account['id']}"
    match = {**headers, "If-Match": str(account["version"])}
    row = _last_audit(db_session, active, "dealership_bank_account")
    assert (row.action, row.reason, str(row.actor_id)) == ("create", WHY, staff["id"])
    assert row.after["iban"] == ACCOUNT["iban"]

    _refused(client.patch(path, json={"label": "Hauptkonto"}, headers=match))
    changed = client.patch(path, json={"label": "Hauptkonto", "reason": WHY}, headers=match)
    assert changed.status_code == 200, changed.text
    row = _last_audit(db_session, active, "dealership_bank_account")
    assert (row.action, row.reason, row.before, row.after) == (
        "update", WHY, {"label": None}, {"label": "Hauptkonto"},
    )

    match = {**headers, "If-Match": str(changed.json()["version"])}
    _refused(client.delete(path, headers=match))
    _refused(client.delete(path, params={"reason": "  "}, headers=match))
    assert client.delete(path, params={"reason": WHY}, headers=match).status_code == 204
    row = _last_audit(db_session, active, "dealership_bank_account")
    assert (row.action, row.reason, str(row.actor_id)) == ("delete", WHY, staff["id"])
    assert row.before["iban"] == ACCOUNT["iban"]


def test_the_account_that_loses_the_default_carries_the_same_reason(client, db_session, active, headers):
    first = _create_account(client, active, headers, isDefault=True, reason="Erstes Konto").json()
    assert _create_account(client, active, headers, label="Zweites", isDefault=True, reason=WHY).status_code == 201
    row = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_id == uuid.UUID(first["id"]), AuditEvent.action == "update")
    ).one()
    assert (row.reason, row.after) == (WHY, {"is_default": False})


def test_bank_accounts_are_free_until_activation(client, pending, headers):
    created = _create_account(client, pending, headers)
    assert created.status_code == 201, created.text
    path = f"/v1/dealerships/{pending}/bank-accounts/{created.json()['id']}"
    changed = client.patch(path, json={"label": "Hauptkonto"}, headers={**headers, "If-Match": "1"})
    assert changed.status_code == 200, changed.text
    assert client.delete(path, headers={**headers, "If-Match": "2"}).status_code == 204


def _location(client, dealership_id, headers) -> dict:
    return client.get(f"/v1/dealerships/{dealership_id}/locations", headers=headers).json()["items"][0]


def _patch_location(client, dealership_id, headers, body):
    location = _location(client, dealership_id, headers)
    return client.patch(
        f"/v1/dealerships/{dealership_id}/locations/{location['id']}", json=body,
        headers={**headers, "If-Match": str(location["version"])},
    )


def test_after_activation_staff_state_why_a_locations_invoices_name_another_account(
    client, db_session, active, staff, headers
):
    """The account a site's documents print is the Betrieb's bank account by another door."""

    account = _create_account(client, active, headers, reason=WHY).json()["id"]
    before = _location(client, active, headers)
    _refused(_patch_location(client, active, headers, {"bankAccountOverrideId": account}))
    _refused(_patch_location(client, active, headers, {"bankAccountOverrideId": account, "reason": "  "}))
    assert _location(client, active, headers) == before

    set_ = _patch_location(client, active, headers, {"bankAccountOverrideId": account, "reason": WHY})
    assert (set_.status_code, set_.json()["bankAccountOverrideId"]) == (200, account), set_.text
    row = _last_audit(db_session, active, "location")
    assert (row.reason, str(row.actor_id), row.after) == (WHY, staff["id"], {"bank_account_override_id": account})

    # The same account again, and any other field, is no change of account.
    assert _patch_location(client, active, headers, {"bankAccountOverrideId": account}).status_code == 200
    assert _patch_location(client, active, headers, {"contactPerson": "Petra Muster"}).status_code == 200
    _refused(_patch_location(client, active, headers, {"bankAccountOverrideId": None}))


def test_after_activation_staff_state_why_a_new_location_has_its_own_account(client, db_session, active, headers):
    account = _create_account(client, active, headers, reason=WHY).json()["id"]
    site = {
        "code": "ZH-NORD", "name": "Zürich Nord", "addressStreet": "Thurgauerstrasse", "addressHouseNumber": "5",
        "addressPostalCode": "8050", "addressLocality": "Zürich", "addressCanton": "ZH", "addressCountry": "CH",
    }
    path = f"/v1/dealerships/{active}/locations"
    _refused(client.post(path, json={**site, "bankAccountOverrideId": account}, headers=headers))
    assert client.post(path, json=site, headers=headers).status_code == 201
    body = {**site, "code": "ZH-SUED", "bankAccountOverrideId": account, "reason": WHY}
    created = client.post(path, json=body, headers=headers)
    assert created.status_code == 201, created.text
    assert _last_audit(db_session, active, "location").reason == WHY


def test_a_locations_account_is_free_until_activation_and_for_the_dealers_own(client, db_session, active, pending, headers):
    account = _create_account(client, pending, headers).json()["id"]
    assert _patch_location(client, pending, headers, {"bankAccountOverrideId": account}).status_code == 200

    boss = s.headers_for(s.manager(client, db_session, uuid.UUID(active)), uuid.UUID(active))
    account = _create_account(client, active, boss).json()["id"]
    assert _patch_location(client, active, boss, {"bankAccountOverrideId": account}).status_code == 200
    assert _last_audit(db_session, active, "location").reason is None


def test_the_dealers_own_admin_is_never_asked(client, db_session, active):
    boss = s.headers_for(s.manager(client, db_session, uuid.UUID(active)), uuid.UUID(active))
    assert _patch_dealership(client, active, boss, {"legalName": "Garage Neu AG", "confirmation": True}).status_code == 200
    assert _patch_dealership(client, active, boss, {"vatRate": "8.10"}).status_code == 200
    assert _patch_settings(client, active, boss, {"defaultPaymentTermsDays": 10}).status_code == 200
    created = _create_account(client, active, boss)
    assert created.status_code == 201, created.text
    path = f"/v1/dealerships/{active}/bank-accounts/{created.json()['id']}"
    assert client.patch(path, json={"label": "Hauptkonto"}, headers={**boss, "If-Match": "1"}).status_code == 200
    assert client.delete(path, headers={**boss, "If-Match": "2"}).status_code == 204
    row = _last_audit(db_session, active, "dealership_bank_account")
    assert row.reason is None
