"""KAN-914 part 2, criterion 19 (D-A-54): «Änderungen durch Nexotec» — everything Nexotec staff entered or
changed in one Betrieb, read from the audit log by its Betriebs-Admin. The scene is a Betrieb being taken
on (`test_kan914_commissioning_writes.py`)."""

import uuid

import pytest
from pydantic.alias_generators import to_camel
from sqlalchemy import select, update

from app.core.audit_model import AuditEvent
from app.core.permissions import CAPABILITY_MATRIX
from app.platform.administration.services import staff_change_grid as grid
from app.platform.documents.schemas.document_template import DocumentTemplateUpdate
from app.platform.documents.schemas.standard_text import StandardTextUpdate
from app.platform.identity.models.user import User
from app.platform.identity.schemas.user import UserUpdate
from app.platform.organisation.models.dealership import Dealership, DealershipStatus
from app.platform.organisation.schemas.dealership import DealershipUpdate
from app.platform.organisation.schemas.dealership_settings import DealershipSettingsUpdate
from app.platform.organisation.schemas.location import ClosureUpdate, LocationUpdate
from app.platform.organisation.schemas.publishing_profile import PublishingProfileUpdate
from tests import setup_checklist_support as s
from tests.cross_context.test_kan914_commissioning_writes import FIELD_LABELS, Commissioning
from tests.dealership_support import seed_business_reference_lists
from tests.identity_support import change_email
from tests.platform.test_platform_onboarding import _request as onboarding_request

IBAN = "CH9300762011623852957"


@pytest.fixture()
def work(client, db_session) -> Commissioning:
    return Commissioning(client, db_session)


@pytest.fixture()
def boss(work, client, db_session) -> dict[str, str]:
    return s.headers_for(s.manager(client, db_session, work.id), work.id)


