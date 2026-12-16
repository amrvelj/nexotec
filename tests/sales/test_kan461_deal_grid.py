"""KAN-461 PR-4c (ADR-179, FR-UI-01, ADR-060): the Sales list («Offerten & Verträge») on the
list-query layer.

Every persisted fact of a deal row is a column or excluded with its reason; every column sorts
both ways across pages and filters with the right rows; the status reads as the cell shows it - an
offer's «open» and a contract's «pending» are one «Offen» - and sorts in the order a deal passes it;
the margin neither sorts nor filters while it is withheld (ADR-370; held in
tests/platform/test_kan872_private_figures.py); a filter is ANDed with the chips and the search;
a draft offer never shows; anything outside the registry is 422; another Betrieb's deal never
shows (rule 7)."""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import inspect

from app.core.auth import AccessRole, create_access_token
from app.core.base import utcnow
from app.core.relative_dates import today_in_session_zone
from app.core.text_collation import is_plain_text_column
from app.sales.models.deal import SalesDeal
from app.sales.schemas.deal import DealRead
from app.sales.services.deal_grid import DEAL_COLUMNS, DEAL_EXCLUDED_COLUMNS
from tests.text_sort_support import text_sort_order
from tests.token_support import dealer_group_of

SPECS = {spec.api_name: spec for spec in DEAL_COLUMNS}
LIST = "/v1/sales/deals"
_RANK = {"open": 1, "confirmed": 2, "invoiced": 3, "cancelled": 4}


def _zone_day(moment: dt.datetime) -> dt.date:
    return moment.astimezone(today_in_session_zone()[1]).date()


def _headers(tenant_id: uuid.UUID) -> dict[str, str]:
    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=tenant_id, group_id=dealer_group_of(str(tenant_id)),
        roles=frozenset({AccessRole.SALES}),
    )
    return {"Authorization": f"Bearer {token}"}


_SELLER = uuid.uuid4()
# entity, status, number, offer no., contract no., buyer, car, stock no., seller, price, margin,
# documents, vehicle changed (days ago), signed (days ago)
_DEALS = [
    ("offer", "open", "O-26-0004", "O-26-0004", None, "Zürcher, Anna", "VW Golf 1.5 TSI", "L-0012",
     "Meier Beat", "31900.00", "2100.00", 1, None, None),
    ("contract", "pending", "C-000002", "O-26-0001", "C-000002", "Ärni, Paul", "Škoda Octavia Combi", None,
     "Brunner Eva", "27450.00", None, 0, 2, None),
    ("contract", "confirmed", "C-000001", None, "C-000001", "baumann, Lea", "Audi A4 Avant", "L-0007",
     "Meier Beat", "44800.00", "3900.50", 3, None, 5),
    ("contract", "invoiced", "C-000003", "O-26-0002", "C-000003", None, None, None,
     None, None, None, 2, None, 40),
    ("offer", "cancelled", "O-26-0003", "O-26-0003", None, "Égger, Max", "Volvo XC60", "L-0003",
     "brunner Eva", "52000.00", "-150.00", 0, 9, None),
]


@pytest.fixture
def deals(db_session):
    """Five listed deals of one Betrieb (one in each status the list shows, a pending contract among
    them, gaps in every optional field), a draft offer that never shows, and another Betrieb's deal."""

    tenant = uuid.uuid4()
    now = utcnow()
    made: list[uuid.UUID] = []
    for index, (entity, status, number, offer_no, contract_no, buyer, car, stock_no, seller, price, margin,
                documents, changed, signed) in enumerate(_DEALS):
        row = SalesDeal(
            id=uuid.uuid4(), tenant_id=tenant, entity_type=entity, status=status, number=number,
            offer_id=uuid.uuid4() if offer_no else None, offer_number=offer_no,
            contract_id=uuid.uuid4() if contract_no else None, contract_number=contract_no,
            contact_id=uuid.uuid4() if buyer else None, contact_label=buyer, vehicle_label=car,
            stock_item_label=stock_no, owner_user_id=_SELLER if seller else None, owner_label=seller,
            gross_price=Decimal(price) if price else None, margin=Decimal(margin) if margin else None,
            documents_count=documents,
            vehicle_changed_at=now - dt.timedelta(days=changed) if changed is not None else None,
            contract_signed_at=now - dt.timedelta(days=signed) if signed is not None else None,
            created_at=now - dt.timedelta(days=30 - index), updated_at=now - dt.timedelta(hours=index),
        )
        db_session.add(row)
        made.append(row.id)
    db_session.add(SalesDeal(id=uuid.uuid4(), tenant_id=tenant, entity_type="offer", status="draft",
                             number="O-26-0009", contact_label="Zürcher, Anna", documents_count=0))
    db_session.add(SalesDeal(id=uuid.uuid4(), tenant_id=uuid.uuid4(), entity_type="offer", status="open",
                             number="O-26-0004", contact_label="Zürcher, Anna", documents_count=0))
    db_session.commit()
    rows = {row.id: row for row in db_session.query(SalesDeal).filter(SalesDeal.id.in_(made))}
    return _headers(tenant), rows


