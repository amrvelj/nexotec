"""KAN-461 PR-2 — every Contacts grid column sortable and filterable, from one
served registry (FR-UI-01, ADR-060, ADR-179; U-10 closed by Anto, 2026-10-26),
as the Stock grid in PR-1 (`tests/inventory/test_kan461_stock_grid.py`).

The registry holds every persisted `contact` column or names why not; every
field the schema serves sorts both ways, paged; every condition it serves
filters, and the rows are the ones an independent evaluation of the predicate
picks. The worked-out columns (the ADR-067 projections, the domicile address,
the «Name» and «Kontakt» cells, tags, roles, contact groups) are evaluated
here from the child rows, and the SQL projection is held to
`compute_contact_projections_batch` — one rule, two readers. Over HTTP, on
Postgres.
"""

import datetime as dt
import json
import uuid
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from app.contact.models.contact import (
    AddressType,
    Contact,
    ContactAddress,
    ContactEmail,
    ContactGroupAssignment,
    ContactLifecycleStatus,
    ContactPhone,
    ContactRole,
    ContactRoleAssignment,
    ContactTag,
    ContactType,
    EmailType,
    Language,
    PhoneType,
)
from app.contact.services.contact_grid import CONTACT_COLUMNS, CONTACT_EXCLUDED_COLUMNS
from app.contact.services.projections import compute_contact_projections_batch
from app.contact.services.roles import CUSTOMER_LIFECYCLE_STATUSES
from app.core.auth import AccessRole
from app.core.base import utcnow
from app.core.list_query import NOT_YET_SERVED, OPERATORS_BY_TYPE
from app.core.text_collation import is_plain_text_column
from tests.cross_context.test_grid_exclusion_filters import _headers
from tests.text_sort_support import text_sort_order
from tests.token_support import dealer_group_of

ZURICH = ZoneInfo("Europe/Zurich")
SPECS = {spec.api_name: spec for spec in CONTACT_COLUMNS}
ROWS = 7
_WORDS = ["Alpha", "beta", "Gamma", "alpha", "Delta", "Epsilon", "Zeta"]
_DAY_OFFSETS = [0, None, -3, -40, -400, 10, -3]  # days from today; None = no value

# The seven contacts' child rows: what each holds, so the worked-out columns
# are evaluated here independently of the SQL that serves them.
_TYPES = [ContactType.INDIVIDUAL, ContactType.BUSINESS, ContactType.INDIVIDUAL, ContactType.INDIVIDUAL,
          ContactType.BUSINESS, ContactType.INDIVIDUAL, ContactType.INDIVIDUAL]
_FIRST = ["Anna", None, "beat", "Anna", None, "Carla", None]
_LAST = ["Zeller", None, "Meier", "ackermann", None, None, None]
_COMPANY = [None, "Garage Alpha AG", None, "Nebenfirma", "beta Motoren GmbH", None, None]
_LIFECYCLE = [ContactLifecycleStatus.ACTIVE, ContactLifecycleStatus.PROSPECT, ContactLifecycleStatus.INACTIVE,
              ContactLifecycleStatus.ACTIVE, ContactLifecycleStatus.DO_NOT_CONTACT, ContactLifecycleStatus.ACTIVE,
              ContactLifecycleStatus.PROSPECT]
