"""KAN-461 PR-4b (ADR-179, FR-UI-01, ADR-060): the Users list of Dealer Administration on the
list-query layer.

Every persisted fact of a user is a column or excluded with its reason; every column sorts both
ways across pages and filters with the right rows; the status chip, the job-title parameter and
the search box are ANDed with a filter; anything outside the registry is 422; another Betrieb's
people never show (rule 7), and its schema is a 404's business, not this one's."""

import datetime as dt
import uuid

import pytest
from sqlalchemy import inspect, update

from app.core.auth import AccessRole, create_access_token
from app.core.base import utcnow
from app.core.text_collation import is_plain_text_column
from app.platform.identity.models.user import User
from app.platform.identity.schemas.user import UserAdminRead
from app.platform.identity.services.user_grid import USER_COLUMNS, USER_EXCLUDED_COLUMNS
from tests.dealership_support import valid_uid
from tests.text_sort_support import text_sort_order
from tests.token_support import dealer_group_of

SPECS = {spec.api_name: spec for spec in USER_COLUMNS}


def _token(tenant_id: uuid.UUID, *, platform_admin: bool = False) -> dict[str, str]:
    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=tenant_id, group_id=dealer_group_of(str(tenant_id)),
        roles=frozenset({AccessRole.PLATFORM_ADMIN}) if platform_admin else frozenset(),
        is_dealer_manager=not platform_admin,
    )
    return {"Authorization": f"Bearer {token}"}


def _dealership(client) -> uuid.UUID:
    response = client.post(
        "/v1/dealerships",
        json={
            "legalName": f"Garage {uuid.uuid4().hex[:6]} AG", "franchiseType": "independent", "phone": "+41441234567",
            "uid": valid_uid(),
            "address": {"street": "Bahnhofstrasse", "houseNumber": "1", "postalCode": "8001", "locality": "Zürich",
                        "canton": "ZH"},
        },
        headers=_token(uuid.uuid4(), platform_admin=True),
    )
    assert response.status_code == 201, response.text
    return uuid.UUID(response.json()["id"])


# first, last, job title, manager, department, employee no., phone, employment, commission
_PEOPLE = [
    ("Anna", "Muster", "admin", True, "Verkauf", "E-10", "+41791234567", "active", True),
    ("Bruno", "Ägerter", "sales", False, "Verkauf", "E-2", None, "on_leave", True),
    ("Chiara", "Zanetti", "technician", False, "Werkstatt", None, "+41781112233", "active", False),
    ("Dario", "muster", "parts", False, None, "E-7", None, "terminated", False),
    ("Élodie", "Berger", "service_advisor", True, "Service", "E-1", "+41760000001", "active", False),
]