def _grid_status(row: SalesDeal) -> str:
    return "open" if row.status == "pending" else row.status


def _value(spec, row: SalesDeal):
    if spec.api_name == "status":
        return _grid_status(row)
    return getattr(row, spec.column.key)


def _pages(client, headers, **params) -> list[uuid.UUID]:
    ids: list[uuid.UUID] = []
    cursor = None
    for _ in range(20):
        query = {**params, "limit": 2, **({"cursor": cursor} if cursor else {})}
        response = client.get(LIST, params=query, headers=headers)
        assert response.status_code == 200, (params, response.text)
        body = response.json()
        ids.extend(uuid.UUID(item["id"]) for item in body["items"])
        cursor = body["nextCursor"]
        if cursor is None:
            return ids
    raise AssertionError("paging never ended")


def _filtered(client, headers, *predicates: str, **params) -> set[uuid.UUID]:
    response = client.get(LIST, params={"filter": list(predicates), "limit": 50, **params}, headers=headers)
    assert response.status_code == 200, response.text
    return {uuid.UUID(item["id"]) for item in response.json()["items"]}


# --- The registry is held to the model and the row -----------------------------------------------


def test_every_persisted_column_is_a_grid_column_or_excluded_with_a_reason():
    persisted = {c.key for c in inspect(SalesDeal).columns if getattr(c, "table", None) is not None
                 and c.table.name == "sales_deal"}
    registered = {getattr(spec.column, "key", None) for spec in DEAL_COLUMNS} & persisted
    excluded = set(DEAL_EXCLUDED_COLUMNS)

    assert registered & excluded == set()
    assert persisted - registered - excluded == set(), "decide: a grid column, or excluded with its reason"
    assert excluded - persisted == set(), "an exclusion names no column of the deal"
    assert all(reason.strip() for reason in DEAL_EXCLUDED_COLUMNS.values())


def test_every_grid_column_is_on_the_list_row():
    camel = {"".join(w.capitalize() if i else w for i, w in enumerate(n.split("_"))) for n in DealRead.model_fields}
    assert {spec.api_name for spec in DEAL_COLUMNS} <= camel


def test_the_served_schema_lists_every_column_and_the_default_set(client):
    response = client.get(f"{LIST}/grid-schema", headers=_headers(uuid.uuid4()))
    assert response.status_code == 200, response.text
    fields = {f["field"]: f for f in response.json()["fields"]}
    assert list(fields) == [spec.api_name for spec in DEAL_COLUMNS]
    assert all(f["sortable"] for f in fields.values()), "FR-UI-01: every column sorts"
    assert all(f["operators"] for f in fields.values()), "FR-UI-01: every column filters"
    # The list's columns as before (KAN-200, KAN-553); the rest one click away (ADR-060).
    assert [name for name, f in fields.items() if f["defaultVisible"]] == [
        "number", "entityType", "contactLabel", "vehicleLabel", "grossPrice", "ownerLabel", "status",
        "vehicleChangedAt", "margin", "updatedAt",
    ]
    assert [o["value"] for o in fields["status"]["options"]] == ["open", "confirmed", "invoiced", "cancelled"]
    assert fields["status"]["options"][0]["labelKey"] == "salesEnums.dealStatus.open"
    assert [o["value"] for o in fields["entityType"]["options"]] == ["offer", "contract"]


# --- Every field sorts, both ways, across pages --------------------------------------------------


@pytest.mark.parametrize("field", list(SPECS))
@pytest.mark.parametrize("direction", ["asc", "desc"])
def test_every_field_sorts_both_ways_across_pages(client, engine, deals, field, direction):
    headers, rows = deals
    spec = SPECS[field]
    ids = _pages(client, headers, sort=f"{field}:{direction}")

    assert sorted(ids) == sorted(rows), "every listed deal of the Betrieb once, no draft, none of another"
    keys = [_value(spec, rows[i]) for i in ids]
    present = [k for k in keys if k is not None]
    assert keys[: len(present)] == present, "the deals without a value come last"
    descending = direction == "desc"
    if field == "status":  # the order a deal passes it: open, confirmed, invoiced, cancelled
        assert [_RANK[k] for k in present] == sorted((_RANK[k] for k in present), reverse=descending)
    elif is_plain_text_column(spec.column):
        assert present == text_sort_order(engine, present, descending=descending)
    else:
        assert present == sorted(present, reverse=descending)


def test_the_default_order_is_the_last_changed_first(client, deals):
    headers, rows = deals
    ids = _pages(client, headers)
    assert [rows[i].updated_at for i in ids] == sorted((r.updated_at for r in rows.values()), reverse=True)


# --- Filters ------------------------------------------------------------------------------------


@pytest.mark.parametrize("status", ["open", "confirmed", "invoiced", "cancelled"])
def test_the_status_filters_as_the_cell_reads_it(client, deals, status):
    headers, rows = deals
    expected = {i for i, row in rows.items() if _grid_status(row) == status}
    assert expected, status
    assert _filtered(client, headers, f"status:is:{status}") == expected
    assert _filtered(client, headers, f"status:isNot:{status}") == set(rows) - expected