# (type, number, primary, closed, do-not-use) — a closed or flagged row never shows; an
# unflagged group shows its oldest usable row; a flagged primary wins over an older row.
_PHONES: list[list[tuple[PhoneType, str, bool, bool, bool]]] = [
    [(PhoneType.MOBILE, "+41790000001", True, False, False), (PhoneType.LANDLINE, "+41440000001", True, False, False)],
    [(PhoneType.MOBILE, "+41790000009", True, True, False), (PhoneType.LANDLINE, "+41440000002", False, False, False)],
    [(PhoneType.MOBILE, "+41790000003", True, False, False), (PhoneType.WORK, "+41580000003", True, False, False)],
    [(PhoneType.MOBILE, "+41790000001", True, False, False)],
    [(PhoneType.MOBILE, "+41790000008", True, False, True), (PhoneType.LANDLINE, "+41440000005", True, False, False)],
    [(PhoneType.WORK, "+41580000006", True, False, False)],
    [(PhoneType.MOBILE, "+41790000007", False, False, False), (PhoneType.MOBILE, "+41790000002", True, False, False)],
]
_EMAILS: list[list[tuple[EmailType, str]]] = [
    [(EmailType.PERSONAL, "anna@privat.ch"), (EmailType.WORK, "anna@firma.ch")],
    [(EmailType.WORK, "info@alpha.ch")],
    [(EmailType.PERSONAL, "Beat@privat.ch")],
    [(EmailType.WORK, "anna@neben.ch")],
    [(EmailType.PERSONAL, "x@beta.ch")],
    [(EmailType.WORK, "carla@firma.ch")],
    [],
]
# (street, house number, line 2, postal code, locality, canton, country) or None; contact 5's
# address is a billing one, so it has no domicile.
_ADDRESSES = [
    ("Bahnhofstrasse", "1", None, "8001", "Zürich", "ZH", "CH"),
    ("avenue de la Gare", "12a", "c/o Alpha", "1003", "Lausanne", "VD", "CH"),
    ("Bahnhofstrasse", "7", None, "8001", "Zürich", "ZH", "CH"),
    ("Hauptstrasse", "3", "Postfach", "3011", "Bern", "BE", "CH"),
    ("Industriestrasse", "20", None, "6300", "Zug", "ZG", "CH"),
    ("Rechnungsweg", "1", None, "9000", "St. Gallen", "SG", "CH"),
    None,
]
_TAGS = [["VIP", "alpha"], [], ["beta"], ["Alpha"], ["gamma", "Delta"], [], ["Zeta"]]
# (role, closed): a closed role is no role.
_ROLES = [
    [(ContactRole.CUSTOMER, False)],
    [(ContactRole.CUSTOMER, False)],
    [(ContactRole.CUSTOMER, False), (ContactRole.SUPPLIER, False)],
    [(ContactRole.SUPPLIER, False)],
    [(ContactRole.CUSTOMER, False)],
    [(ContactRole.CUSTOMER, True), (ContactRole.SUPPLIER, False)],
    [(ContactRole.CUSTOMER, False)],
]
_CONTACT_GROUPS = [["privat"], ["gewerbe", "flotte"], [], ["privat"], ["flotte"], [], ["gewerbe"]]

_EXPLICIT = {
    "contactNumber": [f"K-{100 + (i * 37) % 97:04d}" for i in range(ROWS)],
    "nationality": ["CH", "DE", None, "CH", "FR", None, "AT"],
    "advisor": ["Zora Keller", None, "anna Muster", "Zora Keller", "Bruno Weiss", None, "Anna Muster"],
}


# --- The registry is complete --------------------------------------------------------------


def test_every_persisted_contact_column_is_a_grid_column_or_excluded_with_a_reason():
    persisted = {column.key for column in Contact.__table__.columns}
    registered = {spec.column.key for spec in CONTACT_COLUMNS if spec.column is not None} & persisted
    excluded = set(CONTACT_EXCLUDED_COLUMNS)

    assert registered & excluded == set()
    assert persisted - registered - excluded == set(), "decide: a grid column, or excluded with its reason"
    assert excluded - persisted == set()
    assert all(reason.strip() for reason in CONTACT_EXCLUDED_COLUMNS.values())


def test_every_contact_grid_column_sorts():
    assert [spec.api_name for spec in CONTACT_COLUMNS if not spec.sortable] == []


def test_the_projections_are_read_from_the_child_rows_never_a_flat_column():
    """ADR-067: the six projections are never stored — each grid column reads
    the child rows, not the frozen pre-ADR-067 mirror."""

    for api_name in ("phoneMobile", "phoneLandline", "phoneWork", "email", "emailSecondary", "addressStreet",
                     "addressHouseNumber", "addressPostalCode", "addressLocality", "addressCanton", "addressCountry"):
        assert SPECS[api_name].column.key.startswith("grid_"), api_name


# --- The served schema ------------------------------------------------------------------