@pytest.fixture
def users(client, db_session):
    """Five people of one Betrieb, with gaps in every optional column, and one of another Betrieb."""
    dealership = _dealership(client)
    admin = _token(uuid.uuid4(), platform_admin=True)
    made: list[uuid.UUID] = []
    for first, last, role, manager, department, number, phone, employment, commission in _PEOPLE:
        body = {
            "firstName": first, "lastName": last, "email": f"{first.lower()}.{uuid.uuid4().hex[:8]}@example.ch",
            "role": role, "accessRoles": ["sales"], "isDealerManager": manager,
            "authIdentityId": f"stub-sub-{uuid.uuid4()}", "department": department, "employeeNumber": number,
            "phone": phone, "commissionRelevant": commission,
        }
        response = client.post(f"/v1/dealerships/{dealership}/users", json={k: v for k, v in body.items() if v is not None},
                               headers=admin)
        assert response.status_code == 201, response.text
        made.append(uuid.UUID(response.json()["id"]))
    now = utcnow()
    facts = [
        {"status": "active", "last_login_at": now - dt.timedelta(hours=2), "valid_from": dt.date(2020, 1, 1),
         "correspondence_language": "de", "signature_image_ref": "sig/anna", "signature_block": "Geschäftsführerin"},
        {"status": "suspended", "last_login_at": now - dt.timedelta(days=40), "valid_to": dt.date(2027, 6, 30),
         "correspondence_language": "fr"},
        {"status": "active", "last_login_at": now - dt.timedelta(days=3), "direct_dial": "+41445550001"},
        {"status": "deactivated", "deactivated_at": now - dt.timedelta(days=1), "deactivation_reason": "Austritt",
         "valid_to": dt.date(2026, 1, 31), "employment_status": "terminated"},
        {"status": "invited", "sales_advisor_code": "VB-7", "correspondence_language": "it",
         "signature_image_ref": "sig/elodie"},
    ]
    for user_id, values, person in zip(made, facts, _PEOPLE, strict=True):
        db_session.execute(update(User).where(User.id == user_id).values(**{"employment_status": person[7], **values}))
    db_session.commit()
    other = _dealership(client)
    response = client.post(f"/v1/dealerships/{other}/users", headers=admin, json={
        "firstName": "Anna", "lastName": "Muster", "email": f"anna.{uuid.uuid4().hex[:8]}@example.ch", "role": "admin",
        "accessRoles": ["sales"], "isDealerManager": True, "authIdentityId": f"stub-sub-{uuid.uuid4()}"})
    assert response.status_code == 201, response.text
    rows = {row.id: row for row in db_session.query(User).filter(User.id.in_(made))}
    for row in rows.values():
        db_session.refresh(row)
    return dealership, _token(dealership), rows


def _value(spec, row: User):
    if spec.api_name == "hasSignatureImage":
        return row.signature_image_ref is not None
    value = getattr(row, spec.column.key)
    return value.value if hasattr(value, "value") and not isinstance(value, bool) else value


def _pages(client, dealership, headers, **params) -> list[uuid.UUID]:
    ids: list[uuid.UUID] = []
    cursor = None
    for _ in range(20):
        query = {**params, "limit": 2, **({"cursor": cursor} if cursor else {})}
        response = client.get(f"/v1/dealerships/{dealership}/users", params=query, headers=headers)
        assert response.status_code == 200, (params, response.text)
        body = response.json()
        ids.extend(uuid.UUID(item["id"]) for item in body["items"])
        cursor = body["nextCursor"]
        if cursor is None:
            return ids
    raise AssertionError("paging never ended")


def _filtered(client, dealership, headers, *predicates: str, **params) -> set[uuid.UUID]:
    response = client.get(f"/v1/dealerships/{dealership}/users", params={"filter": list(predicates), "limit": 50, **params},
                          headers=headers)
    assert response.status_code == 200, response.text
    return {uuid.UUID(item["id"]) for item in response.json()["items"]}


# --- The registry is held to the model and the row -----------------------------------------------


def test_every_persisted_column_is_a_grid_column_or_excluded_with_a_reason():
    persisted = {c.key for c in inspect(User).columns if getattr(c, "table", None) is not None and c.table.name == "user"}
    registered = {getattr(spec.column, "key", None) for spec in USER_COLUMNS} & persisted
    excluded = set(USER_EXCLUDED_COLUMNS)

    assert registered & excluded == set()
    assert persisted - registered - excluded == set(), "decide: a grid column, or excluded with its reason"
    assert excluded - persisted == set(), "an exclusion names no column of the user"
    assert all(reason.strip() for reason in USER_EXCLUDED_COLUMNS.values())


def test_every_grid_column_is_on_the_list_row():
    camel = {"".join(w.capitalize() if i else w for i, w in enumerate(n.split("_"))) for n in UserAdminRead.model_fields}
    for spec in USER_COLUMNS:
        assert spec.api_name in camel, spec.api_name


