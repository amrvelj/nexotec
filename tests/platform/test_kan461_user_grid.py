"""KAN-461 PR-4b (ADR-179, FR-UI-01, ADR-060; Anto's U-10): the Users list of Dealer
Administration on the list-query layer.

Every persisted fact of a user is a column or excluded with its reason; every column the screen
shows sorts both ways across pages and filters with the right rows - the worked-out ones too
(access, the sites, the colleagues' names, the other Betriebe); the status chip, the job-title
parameter and the search box are ANDed with a filter, each of them narrowing; anything outside
the registry is 422; «Weitere Betriebe» sorts and filters over what the reader may see
(KAN-199); another Betrieb's people never show (rule 7), and its schema is a 404's business."""

import datetime as dt
import uuid
from typing import NamedTuple

import pytest
from sqlalchemy import inspect, update

from app.core.auth import AccessRole, create_access_token
from app.core.base import utcnow
from app.core.text_collation import is_plain_text_column
from app.platform.identity.models.dealership_membership import DealershipMembership
from app.platform.identity.models.user import User
from app.platform.identity.models.user_location import UserLocation
from app.platform.identity.schemas.user import UserAdminRead
from app.platform.identity.services.user_grid import USER_COLUMNS, USER_EXCLUDED_COLUMNS
from app.platform.organisation.models.dealership import Location
from tests.dealership_support import valid_uid
from tests.text_sort_support import text_sort_order
from tests.token_support import dealer_group_of

SPECS = {spec.api_name: spec for spec in USER_COLUMNS}
# The columns worked out from platform's other rows, as the cell shows them; the rest are the row's.
WORKED_OUT = (
    "accessRoles", "otherDealerships", "primaryLocation", "lineManager", "additionalLocations", "createdBy", "updatedBy",
)
# A worked-out column names its value on the list row differently.
ROW_FIELD = {
    "otherDealerships": "otherDealershipNames", "primaryLocation": "primaryLocationId",
    "lineManager": "lineManagerUserId", "additionalLocations": "additionalLocationIds",
}


def _token(tenant_id: uuid.UUID, *, platform_admin: bool = False, user_id: uuid.UUID | None = None) -> dict[str, str]:
    token = create_access_token(
        user_id=user_id or uuid.uuid4(), tenant_id=tenant_id, group_id=dealer_group_of(str(tenant_id)),
        roles=frozenset({AccessRole.PLATFORM_ADMIN}) if platform_admin else frozenset(),
        is_dealer_manager=not platform_admin,
    )
    return {"Authorization": f"Bearer {token}"}


def _dealership(client, legal_name: str | None = None) -> uuid.UUID:
    response = client.post(
        "/v1/dealerships",
        json={
            "legalName": legal_name or f"Garage {uuid.uuid4().hex[:6]} AG", "franchiseType": "independent",
            "phone": "+41441234567", "uid": valid_uid(),
            "address": {"street": "Bahnhofstrasse", "houseNumber": "1", "postalCode": "8001", "locality": "Zürich",
                        "canton": "ZH"},
        },
        headers=_token(uuid.uuid4(), platform_admin=True),
    )
    assert response.status_code == 201, response.text
    return uuid.UUID(response.json()["id"])