def test_the_grid_schema_serves_the_registry(client):
    response = client.get("/v1/contacts/grid-schema", headers=_headers(uuid.uuid4(), AccessRole.SALES))

    assert response.status_code == 200, response.text
    fields = {field["field"]: field for field in response.json()["fields"]}
    assert list(fields) == list(SPECS)
    assert fields["creditLimit"] == {
        "field": "creditLimit", "type": "money", "operators": [op for op in OPERATORS_BY_TYPE["money"] if ("money", op) not in NOT_YET_SERVED], "sortable": True,
        "labelKey": "contactsList.columns.creditLimit", "defaultVisible": False, "options": None, "withheld": False,
    }
    assert fields["language"]["options"] == [
        {"value": code.value, "labelKey": f"contactEnums.language.{code.value}"} for code in Language
    ]
    assert len(fields["addressCanton"]["options"]) == 26
    # Anto's default set (KAN-1206, 22.12.2026, answer 2 «A»); the rest the SPA shows as the width allows.
    assert {name for name, field in fields.items() if field["defaultVisible"]} == {
        "contactNumber", "name", "roles", "blocks", "phone", "email", "addressLocality",
    }
    # Filtered through their own parameters, still sorted.
    assert fields["advisor"]["operators"] == [] and fields["advisor"]["sortable"]
    assert fields["contactGroups"]["operators"] == [] and fields["contactGroups"]["sortable"]


# --- The seeded contacts -----------------------------------------------------------------------


def _value(spec, i: int, now: dt.datetime):
    if spec.api_name in _EXPLICIT:
        return _EXPLICIT[spec.api_name][i]
    column = spec.column
    nullable = column.property.columns[0].nullable
    kind = spec.value_type
    if kind == "text":
        if nullable and i in (1, 5):
            return None
        return f"{spec.api_name[:12]} {_WORDS[i]}"
    if kind == "enum":
        members = list(spec.enum)
        return members[(i * 2) % len(members)]
    if kind in ("number", "money"):
        if nullable and i in (1, 5):
            return None
        return Decimal(["25900", "0", "18450.5", "25900", "99000", "0", "7.7"][i]).quantize(Decimal("0.01"))
    if kind == "boolean":
        values = [True, None, False, True, False, None, True]
        return values[i] if nullable else bool(values[i])
    offset = _DAY_OFFSETS[i]
    if offset is None:
        return None if nullable else now
    if kind == "date":
        return now.astimezone(ZURICH).date() + dt.timedelta(days=offset)
    return now + dt.timedelta(days=offset, hours=-i)


def _seed_children(db_session, group_id, contact_id, i: int, now: dt.datetime) -> None:
    for n, (phone_type, number, primary, closed, do_not_use) in enumerate(_PHONES[i]):
        db_session.add(ContactPhone(
            group_id=group_id, contact_id=contact_id, phone_type=phone_type, phone_e164=number,
            phone_normalised=number, is_primary=primary, valid_to=now if closed else None, do_not_use=do_not_use,
            created_at=now - dt.timedelta(minutes=10 - n),
        ))
    for n, (email_type, address) in enumerate(_EMAILS[i]):
        db_session.add(ContactEmail(
            group_id=group_id, contact_id=contact_id, email_type=email_type, email_address=address, is_primary=True,
            created_at=now - dt.timedelta(minutes=10 - n),
        ))
    if _ADDRESSES[i] is not None:
        street, number, line2, postal, locality, canton, country = _ADDRESSES[i]
        db_session.add(ContactAddress(
            group_id=group_id, contact_id=contact_id,
            address_type=AddressType.BILLING if i == 5 else AddressType.DOMICILE,
            address_street=street, address_house_number=number, address_line2=line2, address_postal_code=postal,
            address_locality=locality, address_canton=canton, address_country=country, is_primary=True,
        ))
    for tag in _TAGS[i]:
        db_session.add(ContactTag(group_id=group_id, contact_id=contact_id, tag=tag))
    for role, closed in _ROLES[i]:
        db_session.add(ContactRoleAssignment(
            group_id=group_id, contact_id=contact_id, role=role, valid_to=now if closed else None,
        ))
    for code in _CONTACT_GROUPS[i]:
        db_session.add(ContactGroupAssignment(group_id=group_id, contact_id=contact_id, value_code=code))


def _contact(group_id, number: str, **kwargs) -> Contact:
    fields = {"contact_type": ContactType.INDIVIDUAL, "language": Language.DE,
              "lifecycle_status": ContactLifecycleStatus.ACTIVE, **kwargs}
    return Contact(group_id=group_id, contact_number=number, **fields)