def test_the_served_schema_lists_every_column_and_the_default_set(client, users):
    dealership, headers, _rows = users
    response = client.get(f"/v1/dealerships/{dealership}/users/grid-schema", headers=headers)
    assert response.status_code == 200, response.text
    fields = {f["field"]: f for f in response.json()["fields"]}
    assert list(fields) == [spec.api_name for spec in USER_COLUMNS]
    assert all(f["sortable"] for f in fields.values()), "FR-UI-01: every column sorts"
    # The screen's documented columns, as before (KAN-200): the rest one click away (ADR-060).
    assert [name for name, f in fields.items() if f["defaultVisible"]] == [
        "lastName", "status", "role", "isDealerManager", "lastLoginAt",
    ]
    assert [o["value"] for o in fields["status"]["options"]] == ["invited", "active", "suspended", "deactivated"]
    assert fields["role"]["options"][0]["labelKey"] == "userRole.sales"
    assert fields["correspondenceLanguage"]["options"][0]["labelKey"] == "account.languages.de"


def test_another_betriebs_schema_is_404(client, users):
    _dealership_id, headers, _rows = users
    response = client.get(f"/v1/dealerships/{uuid.uuid4()}/users/grid-schema", headers=headers)
    assert response.status_code == 404, response.text


# --- Every field sorts, both ways, across pages --------------------------------------------------


@pytest.mark.parametrize("field", list(SPECS))
@pytest.mark.parametrize("direction", ["asc", "desc"])
def test_every_field_sorts_both_ways_across_pages(client, engine, users, field, direction):
    dealership, headers, rows = users
    spec = SPECS[field]
    ids = _pages(client, dealership, headers, sort=f"{field}:{direction}")

    assert sorted(ids) == sorted(rows), "every person of the Betrieb once, none of another"
    keys = [_value(spec, rows[i]) for i in ids]
    present = [k for k in keys if k is not None]
    assert keys[: len(present)] == present, "the people without a value come last"
    descending = direction == "desc"
    if field != "hasSignatureImage" and is_plain_text_column(spec.column):
        assert present == text_sort_order(engine, present, descending=descending)
    elif spec.value_type == "enum":
        # A stored code sorts as stored (the screen's order, KAN-200).
        assert present == sorted(present, reverse=descending)
    else:
        assert present == sorted(present, reverse=descending)


def test_the_default_order_is_last_then_first_name(client, engine, users):
    dealership, headers, rows = users
    ids = _pages(client, dealership, headers)
    names = [rows[i].last_name for i in ids]
    assert names == text_sort_order(engine, names, descending=False)
    # «Muster» and «muster» tie under the word collation: the first name settles it.
    tied = [rows[i].first_name for i in ids if rows[i].last_name.lower() == "muster"]
    assert tied == ["Anna", "Dario"]


# --- Filters ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("predicate", "pick"),
    [
        ("lastName:equals:MUSTER", lambda r: r.last_name.lower() == "muster"),
        ("firstName:contains:lod", lambda r: r.first_name == "Élodie"),
        ("status:is:active", lambda r: r.status.value == "active"),
        ("status:isNot:invited", lambda r: r.status.value != "invited"),
        ("role:is:technician", lambda r: r.role.value == "technician"),
        ("isDealerManager:is:true", lambda r: r.is_dealer_manager),
        ("commissionRelevant:is:false", lambda r: not r.commission_relevant),
        ("hasSignatureImage:is:true", lambda r: r.signature_image_ref is not None),
        ("hasSignatureImage:is:false", lambda r: r.signature_image_ref is None),
        ("department:equals:Verkauf", lambda r: r.department == "Verkauf"),
        ("employeeNumber:contains:E-1", lambda r: r.employee_number in ("E-10", "E-1")),
        ("phone:contains:+4179", lambda r: (r.phone or "").startswith("+4179")),
        ("employmentStatus:is:on_leave", lambda r: r.employment_status.value == "on_leave"),
        ("correspondenceLanguage:is:fr", lambda r: r.correspondence_language is not None
         and r.correspondence_language.value == "fr"),
        ("lastLoginAt:inTheLastDays:7", lambda r: r.last_login_at is not None
         and r.last_login_at > utcnow() - dt.timedelta(days=7)),
        ("validTo:before:2027-01-01", lambda r: r.valid_to is not None and r.valid_to < dt.date(2027, 1, 1)),
        ("deactivationReason:contains:austritt", lambda r: r.deactivation_reason == "Austritt"),
        ("salesAdvisorCode:equals:VB-7", lambda r: r.sales_advisor_code == "VB-7"),
        ("createdAt:today", lambda r: True),
    ],
)
def test_a_filter_returns_exactly_the_matching_people(client, users, predicate, pick):
    dealership, headers, rows = users
    assert _filtered(client, dealership, headers, predicate) == {i for i, r in rows.items() if pick(r)}, predicate