def _page(work, headers, **params):
    response = work.client.get(f"/v1/dealerships/{work.id}/staff-changes", headers=headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def _rows(work, headers, **params) -> list[dict]:
    return _page(work, headers, **params)["items"]


def _location_phone(work, phone: str) -> None:
    location = work.location()
    work.call("PATCH", f"/locations/{location['id']}", version=location["version"], json={"phone": phone})


def test_the_betriebs_admin_reads_who_changed_what_and_when(work, boss):
    _location_phone(work, "+41441112233")
    work.call("POST", "/planning/workplace-types", json={"name": "Hebebühne"}, ok=201)
    rows = _rows(work, boss)
    newest, before = rows[0], rows[1]
    assert (newest["area"], newest["kind"], newest["subject"]) == ("planner", "created", "Hebebühne")
    assert (before["area"], before["kind"], before["subject"]) == ("locations", "changed", work.location()["name"])
    assert before["changes"] == [{"field": "phone", "hasValues": True, "before": "+41441234567", "after": "+41441112233"}]
    assert {row["staffName"] for row in rows} == {"Petra Support"}
    assert newest["staffUserId"] == work.staff["id"] and newest["createdAt"] >= before["createdAt"]
    assert newest["reason"] is None


def test_a_stated_reason_is_shown_and_a_system_sentence_is_not(work, boss, db_session):
    db_session.get(Dealership, work.id).status = DealershipStatus.ACTIVE
    db_session.commit()
    first = {"accountHolder": "Garage AG", "bankName": "ZKB", "iban": IBAN, "reason": "Auftrag vom 3.12."}
    work.call("POST", "/bank-accounts", json=first, ok=201)
    [row] = [r for r in _rows(work, boss) if r["area"] == "bank_accounts"]
    assert (row["kind"], row["subject"], row["reason"]) == ("created", "ZKB", "Auftrag vom 3.12.")

    location = work.location()
    account = work.call("GET", "/bank-accounts")["items"][0]["id"]
    asked = {"bankAccountOverrideId": account, "reason": "Eigenes Konto der Werkstatt"}
    work.call("PATCH", f"/locations/{location['id']}", version=location["version"], json=asked)
    assert [(r["kind"], r["reason"]) for r in _rows(work, boss) if r["area"] == "locations"] == [
        ("changed", "Eigenes Konto der Werkstatt")
    ]

    body = {"title": "Eins", "body": "Text", "language": "de", "appliesTo": "offer", "slot": "footer", "isDefault": True}
    work.call("POST", "/standard-texts/document", json=body, ok=201)
    work.call("POST", "/standard-texts/document", json={**body, "title": "Zwei"}, ok=201)
    texts = [r for r in _rows(work, boss) if r["area"] == "standard_texts"]
    moved = [r for r in texts if r["kind"] == "changed"]
    assert moved and all(r["reason"] is None for r in texts)
    assert moved[0]["changes"][0]["field"] == "isDefault"


def test_a_new_sign_in_address_is_listed_without_the_addresses(work, boss, client, db_session):
    """The recovery door writes it as «from, to»: no field of the record, and nothing a list shows."""

    colleague = s.manager(client, db_session, work.id)
    moved = change_email(
        client, colleague["id"], "neu@garage.example", if_match=colleague["version"], headers=work.headers,
        reason="Neue Domain des Betriebs",
    )
    assert moved.status_code == 200, moved.text
    [row] = [r for r in _rows(work, boss) if r["area"] == "users"]
    assert row["changes"] == [{"field": "email", "hasValues": False, "before": None, "after": None}]
    assert (row["kind"], row["reason"]) == ("changed", "Neue Domain des Betriebs")


def test_only_nexotecs_writes_are_listed_and_only_this_betriebs(work, boss, client, db_session):
    work.call("POST", "/planning/workplace-types", json={"name": "Grube"}, ok=201)
    location = work.location()
    own = client.patch(
        f"/v1/dealerships/{work.id}/locations/{location['id']}", json={"phone": "+41441112244"},
        headers={**boss, "If-Match": str(location["version"])},
    )
    assert own.status_code == 200, own.text
    listed = {r["id"] for r in _rows(work, boss)}
    by_dealer = db_session.scalars(select(AuditEvent.id).where(
        AuditEvent.tenant_id == work.id, AuditEvent.actor_id != uuid.UUID(work.staff["id"])
    )).all()
    assert by_dealer and not listed & {str(i) for i in by_dealer}

    other = Commissioning(client, db_session)
    other.call("POST", "/planning/workplace-types", json={"name": "Fremd"}, ok=201)
    assert "Fremd" not in {r["subject"] for r in _rows(work, boss)}
    assert client.get(f"/v1/dealerships/{other.id}/staff-changes", headers=boss).status_code == 404


def test_a_former_employees_changes_stay_listed(work, boss, db_session):
    work.call("POST", "/planning/workplace-types", json={"name": "Grube"}, ok=201)
    db_session.execute(update(User).where(User.id == uuid.UUID(work.staff["id"])).values(access_roles=["auditor"]))
    db_session.commit()
    assert "Grube" in {r["subject"] for r in _rows(work, boss)}


def test_a_read_and_a_support_session_are_no_change(work, boss, db_session):
    before = {r["id"] for r in _rows(work, boss)}
    for entity, action in (
        ("integration_secret_ref", "secret_resolved"), ("integration_call_payload", "break_glass_read"),
        ("support_session", "start"),
        # A refused call changes nothing (KAN-489's test access, KAN-1801's demo provider on production).
        ("integration_connection", "sandbox_refused_in_production"),
        ("integration_connection", "demo_refused_in_production"),
    ):
        db_session.add(AuditEvent(
            entity_type=entity, entity_id=uuid.uuid4(), tenant_id=work.id, action=action, actor_id=uuid.UUID(work.staff["id"])
        ))
    db_session.commit()
    assert {r["id"] for r in _rows(work, boss)} == before


def test_the_betriebs_admin_and_nexotec_read_it_and_nobody_else(work, client, db_session):
    clerk = s.headers_for(s.manager(client, db_session, work.id, isDealerManager=False), work.id, manager=False)
    for path in ("staff-changes", "staff-changes/grid-schema"):
        assert client.get(f"/v1/dealerships/{work.id}/{path}", headers=clerk).status_code == 403
        assert client.get(f"/v1/dealerships/{work.id}/{path}", headers=work.headers).status_code == 200
    row = CAPABILITY_MATRIX["staff_changes"]
    assert row.manager_can_write is False and not row.write_roles and not row.read_roles


def test_the_list_pages_sorts_and_filters_on_every_column(work, boss):
    for name in ("A", "B", "C"):
        work.call("POST", "/planning/workplace-types", json={"name": name}, ok=201)
    _location_phone(work, "+41441112233")
    everything = _page(work, boss, limit=100)
    assert everything["total"] == len(everything["items"]) and everything["nextCursor"] is None
    for column in grid.STAFF_CHANGE_COLUMNS:
        for direction in ("asc", "desc"):
            seen, cursor = [], None
            while True:
                page = _page(work, boss, limit=2, sort=f"{column.api_name}:{direction}", **({"cursor": cursor} if cursor else {}))
                seen += [r["id"] for r in page["items"]]
                cursor = page["nextCursor"]
                if cursor is None:
                    break
            assert sorted(seen) == sorted(r["id"] for r in everything["items"]), (column.api_name, direction)
    assert {r["area"] for r in _rows(work, boss, filter="area:is:planner")} == {"planner"}
    assert {r["area"] for r in _rows(work, boss, filter="area:in:planner,locations")} == {"planner", "locations"}
    assert {r["kind"] for r in _rows(work, boss, filter="kind:is:changed")} == {"changed"}
    assert _rows(work, boss, filter="staffName:contains:Petra") and not _rows(work, boss, filter="staffName:contains:Xaver")
    assert len(_rows(work, boss, filter="reason:isEmpty")) == len(everything["items"])
    assert _rows(work, boss, filter="createdAt:today")
    refused = work.client.get(f"/v1/dealerships/{work.id}/staff-changes", headers=boss, params={"filter": "before:is:x"})
    assert refused.status_code == 422


def test_every_column_of_the_read_is_a_grid_column_or_excluded_with_its_reason():
    own = {spec.column.key for spec in grid.STAFF_CHANGE_COLUMNS}
    assert own | set(grid.STAFF_CHANGE_EXCLUDED_COLUMNS) == set(grid.StaffChange.__table__.c.keys())
    assert own.isdisjoint(grid.STAFF_CHANGE_EXCLUDED_COLUMNS)


def test_every_field_an_update_can_carry_has_a_word():
    """The writes of `test_kan914_commissioning_writes.py` check the fields they send; this is every other
    field of the same bodies. Not a value of the record: the confirmation and the reason of the write itself
    (a closure's reason is one, and has its word), and the order of a list."""

    not_a_value = {"confirmation", "auditNote", "sortOrder", "seedReviewed"}
    bodies = (
        DealershipUpdate, DealershipSettingsUpdate, LocationUpdate, ClosureUpdate, UserUpdate, DocumentTemplateUpdate,
        StandardTextUpdate, PublishingProfileUpdate,
    )
    fields = {to_camel(name) for body in bodies for name in body.model_fields} - not_a_value
    assert not fields - FIELD_LABELS, sorted(fields - FIELD_LABELS)


def test_the_wizard_that_takes_on_a_betrieb_is_listed_with_words_for_every_field(client, mailbox, db_session, work):
    seed_business_reference_lists(db_session)
    taken_on = client.post("/v1/platform/onboarding", json=onboarding_request(), headers=work.headers)
    assert taken_on.status_code == 201, taken_on.text
    dealership_id = taken_on.json()["dealershipId"]
    rows = client.get(f"/v1/dealerships/{dealership_id}/staff-changes?limit=100", headers=work.headers).json()["items"]
    assert {"business", "users", "modules"} <= {r["area"] for r in rows}
    assert {r["staffName"] for r in rows} == {"Petra Support"}
    assert all(r["reason"] is None for r in rows if r["area"] == "locations")  # the first location's: the system's sentence
    unnamed = {c["field"] for r in rows for c in r["changes"]} - FIELD_LABELS
    assert not unnamed, sorted(unnamed)