@pytest.fixture
def contacts(db_session):
    """Seven contacts of one group, every grid column filled with values
    that tie, differ in case, and are missing; a merged contact of the group
    and another group's contact beside."""

    tenant_id = uuid.uuid4()
    group_id = dealer_group_of(tenant_id)
    now = utcnow()
    ids = []
    for i in range(ROWS):
        contact = _contact(group_id, "")
        for spec in CONTACT_COLUMNS:
            if spec.column is not None and spec.column.key in Contact.__table__.columns:
                setattr(contact, spec.column.key, _value(spec, i, now))
        contact.contact_type = _TYPES[i]
        contact.first_name, contact.last_name, contact.company_name = _FIRST[i], _LAST[i], _COMPANY[i]
        contact.lifecycle_status = _LIFECYCLE[i]
        db_session.add(contact)
        db_session.flush()
        _seed_children(db_session, group_id, contact.id, i, now)
        ids.append(contact.id)
    merged = _contact(group_id, "K-MERGED", lifecycle_status=ContactLifecycleStatus.MERGED, last_name="Zeller")
    other = _contact(uuid.uuid4(), "K-FREMD", last_name="Zeller")
    db_session.add_all([merged, other])
    db_session.commit()
    items = {contact_id: db_session.get(Contact, contact_id) for contact_id in ids}
    return tenant_id, items, merged.id


def _expected(i: int) -> dict:
    """Each worked-out column of contact `i`, evaluated from what was seeded."""

    def pick(rows):
        usable = [row for row in rows if not row[3] and not row[4]]
        return next((row[1] for row in usable if row[2]), usable[0][1] if usable else None)

    phones = {t: pick([p for p in _PHONES[i] if p[0] is t]) for t in PhoneType}
    personal = next((a for t, a in _EMAILS[i] if t is EmailType.PERSONAL), None)
    work = next((a for t, a in _EMAILS[i] if t is EmailType.WORK), None)
    address = _ADDRESSES[i] if i != 5 else None
    if _TYPES[i] is ContactType.BUSINESS:
        name = name_sort = _COMPANY[i] or None
    else:
        name = " ".join(part for part in (_FIRST[i], _LAST[i]) if part) or None
        name_sort = " ".join(part for part in (_LAST[i], _FIRST[i]) if part) or None
    out = {
        "name": name, "nameSort": name_sort,
        "phoneMobile": phones[PhoneType.MOBILE], "phoneLandline": phones[PhoneType.LANDLINE],
        "phoneWork": phones[PhoneType.WORK],
        "email": personal or work, "emailSecondary": work if personal else None,
        "tags": _TAGS[i],
        "roles": sorted(role.value for role, closed in _ROLES[i] if not closed),
        "contactGroups": sorted(_CONTACT_GROUPS[i]),
    }
    out["contact"] = out["phoneMobile"] or out["email"]
    for n, field in enumerate(("addressStreet", "addressHouseNumber", "addressLine2", "addressPostalCode",
                               "addressLocality", "addressCanton", "addressCountry")):
        out[field] = address[n] if address else None
    return out


def test_the_sql_projections_are_the_read_models_projections(contacts, db_session):
    """One rule, two readers: the grid's columns in SQL and the response's
    projections in Python (`compute_contact_projections_batch`) agree on
    every seeded contact — the closed row, the do-not-use row, the flagged
    primary over an older row, the personal/work e-mail split."""

    _tenant_id, items, _merged = contacts
    batch = compute_contact_projections_batch(db_session, list(items))
    rows = db_session.execute(
        select(
            Contact.id, Contact.grid_phone_mobile, Contact.grid_phone_landline, Contact.grid_phone_work,  # type: ignore[attr-defined]
            Contact.grid_email, Contact.grid_email_secondary,  # type: ignore[attr-defined]
            *(getattr(Contact, grid_name) for grid_name in _ADDRESS_COLUMNS),
        ).where(Contact.id.in_(list(items)))
    ).all()
    assert len(rows) == ROWS
    for row in rows:
        python = batch[row.id]
        address = python["address"]
        assert (row.grid_phone_mobile, row.grid_phone_landline, row.grid_phone_work, row.grid_email,
                row.grid_email_secondary) == (python["phone_mobile"], python["phone_landline"], python["phone_work"],
                                              python["email"], python["email_secondary"])
        for grid_name, attribute in _ADDRESS_COLUMNS.items():
            assert getattr(row, grid_name) == (getattr(address, attribute.key) if address else None), grid_name
        i = list(items).index(row.id)
        expected = _expected(i)
        assert (row.grid_phone_mobile, row.grid_email, row.grid_email_secondary) == (
            expected["phoneMobile"], expected["email"], expected["emailSecondary"])