def test_every_field_takes_every_condition_its_type_allows(client, users):
    dealership, headers, _rows = users
    samples = {"text": "a", "number": "1", "money": "1.00", "date": "2026-01-01", "boolean": "true"}
    for spec in USER_COLUMNS:
        for op in spec.allowed_operators:
            if op in ("today", "thisWeek", "thisMonth", "thisYear"):
                predicate = f"{spec.api_name}:{op}"
            elif op in ("inTheLastDays", "moreThanDaysAgo"):
                predicate = f"{spec.api_name}:{op}:7"
            elif op == "between":
                predicate = f"{spec.api_name}:{op}:1,2"
            elif spec.value_type == "enum":
                predicate = f"{spec.api_name}:{op}:{spec.enum_codes[0]}"
            else:
                predicate = f"{spec.api_name}:{op}:{samples.get(spec.value_type, '2026-01-01')}"
            response = client.get(f"/v1/dealerships/{dealership}/users", params={"filter": predicate}, headers=headers)
            assert response.status_code == 200, (predicate, response.text)


def test_a_filter_is_anded_with_the_chip_the_job_title_and_the_search(client, users):
    dealership, headers, rows = users
    got = _filtered(client, dealership, headers, "isDealerManager:is:true", status="active", q="must")
    assert got == {i for i, r in rows.items() if r.first_name == "Anna"}
    got = _filtered(client, dealership, headers, "department:equals:Verkauf", role="sales")
    assert got == {i for i, r in rows.items() if r.first_name == "Bruno"}


def test_another_betriebs_people_never_show(client, users):
    dealership, headers, rows = users
    assert _filtered(client, dealership, headers, "lastName:equals:Muster") == {
        i for i, r in rows.items() if r.last_name.lower() == "muster"}
    response = client.get(f"/v1/dealerships/{uuid.uuid4()}/users", params={"filter": "lastName:equals:Muster"},
                          headers=headers)
    assert response.status_code == 404, response.text


@pytest.mark.parametrize(
    ("params", "reason"),
    [
        ({"filter": "accessRoles:contains:sales"}, "unknown_field"),
        ({"filter": "lastName:is:Muster"}, "operator_not_allowed"),
        ({"filter": "status:contains:act"}, "operator_not_allowed"),
        ({"filter": "status:is:invitation_expired"}, "invalid_filter_value"),
        ({"filter": "isDealerManager:is:ja"}, "invalid_filter_value"),
        ({"filter": "lastName"}, "filter_malformed"),
        ({"sort": "lineManager:asc"}, "unknown_field"),
    ],
)
def test_anything_outside_the_registry_is_422(client, users, params, reason):
    dealership, headers, _rows = users
    response = client.get(f"/v1/dealerships/{dealership}/users", params=params, headers=headers)
    assert response.status_code == 422, response.text
    assert response.json()["error"]["details"]["reason"] == reason


def test_a_cursor_from_another_sort_is_refused_not_a_500(client, users):
    dealership, headers, _rows = users
    first = client.get(f"/v1/dealerships/{dealership}/users", params={"sort": "status:asc", "limit": 2}, headers=headers)
    cursor = first.json()["nextCursor"]
    assert cursor
    replay = client.get(f"/v1/dealerships/{dealership}/users",
                        params={"sort": "lastLoginAt:desc", "limit": 2, "cursor": cursor}, headers=headers)
    assert replay.status_code == 400, replay.text