# first, last, job title, manager, department, employee no., phone, employment, commission.
# The names are chosen so the word order (ADR-190) and byte order differ: «chiara» lower case,
# «Ägerter», «Élodie».
_PEOPLE = [
    ("Anna", "Muster", "admin", True, "Verkauf", "E-10", "+41791234567", "active", True),
    ("Bruno", "Ägerter", "sales", False, "Verkauf", "E-2", None, "on_leave", True),
    ("chiara", "Zanetti", "technician", False, "Werkstatt", None, "+41781112233", "active", False),
    ("Dario", "muster", "sales", False, None, "E-7", None, "terminated", False),
    ("Élodie", "Berger", "service_advisor", True, "Service", "E-1", "+41760000001", "active", False),
]
A, B, C, D, E = range(5)
# The access roles as stored: `platform_admin` is never shown, so Dario's order is his finance.
_ROLES = [["sales", "finance"], ["parts", "finance"], ["technician", "inventory"], ["platform_admin", "finance"], []]
# The sites, in an order that differs from byte order: Aarau, bern, Ölten, Zürich Nord.
_SITES = ["Zürich Nord", "bern", "Aarau", "Ölten"]
_PRIMARY = {A: "Zürich Nord", B: "bern", D: "Aarau"}
_ADDITIONAL = {A: ["bern", "Aarau"], B: ["Ölten"], C: ["Zürich Nord"]}
# The sister Betriebe: Élodie manages S1 and S2 (and the home), so she sees those; S3 only staff.
_SISTERS = ["Émile Auto AG", "zentrum Garage AG", "Zeta Motors AG"]
S1, S2, S3 = range(3)
# person -> (sister, manager there, ended)
_MEMBERSHIPS = {
    A: [(S2, False, False), (S3, False, False)],
    B: [(S1, False, False)],
    C: [(S3, False, False)],
    D: [(S3, False, True)],
    E: [(S1, True, False), (S2, True, False)],
}
_OTHER = "other"  # the other Betrieb's Anna: never named on this screen
_LINE_MANAGER = {B: D, C: E, D: _OTHER, E: C}
_CREATED_BY = {A: E, B: D, C: _OTHER, E: C}
_UPDATED_BY = {A: C, C: D, D: B, E: "nobody"}


class Grid(NamedTuple):
    dealership: uuid.UUID
    headers: dict[str, str]  # Élodie: the home's manager, and S1's and S2's
    rows: dict[uuid.UUID, User]
    shown: dict[str, dict[uuid.UUID, object]]  # each worked-out column's sort value, as Élodie reads it
    staff_headers: dict[str, str]
    staff_other_dealerships: dict[uuid.UUID, str | None]
    site_names: dict[uuid.UUID, str]  # each site's name by its id, as the screen resolves the cells