def test_one_offen_finds_the_open_offer_and_the_pending_contract(client, deals):
    headers, rows = deals
    found = _filtered(client, headers, "status:is:open")
    assert sorted((rows[i].entity_type, rows[i].status) for i in found) == [("contract", "pending"), ("offer", "open")]


@pytest.mark.parametrize(
    ("predicate", "pick"),
    [
        ("number:equals:c-000001", lambda r: r.number == "C-000001"),
        ("entityType:is:contract", lambda r: r.entity_type == "contract"),
        ("entityType:isNot:contract", lambda r: r.entity_type == "offer"),
        ("contactLabel:contains:ärni", lambda r: r.contact_label == "Ärni, Paul"),
        ("vehicleLabel:contains:octavia", lambda r: r.vehicle_label == "Škoda Octavia Combi"),
        ("ownerLabel:equals:brunner eva", lambda r: (r.owner_label or "").lower() == "brunner eva"),
        ("ownerLabel:notEquals:Meier Beat", lambda r: r.owner_label != "Meier Beat"),
        ("grossPrice:atLeast:31900.00", lambda r: r.gross_price is not None and r.gross_price >= Decimal(31900)),
        ("grossPrice:between:27000,32000",
         lambda r: r.gross_price is not None and Decimal(27000) <= r.gross_price <= Decimal(32000)),
        ("margin:lessThan:0", lambda r: r.margin is not None and r.margin < 0),
        ("documentsCount:greaterThan:1", lambda r: r.documents_count > 1),
        ("stockItemLabel:equals:L-0007", lambda r: r.stock_item_label == "L-0007"),
        ("offerNumber:contains:O-26", lambda r: r.offer_number is not None),
        ("contractNumber:equals:C-000003", lambda r: r.contract_number == "C-000003"),
        ("vehicleChangedAt:inTheLastDays:7", lambda r: r.vehicle_changed_at is not None and r.status == "pending"),
        ("contractSignedAt:moreThanDaysAgo:30", lambda r: r.contract_signed_at is not None and r.status == "invoiced"),
        # «Today» is the session zone's day (Zurich), as the layer reads it, never UTC's: the two
        # differ for an hour every night (a run at 23:40 UTC failed with UTC's day).
        ("updatedAt:today", lambda r: _zone_day(r.updated_at) == today_in_session_zone()[0]),
        ("createdAt:before:2000-01-01", lambda r: False),
    ],
)
def test_a_filter_returns_exactly_the_matching_deals(client, deals, predicate, pick):
    headers, rows = deals
    assert _filtered(client, headers, predicate) == {i for i, r in rows.items() if pick(r)}, predicate


def test_every_field_takes_every_condition_its_type_allows(client, deals):
    headers, _rows = deals
    samples = {"text": "a", "number": "1", "money": "1.00", "date": "2026-01-01", "boolean": "true"}
    for spec in DEAL_COLUMNS:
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
            response = client.get(LIST, params={"filter": predicate}, headers=headers)
            assert response.status_code == 200, (predicate, response.text)


def test_a_filter_is_anded_with_the_chips_and_the_search(client, deals):
    headers, rows = deals
    contracts = {i for i, r in rows.items() if r.entity_type == "contract"}
    assert _filtered(client, headers, "status:is:open", entityType="contract") == {
        i for i in contracts if rows[i].status == "pending"}
    assert _filtered(client, headers, "grossPrice:atLeast:1", q="audi") == {
        i for i, r in rows.items() if r.vehicle_label == "Audi A4 Avant"}
    assert _filtered(client, headers, "entityType:is:offer", vehicleChanged="true") == {
        i for i, r in rows.items() if r.entity_type == "offer" and r.vehicle_changed_at is not None}
    assert _filtered(client, headers, "status:is:confirmed", unassigned="true") == set()


@pytest.mark.parametrize(
    ("params", "reason"),
    [
        ({"filter": "kontrollschild:equals:ZH 1"}, "unknown_field"),
        ({"filter": "contactLocality:contains:Bern"}, "unknown_field"),
        ({"filter": "number:is:C-000001"}, "operator_not_allowed"),
        ({"filter": "status:contains:off"}, "operator_not_allowed"),
        ({"filter": "status:is:pending"}, "invalid_filter_value"),
        ({"filter": "status:is:draft"}, "invalid_filter_value"),
        ({"filter": "grossPrice"}, "filter_malformed"),
        ({"sort": "kontrollschild:asc"}, "unknown_field"),
    ],
)
def test_anything_outside_the_registry_is_422(client, deals, params, reason):
    headers, _rows = deals
    response = client.get(LIST, params=params, headers=headers)
    assert response.status_code == 422, response.text
    assert response.json()["error"]["details"]["reason"] == reason


def test_a_cursor_from_another_sort_is_refused_not_a_500(client, deals):
    headers, _rows = deals
    first = client.get(LIST, params={"sort": "status:asc", "limit": 2}, headers=headers)
    cursor = first.json()["nextCursor"]
    assert cursor
    replay = client.get(LIST, params={"sort": "contactLabel:asc", "limit": 2, "cursor": cursor}, headers=headers)
    assert replay.status_code == 400, replay.text