# Every part of the domicile address the grid shows, against the read model's address row.
_ADDRESS_COLUMNS = {
    f"grid_{attribute.key}": attribute
    for attribute in (
        ContactAddress.address_street, ContactAddress.address_house_number, ContactAddress.address_line2,
        ContactAddress.address_postal_code, ContactAddress.address_locality, ContactAddress.address_canton,
        ContactAddress.address_country,
    )
}


def _key(spec, i: int, contact: Contact):
    """The value contact `i` sorts by on `spec`."""

    expected = _expected(i)
    if spec.api_name == "name":
        return expected["nameSort"]
    if spec.api_name in ("tags", "roles", "contactGroups"):
        return expected[spec.api_name]  # a list; reduced to its first value by the caller
    if spec.api_name in expected:
        return expected[spec.api_name]
    if spec.api_name == "lifecycleStatus":
        return contact.lifecycle_status
    return getattr(contact, spec.column.key)


def _pages(client, headers, **params) -> list[str]:
    ids: list[str] = []
    cursor = None
    for _ in range(20):
        query = {**params, "limit": 3, **({"cursor": cursor} if cursor else {})}
        response = client.get("/v1/contacts", params=query, headers=headers)
        assert response.status_code == 200, (params, response.text)
        body = response.json()
        ids.extend(item["id"] for item in body["items"])
        cursor = body["nextCursor"]
        if cursor is None:
            return ids
    raise AssertionError("paging never ended")


# --- Every field sorts, both ways, across pages ---------------------------------------------


@pytest.mark.parametrize("field", list(SPECS))
@pytest.mark.parametrize("direction", ["asc", "desc"])
def test_every_field_sorts_both_ways_across_pages(client, engine, contacts, field, direction):
    tenant_id, items, _merged = contacts
    spec = SPECS[field]
    order = list(items)
    ids = _pages(client, _headers(tenant_id, AccessRole.SALES), sort=f"{field}:{direction}")

    assert sorted(ids) == sorted(str(i) for i in items), "every contact once, no merged one, none of another group"
    keys = []
    for contact_id in ids:
        i = order.index(uuid.UUID(contact_id))
        key = _key(spec, i, items[uuid.UUID(contact_id)])
        if isinstance(key, list):
            # A multi-valued field sorts by its first value: a tag under the collation, a code
            # in code order.
            key = (text_sort_order(engine, key)[0] if spec.api_name == "tags" else min(key)) if key else None
        keys.append(key)
    present = [k for k in keys if k is not None]
    assert keys[: len(present)] == present, "the contacts without a value come last"
    descending = direction == "desc"
    present = [k.value if hasattr(k, "value") and not isinstance(k, bool) else k for k in present]
    sort_column = spec.sort_column if spec.sort_column is not None else spec.column
    if spec.value_type == "text" and (is_plain_text_column(sort_column) or spec.api_name == "tags"):
        assert present == text_sort_order(engine, present, descending=descending)
    else:
        assert present == sorted(present, reverse=descending)


# --- Every condition filters, the rows are the right ones ------------------------------------


def _as_day(value):
    if isinstance(value, dt.datetime):
        return value.astimezone(ZURICH).date()
    return value


def _display(spec, i: int, contact: Contact):
    """The value a predicate on `spec` reads for contact `i`."""

    if spec.api_name == "name":
        return _expected(i)["name"]
    value = _key(spec, i, contact)
    if hasattr(value, "value") and spec.value_type == "enum":
        return value.value
    return value