@pytest.fixture
def users(client, db_session, engine) -> Grid:
    """Five people of one Betrieb, with gaps in every optional column, sites, sister memberships
    and colleagues, and one person of another Betrieb."""
    dealership = _dealership(client)
    admin = _token(uuid.uuid4(), platform_admin=True)
    made: list[uuid.UUID] = []
    for n, (first, last, role, manager, department, number, phone, employment, commission) in enumerate(_PEOPLE):
        body = {
            # No «a» in the address but the name's: the search box below finds Anna, chiara and Dario.
            "firstName": first, "lastName": last, "email": f"{first.lower()}{n}@ex.ch",
            "role": role, "accessRoles": ["sales"], "isDealerManager": manager,
            "authIdentityId": f"stub-sub-{uuid.uuid4()}", "department": department, "employeeNumber": number,
            "phone": phone, "commissionRelevant": commission,
        }
        response = client.post(f"/v1/dealerships/{dealership}/users", json={k: v for k, v in body.items() if v is not None},
                               headers=admin)
        assert response.status_code == 201, response.text
        made.append(uuid.UUID(response.json()["id"]))
    other = _dealership(client)
    response = client.post(f"/v1/dealerships/{other}/users", headers=admin, json={
        "firstName": "Anna", "lastName": "Muster", "email": "anna9@ex.ch", "role": "admin",
        "accessRoles": ["sales"], "isDealerManager": True, "authIdentityId": f"stub-sub-{uuid.uuid4()}"})
    assert response.status_code == 201, response.text
    ids: dict[object, uuid.UUID] = {**dict(enumerate(made)), _OTHER: uuid.UUID(response.json()["id"]), "nobody": uuid.uuid4()}

    now = utcnow()
    facts = [
        {"status": "active", "last_login_at": now - dt.timedelta(hours=2), "valid_from": dt.date(2020, 1, 1),
         "correspondence_language": "de", "signature_image_ref": "sig/anna", "signature_block": "Geschäftsführerin"},
        {"status": "active", "last_login_at": now - dt.timedelta(days=40), "valid_to": dt.date(2027, 6, 30),
         "correspondence_language": "fr"},
        {"status": "active", "last_login_at": now - dt.timedelta(days=3), "direct_dial": "+41445550001"},
        {"status": "deactivated", "deactivated_at": now - dt.timedelta(days=1), "deactivation_reason": "Austritt",
         "valid_to": dt.date(2026, 1, 31)},
        {"status": "invited", "sales_advisor_code": "VB-7", "correspondence_language": "it",
         "signature_image_ref": "sig/elodie"},
    ]
    for n, values in enumerate(facts):
        db_session.execute(update(User).where(User.id == made[n]).values(
            employment_status=_PEOPLE[n][7], access_roles=_ROLES[n],
            line_manager_user_id=ids.get(_LINE_MANAGER.get(n)), created_by=ids.get(_CREATED_BY.get(n)),
            updated_by=ids.get(_UPDATED_BY.get(n)), **values,
        ))
    sites = {name: Location(tenant_id=dealership, name=name) for name in _SITES}
    db_session.add_all(sites.values())
    db_session.flush()
    for n, name in _PRIMARY.items():
        db_session.add(UserLocation(user_id=made[n], location_id=sites[name].id, is_primary=True))
    for n, names in _ADDITIONAL.items():
        db_session.add_all(UserLocation(user_id=made[n], location_id=sites[name].id, is_primary=False) for name in names)
    db_session.commit()
    sisters = [_dealership(client, name) for name in _SISTERS]
    for n, held in _MEMBERSHIPS.items():
        db_session.add_all(
            DealershipMembership(user_id=made[n], dealership_id=sisters[s], is_dealer_manager=manager,
                                 valid_to=now - dt.timedelta(days=1) if ended else None)
            for s, manager, ended in held
        )
    db_session.commit()

    rows = {row.id: row for row in db_session.query(User).filter(User.id.in_(made))}
    for row in rows.values():
        db_session.refresh(row)

    def first_in_word_order(names: list[str]) -> str | None:
        return text_sort_order(engine, names, descending=False)[0] if names else None

    def colleague(person: object) -> str | None:
        return f"{_PEOPLE[person][0]} {_PEOPLE[person][1]}" if isinstance(person, int) else None

    def sisters_seen(n: int, visible: set[int] | None) -> list[str]:
        return [_SISTERS[s] for s, _m, ended in _MEMBERSHIPS.get(n, []) if not ended and (visible is None or s in visible)]

    def roles_key(n: int) -> str | None:
        shown = [r for r in _ROLES[n] if r != "platform_admin"]
        return "[" + ",".join(f'"{r}"' for r in shown) + "]" if shown else None

    shown: dict[str, dict[uuid.UUID, object]] = {
        "accessRoles": {made[n]: roles_key(n) for n in range(5)},
        "otherDealerships": {made[n]: first_in_word_order(sisters_seen(n, {S1, S2})) for n in range(5)},
        "primaryLocation": {made[n]: _PRIMARY.get(n) for n in range(5)},
        "lineManager": {made[n]: colleague(_LINE_MANAGER.get(n)) for n in range(5)},
        "additionalLocations": {made[n]: first_in_word_order(_ADDITIONAL.get(n, [])) for n in range(5)},
        "createdBy": {made[n]: colleague(_CREATED_BY.get(n)) for n in range(5)},
        "updatedBy": {made[n]: colleague(_UPDATED_BY.get(n)) for n in range(5)},
    }
    staff = {made[n]: first_in_word_order(sisters_seen(n, None)) for n in range(5)}
    return Grid(dealership, _token(dealership, user_id=made[E]), rows, shown,
                _token(dealership, platform_admin=True), staff, {site.id: name for name, site in sites.items()})


def _person(rows: dict[uuid.UUID, User], first_name: str) -> uuid.UUID:
    return next(i for i, r in rows.items() if r.first_name == first_name)


def _value(grid: Grid, spec, row: User):
    if spec.api_name in grid.shown:
        return grid.shown[spec.api_name][row.id]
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
        # The grid's count: every person of the Betrieb, exact at this size.
        assert (body["total"], body["totalIsEstimate"]) == (5, False), body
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
        assert ROW_FIELD.get(spec.api_name, spec.api_name) in camel, spec.api_name


def test_the_served_schema_lists_every_column_and_the_default_set(client, users):
    response = client.get(f"/v1/dealerships/{users.dealership}/users/grid-schema", headers=users.headers)
    assert response.status_code == 200, response.text
    fields = {f["field"]: f for f in response.json()["fields"]}
    assert list(fields) == [spec.api_name for spec in USER_COLUMNS]
    assert all(f["sortable"] for f in fields.values()), "FR-UI-01: every column sorts"
    assert all(f["operators"] for f in fields.values()), "U-10: every column filters"
    # The screen's documented columns, as before (KAN-200, KAN-407): the rest one click away (ADR-060).
    assert [name for name, f in fields.items() if f["defaultVisible"]] == [
        "lastName", "status", "role", "accessRoles", "isDealerManager", "otherDealerships", "primaryLocation",
        "lastLoginAt",
    ]
    assert [o["value"] for o in fields["status"]["options"]] == ["invited", "active", "suspended", "deactivated"]
    assert fields["role"]["options"][0]["labelKey"] == "userRole.sales"
    assert fields["accessRoles"]["options"][1]["labelKey"] == "usersAdmin.accessRole.sales"
    assert fields["correspondenceLanguage"]["options"][0]["labelKey"] == "account.languages.de"


def test_another_betriebs_schema_is_404(client, users):
    response = client.get(f"/v1/dealerships/{uuid.uuid4()}/users/grid-schema", headers=users.headers)
    assert response.status_code == 404, response.text


# --- Every field sorts, both ways, across pages --------------------------------------------------


@pytest.mark.parametrize("field", list(SPECS))
@pytest.mark.parametrize("direction", ["asc", "desc"])
def test_every_field_sorts_both_ways_across_pages(client, engine, users, field, direction):
    spec = SPECS[field]
    ids = _pages(client, users.dealership, users.headers, sort=f"{field}:{direction}")

    assert sorted(ids) == sorted(users.rows), "every person of the Betrieb once, none of another"
    keys = [_value(users, spec, users.rows[i]) for i in ids]
    present = [k for k in keys if k is not None]
    assert keys[: len(present)] == present, "the people without a value come last"
    if field in WORKED_OUT:
        assert len(set(present)) >= 2, "the fixture gives the column something to order"
    descending = direction == "desc"
    words = field != "accessRoles" and (field in WORKED_OUT or is_plain_text_column(spec.column))
    if field != "hasSignatureImage" and words:
        assert present == text_sort_order(engine, present, descending=descending)
    else:
        # A stored code sorts as stored (the screen's order, KAN-200); the access roles by their codes.
        assert present == sorted(present, reverse=descending)


def test_the_word_columns_worked_out_do_not_sort_in_byte_order(engine, users):
    """The fixture is worth its names: for each worked-out word column, the word order of its
    values differs from byte order, so the sort test above would catch a column that lost the
    collation (ADR-190)."""
    for field in ("otherDealerships", "primaryLocation", "lineManager", "additionalLocations", "createdBy", "updatedBy"):
        present = [v for v in users.shown[field].values() if v is not None]
        assert text_sort_order(engine, present, descending=False) != sorted(present), field


def test_the_default_order_is_last_then_first_name(client, engine, users):
    ids = _pages(client, users.dealership, users.headers)
    names = [users.rows[i].last_name for i in ids]
    assert names == text_sort_order(engine, names, descending=False)
    # «Muster» and «muster» tie under the word collation: the first name settles it.
    tied = [users.rows[i].first_name for i in ids if users.rows[i].last_name.lower() == "muster"]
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
    got = _filtered(client, users.dealership, users.headers, predicate)
    assert got == {i for i, r in users.rows.items() if pick(r)}, predicate