def _cases(spec, items) -> list[tuple[str, str | None, object]]:
    values = [_display(spec, i, contact) for i, contact in enumerate(items.values())]
    present = [v for v in values if v not in (None, [])]
    kind = spec.value_type
    cases = []
    for op in spec.allowed_operators:
        if op == "isEmpty":
            cases.append((op, None, None))
        elif kind == "text" and op == "in":
            # KAN-1204 (ADR-377): a set of values, a JSON array; the second differs only in case.
            first = present[0][0] if isinstance(present[0], list) else present[0]
            last_value = present[-1][-1] if isinstance(present[-1], list) else present[-1]
            chosen = [first, last_value.upper()]
            cases.append((op, json.dumps(chosen), chosen))
        elif kind == "text":
            word = present[0][0] if isinstance(present[0], list) else present[0]
            last = word.split(" ")[-1]
            needle = (last[1:4] if len(last) > 3 else last) if op == "contains" else word.upper()
            cases.append((op, needle, needle))
        elif kind == "enum":
            seen: list[str] = []
            for value in present:
                for code in value if isinstance(value, list) else [value]:
                    if code not in seen:
                        seen.append(code)
            codes = seen[:2]
            cases.append((op, ",".join(codes) if op == "in" else codes[0], codes if op == "in" else codes[0]))
        elif kind in ("number", "money"):
            ordered = sorted(present)
            mid = ordered[len(ordered) // 2]
            if op == "between":
                cases.append((op, f"{ordered[0]},{mid}", (ordered[0], mid)))
            else:
                cases.append((op, str(mid), Decimal(str(mid))))
        elif kind == "boolean":
            cases.extend([(op, "true", True), (op, "false", False)])
        elif op in ("inTheLastDays", "moreThanDaysAgo"):
            cases.append((op, "30", 30))
        elif op in ("on", "before", "after", "atLeast", "atMost"):
            day = _as_day(present[2])
            cases.append((op, day.isoformat(), day))
        elif op == "between":
            days = sorted({_as_day(v) for v in present})
            cases.append((op, f"{days[1].isoformat()},{days[-2].isoformat()}", (days[1], days[-2])))
        else:
            cases.append((op, None, None))
    return cases


def _matches(spec, op, expected, i: int, contact: Contact) -> bool:
    value = _display(spec, i, contact)
    kind = spec.value_type
    if op == "isEmpty":
        return value is None or value == ""
    if spec.api_name == "lifecycleStatus":
        # Prospect / active / inactive are the customer role's (KAN-464 Q1).
        is_customer = ContactRole.CUSTOMER.value in _expected(i)["roles"]

        def holds(code):
            return value == code and (is_customer or ContactLifecycleStatus(code) not in CUSTOMER_LIFECYCLE_STATUSES)

        if op == "in":
            return any(holds(code) for code in expected)
        return holds(expected) if op == "is" else not holds(expected)
    if isinstance(value, list):
        if kind == "text":
            if op == "in":
                return any(tag.lower() == v.lower() for tag in value for v in expected)
            if op == "contains":
                return any(expected.lower() in tag.lower() for tag in value)
            same = any(tag.lower() == expected.lower() for tag in value)
            return same if op == "equals" else not same
        if op == "in":
            return any(code in expected for code in value)
        return (expected in value) if op == "is" else (expected not in value)
    if kind == "text":
        if op == "in":
            return value is not None and value.lower() in {v.lower() for v in expected}
        if op == "contains":
            return value is not None and expected.lower() in value.lower()
        same = value is not None and value.lower() == expected.lower()
        return same if op == "equals" else not same
    if kind == "enum":
        if op == "in":
            return value in expected
        return value == expected if op == "is" else value != expected
    if kind in ("number", "money"):
        if value is None:
            return False
        if op == "between":
            low, high = expected
            return low <= value <= high
        return {"equals": value == expected, "greaterThan": value > expected, "lessThan": value < expected,
                "atLeast": value >= expected, "atMost": value <= expected}[op]
    if kind == "boolean":
        return value is expected
    if value is None:
        return False
    day = _as_day(value)
    today = utcnow().astimezone(ZURICH).date()
    monday = today - dt.timedelta(days=today.weekday())
    checks = {
        "today": lambda: day == today,
        "thisWeek": lambda: monday <= day < monday + dt.timedelta(days=7),
        "thisMonth": lambda: (day.year, day.month) == (today.year, today.month),
        "thisYear": lambda: day.year == today.year,
        "inTheLastDays": lambda: today - dt.timedelta(days=expected) <= day <= today,
        "moreThanDaysAgo": lambda: day < today - dt.timedelta(days=expected),
        "on": lambda: day == expected,
        "before": lambda: day < expected,
        "after": lambda: day > expected,
        "atLeast": lambda: day >= expected,
        "atMost": lambda: day <= expected,
        "between": lambda: expected[0] <= day <= expected[1],
    }
    return checks[op]()


@pytest.mark.parametrize("field", [name for name, spec in SPECS.items() if spec.allowed_operators])
def test_every_condition_of_every_field_filters_to_the_right_rows(client, contacts, field):
    tenant_id, items, _merged = contacts
    spec = SPECS[field]
    headers = _headers(tenant_id, AccessRole.SALES)
    cases = _cases(spec, items)
    assert cases, field
    for op, wire, expected in cases:
        predicate = f"{field}:{op}" + (f":{wire}" if wire is not None else "")
        response = client.get("/v1/contacts", params={"filter": predicate, "limit": 50}, headers=headers)
        assert response.status_code == 200, (predicate, response.text)
        got = {item["id"] for item in response.json()["items"]}
        want = {
            str(contact_id) for i, (contact_id, contact) in enumerate(items.items())
            if _matches(spec, op, expected, i, contact)
        }
        assert got == want, predicate
        assert response.json()["total"] == len(want), predicate


def test_the_fields_filtered_elsewhere_serve_no_condition_and_refuse_one(client):
    headers = _headers(uuid.uuid4(), AccessRole.SALES)
    for field in ("advisor", "contactGroups"):
        response = client.get("/v1/contacts", params={"filter": f"{field}:contains:a"}, headers=headers)
        assert response.status_code == 422, response.text
        assert response.json()["error"]["details"]["reason"] == "operator_not_allowed"


def test_a_merged_contact_shows_only_when_a_predicate_names_merged(client, contacts):
    tenant_id, _items, merged = contacts
    headers = _headers(tenant_id, AccessRole.SALES)

    def ids(**params):
        response = client.get("/v1/contacts", params={**params, "limit": 50}, headers=headers)
        assert response.status_code == 200, response.text
        return {item["id"] for item in response.json()["items"]}

    assert str(merged) not in ids()
    assert str(merged) not in ids(filter="lastName:equals:zeller")
    assert ids(filter="lifecycleStatus:is:merged") == {str(merged)}
    assert str(merged) in ids(filter="lifecycleStatus:in:merged,active")
    assert str(merged) not in ids(filter="lifecycleStatus:isNot:active")
    # The legacy switch still works.
    assert str(merged) in ids(includeMerged="true") | ids(include_merged="true")


def test_predicates_are_anded_and_a_legacy_parameter_is_one_of_them(client, contacts):
    tenant_id, items, _merged = contacts
    headers = _headers(tenant_id, AccessRole.SALES)
    response = client.get(
        "/v1/contacts",
        params=[("filter", "tags:contains:alp"), ("filter", "addressLocality:equals:zürich"),
                ("contactType", "individual")],
        headers=headers,
    )
    assert response.status_code == 200, response.text
    want = {
        str(contact_id) for i, contact_id in enumerate(items)
        if any("alp" in tag.lower() for tag in _TAGS[i]) and _expected(i)["addressLocality"] == "Zürich"
        and _TYPES[i] is ContactType.INDIVIDUAL
    }
    assert want, "the case selects a row"
    assert {item["id"] for item in response.json()["items"]} == want


def test_a_text_filter_takes_wildcards_and_colons_literally(client, contacts):
    tenant_id, _items, _merged = contacts
    headers = _headers(tenant_id, AccessRole.SALES)
    for value in ("%", "_", "a:b"):
        response = client.get("/v1/contacts", params={"filter": f"notes:contains:{value}"}, headers=headers)
        assert response.status_code == 200 and response.json()["items"] == [], value


@pytest.mark.parametrize(
    ("notes", "typed"),
    [("Geboren in İstanbul", "İ"), ("ΟΔΟΣ ΑΘΗΝΩΝ", "ΟΣ"), ("ΟΔΟΣ ΑΘΗΝΩΝ", "οδοσ"), ("50% auf A/B_C", "0% AUF a/b_")],
)
def test_a_text_filter_finds_what_the_database_folds_alike(client, db_session, contacts, notes, typed):
    """Both sides are folded by Postgres (KAN-1112): Python writes a small «İ» as two characters and a last
    «Σ» as «ς», and a text typed as it stands in the record was not found."""

    tenant_id, items, _merged = contacts
    contact = next(iter(items.values()))
    contact.notes = notes
    db_session.commit()
    response = client.get(
        "/v1/contacts", params={"filter": f"notes:contains:{typed}"}, headers=_headers(tenant_id, AccessRole.SALES)
    )
    assert [item["id"] for item in response.json()["items"]] == [str(contact.id)], response.text


# --- 422 outside the registry ------------------------------------------------------------


@pytest.mark.parametrize(
    ("params", "reason"),
    [
        ({"filter": "colour:is:red"}, "unknown_field"),
        ({"filter": "creditLimit:contains:5"}, "operator_not_allowed"),
        ({"filter": "creditLimit"}, "filter_malformed"),
        ({"filter": "creditLimit:atLeast:12'000"}, "invalid_filter_value"),
        ({"filter": "language:is:rm"}, "invalid_filter_value"),
        ({"filter": "addressCanton:is:XX"}, "invalid_filter_value"),
        ({"filter": "roles:is:dealer"}, "invalid_filter_value"),
        ({"filter": "birthDate:on:15.11.2026"}, "invalid_filter_value"),
        ({"filter": "newsletter:is:ja"}, "invalid_filter_value"),
        ({"sort": "colour:asc"}, "unknown_field"),
        ({"sort": "lastName:up"}, "sort_malformed"),
        # Excluded, never a field: the frozen mirror and the tax id.
        ({"filter": "taxId:equals:CHE"}, "unknown_field"),
        ({"sort": "duplicateOfContactId:asc"}, "unknown_field"),
    ],
)
def test_anything_outside_the_registry_is_422_with_its_reason(client, params, reason):
    response = client.get("/v1/contacts", params=params, headers=_headers(uuid.uuid4(), AccessRole.SALES))

    assert response.status_code == 422, response.text
    assert response.json()["error"]["details"]["reason"] == reason


def test_a_cursor_from_another_sort_is_refused_not_a_500(client, contacts):
    tenant_id, _items, _merged = contacts
    headers = _headers(tenant_id, AccessRole.SALES)
    first = client.get("/v1/contacts", params={"sort": "creditLimit:asc", "limit": 2}, headers=headers)
    cursor = first.json()["nextCursor"]
    assert cursor is not None

    replay = client.get("/v1/contacts", params={"sort": "birthDate:asc", "limit": 2, "cursor": cursor}, headers=headers)
    assert replay.status_code == 400, replay.text


def test_the_phone_and_block_columns_are_worked_out_from_the_contact(contacts, db_session, client):
    """KAN-1206 (Anto, 22.12.2026, answer 2 «A»): «Telefon» is the usable mobile, else the landline,
    else the work number; «Sperre» holds «Gesperrt» or the credit block; the view «Gesperrt» is
    `blocks:is:true`."""

    tenant_id, items, _merged = contacts
    # One contact «Gesperrt» only, one under the credit block only, the rest under neither.
    for n, contact in enumerate(items.values()):
        contact.blocked, contact.credit_block = n == 0, n == 1
    db_session.commit()
    rows = db_session.execute(
        select(Contact.id, Contact.grid_phone, Contact.grid_blocks).where(Contact.id.in_(list(items)))  # type: ignore[attr-defined]
    ).all()
    blocked = set()
    for row in rows:
        expected = _expected(list(items).index(row.id))
        assert row.grid_phone == (expected["phoneMobile"] or expected["phoneLandline"] or expected["phoneWork"])
        contact = items[row.id]
        assert row.grid_blocks is bool(contact.blocked or contact.credit_block)
        if row.grid_blocks:
            blocked.add(str(row.id))
    assert len(blocked) == 2

    response = client.get("/v1/contacts", headers=_headers(tenant_id, AccessRole.SALES), params={"filter": "blocks:is:true", "limit": 50})
    assert response.status_code == 200, response.text
    assert {item["id"] for item in response.json()["items"]} == blocked