@pytest.mark.parametrize(
    ("predicate", "people"),
    [
        ("accessRoles:is:technician", {"chiara"}),
        # «ist nicht»: everyone without the role, no role at all included.
        ("accessRoles:isNot:finance", {"chiara", "Élodie"}),
        ("accessRoles:in:technician,parts", {"Bruno", "chiara"}),
        # `platform_admin` is never shown, but a person holding it holds it.
        ("accessRoles:is:platform_admin", {"Dario"}),
        ("primaryLocation:contains:zür", {"Anna"}),
        # «ist nicht gleich» keeps the people with no value (ADR-102).
        ("primaryLocation:notEquals:BERN", {"Anna", "chiara", "Dario", "Élodie"}),
        ("additionalLocations:equals:BERN", {"Anna"}),
        ("additionalLocations:contains:ölt", {"Bruno"}),
        ("additionalLocations:notEquals:Zürich Nord", {"Anna", "Bruno", "Dario", "Élodie"}),
        ("lineManager:contains:CHIARA", {"Élodie"}),
        ("lineManager:equals:dario MUSTER", {"Bruno"}),
        # A colleague of another Betrieb is no name on this screen.
        ("lineManager:contains:anna", set()),
        ("createdBy:contains:élodie", {"Anna"}),
        ("updatedBy:equals:Bruno Ägerter", {"Dario"}),
        ("updatedBy:notEquals:Bruno Ägerter", {"Anna", "Bruno", "chiara", "Élodie"}),
        ("otherDealerships:contains:émile", {"Bruno", "Élodie"}),
        ("otherDealerships:notEquals:Émile Auto AG", {"Anna", "chiara", "Dario"}),
    ],
)
def test_a_worked_out_column_filters_as_its_cell_reads(client, users, predicate, people):
    got = _filtered(client, users.dealership, users.headers, predicate)
    assert got == {_person(users.rows, name) for name in people}, predicate


def test_every_field_takes_every_condition_its_type_allows(client, users):
    samples = {"text": "a", "number": "1", "money": "1.00", "date": "2026-01-01", "boolean": "true"}
    for spec in USER_COLUMNS:
        for op in spec.allowed_operators:
            if op in ("today", "thisWeek", "thisMonth", "thisYear"):
                predicate = f"{spec.api_name}:{op}"
            elif op in ("inTheLastDays", "moreThanDaysAgo"):
                predicate = f"{spec.api_name}:{op}:7"
            elif op == "isEmpty":
                predicate = f"{spec.api_name}:{op}"
            elif op == "in" and spec.value_type == "text":
                # KAN-1204 (ADR-377): a text set is a JSON array; a value may hold a comma.
                predicate = f'{spec.api_name}:{op}:["a", "b, c"]'
            elif op == "between":
                bounds = "2026-01-01,2026-02-01" if spec.value_type in ("date", "datetime") else "1,2"
                predicate = f"{spec.api_name}:{op}:{bounds}"
            elif spec.value_type == "enum":
                predicate = f"{spec.api_name}:{op}:{spec.enum_codes[0]}"
            else:
                predicate = f"{spec.api_name}:{op}:{samples.get(spec.value_type, '2026-01-01')}"
            response = client.get(f"/v1/dealerships/{users.dealership}/users", params={"filter": predicate},
                                  headers=users.headers)
            assert response.status_code == 200, (predicate, response.text)


def test_a_filter_is_anded_with_the_chip_the_job_title_and_the_search(client, users):
    """Each of filter, status chip and search box narrows what the other two leave: any two of
    them still find two people, all three only Anna."""
    dealership, headers, rows = users.dealership, users.headers, users.rows
    people = lambda *names: {_person(rows, n) for n in names}
    finance, active, search = "accessRoles:is:finance", {"status": "active"}, {"q": "a"}
    assert _filtered(client, dealership, headers, finance, **active, **search) == people("Anna")
    assert _filtered(client, dealership, headers, **active, **search) == people("Anna", "chiara")
    assert _filtered(client, dealership, headers, finance, **search) == people("Anna", "Dario")
    assert _filtered(client, dealership, headers, finance, **active) == people("Anna", "Bruno")
    # The job title too: Bruno and Dario are both in sales, only Bruno in the Verkauf department.
    assert _filtered(client, dealership, headers, "department:equals:Verkauf", role="sales") == people("Bruno")
    assert _filtered(client, dealership, headers, role="sales") == people("Bruno", "Dario")
    assert _filtered(client, dealership, headers, "department:equals:Verkauf") == people("Anna", "Bruno")


# --- «Weitere Betriebe» is the reader's ---------------------------------------------------------


def test_other_betriebe_sort_and_filter_over_what_the_reader_may_see(client, engine, users):
    """KAN-199: a manager sees the sister Betriebe they manage themselves - Élodie S1 and S2, never
    S3; platform staff see every one. The cell, the sort and the filter agree."""
    dealership, rows = users.dealership, users.rows
    zeta = "otherDealerships:equals:Zeta Motors AG"
    assert _filtered(client, dealership, users.headers, zeta) == set(), "S3 is not Élodie's to see"
    assert _filtered(client, dealership, users.staff_headers, zeta) == {_person(rows, "Anna"), _person(rows, "chiara")}

    for headers, expected in ((users.headers, users.shown["otherDealerships"]), (users.staff_headers,
                                                                                  users.staff_other_dealerships)):
        ids = _pages(client, dealership, headers, sort="otherDealerships:asc")
        keys = [expected[i] for i in ids]
        present = [k for k in keys if k is not None]
        assert keys == present + [None] * (len(keys) - len(present))
        assert present == text_sort_order(engine, present, descending=False)
        body = client.get(f"/v1/dealerships/{dealership}/users", params={"limit": 50}, headers=headers).json()
        cells = {uuid.UUID(item["id"]): item["otherDealershipNames"] for item in body["items"]}
        assert {i: (names[0] if names else None) for i, names in cells.items()} == expected
    # The two readers' orders differ, so the sort is the reader's.
    assert users.shown["otherDealerships"] != users.staff_other_dealerships


def test_the_site_cells_read_what_their_columns_sort_by(client, engine, users):
    """The list row names the sites by id and the screen shows their names: the primary site is
    the column's value, and the further sites come in word order, so the cell starts with the
    name the column sorts by («bern, Aarau» would sort as «Aarau»)."""
    body = client.get(f"/v1/dealerships/{users.dealership}/users", params={"limit": 50}, headers=users.headers).json()
    for item in body["items"]:
        person = uuid.UUID(item["id"])
        primary = item["primaryLocationId"]
        assert (users.site_names[uuid.UUID(primary)] if primary else None) == users.shown["primaryLocation"][person]
        further = [users.site_names[uuid.UUID(i)] for i in item["additionalLocationIds"]]
        assert further == text_sort_order(engine, further, descending=False)
        assert (further[0] if further else None) == users.shown["additionalLocations"][person]


def test_a_reader_who_manages_nothing_sees_no_other_betriebe(client, users):
    nobody = _token(users.dealership)
    assert _filtered(client, users.dealership, nobody, "otherDealerships:contains:a") == set()
    ids = _pages(client, users.dealership, nobody, sort="otherDealerships:desc")
    assert sorted(ids) == sorted(users.rows)


def test_another_betriebs_people_never_show(client, users):
    dealership, headers, rows = users.dealership, users.headers, users.rows
    assert _filtered(client, dealership, headers, "lastName:equals:Muster") == {
        i for i, r in rows.items() if r.last_name.lower() == "muster"}
    response = client.get(f"/v1/dealerships/{uuid.uuid4()}/users", params={"filter": "lastName:equals:Muster"},
                          headers=headers)
    assert response.status_code == 404, response.text


@pytest.mark.parametrize(
    ("params", "reason"),
    [
        ({"filter": "photoRef:is:x"}, "unknown_field"),
        ({"filter": "lastName:is:Muster"}, "operator_not_allowed"),
        ({"filter": "status:contains:act"}, "operator_not_allowed"),
        ({"filter": "accessRoles:contains:sales"}, "operator_not_allowed"),
        ({"filter": "status:is:invitation_expired"}, "invalid_filter_value"),
        ({"filter": "accessRoles:is:dealer_admin"}, "invalid_filter_value"),
        ({"filter": "isDealerManager:is:ja"}, "invalid_filter_value"),
        ({"filter": "lastName"}, "filter_malformed"),
        ({"sort": "lineManagerUserId:asc"}, "unknown_field"),
    ],
)
def test_anything_outside_the_registry_is_422(client, users, params, reason):
    response = client.get(f"/v1/dealerships/{users.dealership}/users", params=params, headers=users.headers)
    assert response.status_code == 422, response.text
    assert response.json()["error"]["details"]["reason"] == reason


def test_a_cursor_from_another_sort_is_refused_not_a_500(client, users):
    dealership, headers = users.dealership, users.headers
    first = client.get(f"/v1/dealerships/{dealership}/users", params={"sort": "lineManager:asc", "limit": 2},
                       headers=headers)
    cursor = first.json()["nextCursor"]
    assert cursor
    replay = client.get(f"/v1/dealerships/{dealership}/users",
                        params={"sort": "lastLoginAt:desc", "limit": 2, "cursor": cursor}, headers=headers)
    assert replay.status_code == 400, replay.text
