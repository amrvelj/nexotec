"""KAN-963: the articles list (slice 2, T2) — the search of decision 141 (check 101), the
chips, and the grid standard: every persisted column of the article is a grid column or
excluded with its reason (ADR-060), each column sorts and filters, the list comes in pages."""

import uuid

import pytest
from sqlalchemy import inspect

from app.parts.models.article import Article, fold_search
from app.parts.schemas.article import PartsArticleSummary
from app.parts.services import article_search
from app.parts.services.article_grid import ARTICLE_COLUMNS, ARTICLE_EXCLUDED_COLUMNS, CHIPS, ROW_MARKS
from tests import parts_support as p
from tests.parts import article_support as a
from tests.stock_support import supplier_contact
from tests.text_sort_support import text_sort_order


@pytest.fixture()
def shop(client, db_session) -> a.Shop:
    return a.make_shop(client, db_session)


@pytest.fixture()
def shelf(client, db_session, shop) -> a.Shop:
    """Four articles: two of «Bremsen», two of «Filter»; one with a supplier's number."""

    keller = str(supplier_contact(db_session, tenant_id=shop.dealership_id, name="Teile Keller AG", business=True))
    db_session.commit()
    filters = a.group(client, shop.dealership_id, shop.boss, "Filter und Öle")
    a.create(client, shop, "BB-V-1182", "Bremsbeläge vorne (Satz)", manufacturer="Bosch", manufacturerNumber="0 986.494-104")
    a.create(client, shop, "BS-V-3340", "Bremsscheibe vorne", supplierNumbers=[{"supplierContactId": keller, "number": "KE 77.120-B"}])
    a.create(client, shop, "FI-OEL-2241", "Ölfilter", articleGroupId=filters)
    a.create(client, shop, "KUE-5W30", "Kühlerschlauch für Motoröl 5W-30", articleGroupId=filters, unitId=shop.litre)
    return shop


# --- the search (decision 141; check 101) -----------------------------------------------------


@pytest.mark.parametrize(
    ("q", "numbers"),
    [
        # Our number, the name, the manufacturer's number, a supplier's number.
        ("BB-V-1182", ["BB-V-1182"]),
        ("Bremsscheibe", ["BS-V-3340"]),
        ("0986494104", ["BB-V-1182"]),
        ("KE 77.120-B", ["BS-V-3340"]),
        # Case, spaces, dots and dashes are ignored.
        ("bbv1182", ["BB-V-1182"]),
        # A space typed splits the query: each piece must be found, wherever.
        ("bb v 11 82", ["BB-V-1182"]),
        ("0.986.494.104", ["BB-V-1182"]),
        ("ke77120b", ["BS-V-3340"]),
        ("5w30", ["KUE-5W30"]),
        ("5W 30", ["KUE-5W30"]),
        # «ue» finds «ü», «oe» finds «ö», and the umlaut itself still does.
        ("kuehler", ["KUE-5W30"]),
        ("Kühler", ["KUE-5W30"]),
        ("oelfilter", ["FI-OEL-2241"]),
        ("ÖLFILTER", ["FI-OEL-2241"]),
        ("bremsbelaege", ["BB-V-1182"]),
        # Words in any order; every word must be found.
        ("vorne brems", ["BB-V-1182", "BS-V-3340"]),
        ("vorne satz", ["BB-V-1182"]),
        ("motoroel kuehler 5w", ["KUE-5W30"]),
        ("vorne oelfilter", []),
        # A part of a field.
        ("3340", ["BS-V-3340"]),
        # The article group (section 3.1, «A stock article»).
        ("filter und", ["FI-OEL-2241", "KUE-5W30"]),
        ("oele", ["FI-OEL-2241", "KUE-5W30"]),
        ("bremsen", ["BB-V-1182", "BS-V-3340"]),
        # Nothing typed, or only what the search ignores, narrows nothing.
        ("", ["BB-V-1182", "BS-V-3340", "FI-OEL-2241", "KUE-5W30"]),
        (" . - ", ["BB-V-1182", "BS-V-3340", "FI-OEL-2241", "KUE-5W30"]),
        # A wildcard typed is a letter.
        ("%", []),
        ("b_v", []),
        ("gibtesnicht", []),
    ],
)
def test_an_article_is_found_as_decision_141_says(client, shelf, q, numbers):
    assert a.found(client, shelf, q) == numbers


def test_the_manufacturers_name_is_no_part_of_the_search(client, shelf):
    """Decision 141 lists what the search covers; the manufacturer is a column to filter on."""

    assert a.found(client, shelf, "bosch") == []
    assert a.found(client, shelf, filter="manufacturer:contains:bosch") == ["BB-V-1182"]


def test_the_article_of_a_number_is_read_by_it_beside_the_many_that_hold_it(client, shelf):
    """KAN-1332: ⌘K shows five articles, so the one whose number was typed is asked for by it."""

    for number in ("FI-1", "0-FI-1", "FI-10"):
        a.create(client, shelf, number, "Innenraumfilter")
    assert a.found(client, shelf, "fi-1", limit=1) == ["0-FI-1"]
    assert a.found(client, shelf, filter="number:equals:fi-1", limit=1) == ["FI-1"]


def test_the_search_follows_the_article_and_its_numbers(client, db_session, shelf):
    keller = str(supplier_contact(db_session, tenant_id=shelf.dealership_id, name="Zweite AG", business=True))
    db_session.commit()
    article = client.get(shelf.url, params={"q": "bbv1182"}, headers=shelf.boss).json()["items"][0]
    article = client.get(f"{shelf.url}/{article['id']}", headers=shelf.boss).json()

    a.change(
        client,
        shelf,
        article,
        {
            "number": "BB-V-2000",
            "name": "Klötze",
            "manufacturerNumber": "ZZ-9",
            "supplierNumbers": [{"supplierContactId": keller, "number": "Q.55"}],
        },
    )

    for gone in ("bbv1182", "bremsbelaege", "0986494104"):
        assert a.found(client, shelf, gone) == []
    for here in ("bbv2000", "kloetze", "zz9", "q55"):
        assert a.found(client, shelf, here) == ["BB-V-2000"]


def test_a_renamed_group_is_found_by_its_new_name_at_once(client, shelf):
    groups = client.get(f"{p.base(shelf.dealership_id)}/article-groups", headers=shelf.boss).json()["items"]
    brakes = next(group for group in groups if group["name"] == "Bremsen")

    renamed = client.patch(
        f"{p.base(shelf.dealership_id)}/article-groups/{brakes['id']}",
        json={"name": "Bremsanlage"},
        headers={**shelf.boss, "If-Match": str(brakes["version"])},
    )

    assert renamed.status_code == 200, renamed.text
    assert a.found(client, shelf, "bremsanlage") == ["BB-V-1182", "BS-V-3340"]
    assert a.found(client, shelf, "bremsen") == []


def test_the_search_is_the_betriebs_own(client, db_session, shelf):
    other = a.make_shop(client, db_session, p.betrieb(client, db_session))
    a.create(client, other, "BB-V-9999", "Bremsbeläge")

    assert a.found(client, other, "brems") == ["BB-V-9999"]
    assert a.found(client, shelf, "9999") == []


def test_a_long_query_is_cut_to_its_first_words(client, shelf):
    words = " ".join(["vorne"] * article_search.WORD_LIMIT + ["gibtesnicht"])

    assert a.found(client, shelf, words) == ["BB-V-1182", "BS-V-3340"]


@pytest.mark.parametrize(
    ("typed", "folded"),
    [("Ölfilter", "oelfilter"), ("5W-30", "5w30"), ("Démarreur à froid", "demarreurafroid"), ("STRASSE", "strasse"), ("Straße", "strasse"), ("0.986–494", "0986494")],
)
def test_a_text_is_folded_to_one_word(typed, folded):
    assert fold_search(typed) == folded


# --- the chips --------------------------------------------------------------------------------


def test_the_chips_narrow_the_list_and_all_is_no_chip(client, shelf):
    assert CHIPS == ("without_stock", "unchecked", "inactive", "list_price_old")
    assert len(a.found(client, shelf, chip="without_stock")) == 4
    assert a.found(client, shelf, chip="unchecked") == []
    assert a.found(client, shelf, chip="inactive") == []
    # A chip and the search together.
    assert a.found(client, shelf, "brems", chip="without_stock") == ["BB-V-1182", "BS-V-3340"]

    refusal = client.get(shelf.url, params={"chip": "under_minimum"}, headers=shelf.boss)
    assert (refusal.status_code, refusal.json()["error"]["details"]) == (400, {"chips": list(CHIPS)})


# --- the grid standard ------------------------------------------------------------------------


def test_every_persisted_article_column_is_a_grid_column_or_excluded_with_a_reason():
    persisted = {column.key for column in inspect(Article).columns if column.table is not None and column.table.name == "parts_article"}
    registered = {spec.column.key for spec in ARTICLE_COLUMNS if getattr(spec.column, "key", None) in persisted}
    excluded = set(ARTICLE_EXCLUDED_COLUMNS)

    assert registered & excluded == set()
    assert persisted - registered - excluded == set(), "decide: a grid column, or excluded with its reason"
    assert excluded - persisted == set(), "an exclusion names no column of the article"
    assert all(reason.strip() for reason in ARTICLE_EXCLUDED_COLUMNS.values())


def test_every_grid_column_is_a_field_of_the_list_row():
    row_fields = {field.alias or name for name, field in PartsArticleSummary.model_fields.items()}

    assert {spec.api_name for spec in ARTICLE_COLUMNS} <= row_fields


def test_the_grid_schema_names_the_columns_their_types_and_what_shows_by_default(client, shelf):
    fields = {f["field"]: f for f in client.get(f"{shelf.url}/grid-schema", headers=shelf.boss).json()["fields"]}

    assert list(fields) == [spec.api_name for spec in ARTICLE_COLUMNS]
    assert [name for name, field in fields.items() if field["defaultVisible"]] == ["number", "name", "articleGroupName", "kind"]
    assert {name: field["type"] for name, field in fields.items()} == {
        "number": "text", "name": "text", "articleGroupName": "text", "kind": "enum", "unitName": "text",
        "manufacturer": "text", "manufacturerNumber": "text", "isActive": "boolean", "isUnchecked": "boolean",
        "inHouse": "boolean", "purchaseUnitName": "text", "purchaseUnitContent": "number", "replacedByNumber": "text", "createdAt": "datetime",
        "updatedAt": "datetime",
    }
    assert all(field["sortable"] for field in fields.values())
    assert [option["value"] for option in fields["kind"]["options"]] == ["without_stock", "stock"]


def test_the_list_sorts_by_number_unless_told_and_by_every_column(client, db_session, shelf):
    assert a.found(client, shelf) == ["BB-V-1182", "BS-V-3340", "FI-OEL-2241", "KUE-5W30"]
    assert a.found(client, shelf, sort="number:desc") == ["KUE-5W30", "FI-OEL-2241", "BS-V-3340", "BB-V-1182"]
    names = ["Bremsbeläge vorne (Satz)", "Bremsscheibe vorne", "Kühlerschlauch für Motoröl 5W-30", "Ölfilter"]
    by_name = [item["name"] for item in client.get(shelf.url, params={"sort": "name:asc"}, headers=shelf.boss).json()["items"]]
    assert by_name == text_sort_order(db_session, names)
    # The group and the unit sort by their names, read where they live.
    assert a.found(client, shelf, sort="articleGroupName:desc,number:asc") == ["FI-OEL-2241", "KUE-5W30", "BB-V-1182", "BS-V-3340"]
    # «l» and «Stk» in the order the database's collation gives them (bytes on the SQLite lane).
    first_unit = text_sort_order(db_session, ["Stk", "l"])[0]
    assert a.found(client, shelf, sort="unitName:asc,number:desc")[0] == {"l": "KUE-5W30", "Stk": "FI-OEL-2241"}[first_unit]
    for spec in ARTICLE_COLUMNS:
        assert len(a.found(client, shelf, sort=f"{spec.api_name}:desc")) == 4, spec.api_name


def test_the_list_filters_on_its_columns(client, shelf):
    one = client.get(f"{shelf.url}", params={"q": "kuehler"}, headers=shelf.boss).json()["items"][0]
    a.change(client, shelf, {"id": one["id"], "version": 1}, {"isActive": False, "inHouse": True})

    assert a.found(client, shelf, filter="isActive:is:false") == ["KUE-5W30"]
    assert a.found(client, shelf, filter="inHouse:is:true") == ["KUE-5W30"]
    assert a.found(client, shelf, chip="inactive") == ["KUE-5W30"]
    assert a.found(client, shelf, filter="articleGroupName:contains:filter") == ["FI-OEL-2241", "KUE-5W30"]
    assert a.found(client, shelf, filter="unitName:equals:l") == ["KUE-5W30"]
    assert a.found(client, shelf, filter="kind:is:stock") == []
    assert a.found(client, shelf, filter=["kind:is:without_stock", "name:contains:brems"]) == ["BB-V-1182", "BS-V-3340"]
    refusal = client.get(shelf.url, params={"filter": "searchText:contains:x"}, headers=shelf.boss)
    assert (refusal.status_code, refusal.json()["error"]["details"]["reason"]) == (422, "unknown_field")


def test_the_list_comes_in_pages_and_counts(client, shelf):
    first = client.get(shelf.url, params={"limit": 3}, headers=shelf.boss).json()
    assert [item["number"] for item in first["items"]] == ["BB-V-1182", "BS-V-3340", "FI-OEL-2241"]
    assert (first["total"], first["totalIsEstimate"]) == (4, False)

    second = client.get(shelf.url, params={"limit": 3, "cursor": first["nextCursor"]}, headers=shelf.boss).json()
    assert ([item["number"] for item in second["items"]], second["nextCursor"]) == (["KUE-5W30"], None)
    # A chip's count is the total of its own list.
    assert client.get(shelf.url, params={"chip": "inactive", "limit": 1}, headers=shelf.boss).json()["total"] == 0
    assert client.get(shelf.url, params={"limit": 0}, headers=shelf.boss).status_code == 422
    assert client.get(shelf.url, params={"cursor": "nobody-issued-this"}, headers=shelf.boss).status_code in (400, 422)


def test_a_row_carries_the_fields_of_the_grid_and_no_more_than_the_list_needs(client, shelf):
    row = client.get(shelf.url, params={"q": "bbv1182"}, headers=shelf.boss).json()["items"][0]

    # The marks are no columns: each has its chip instead.
    assert set(row) == {spec.api_name for spec in ARTICLE_COLUMNS} | {"id"} | set(ROW_MARKS)
    assert set(ROW_MARKS.values()) <= set(CHIPS)
    assert uuid.UUID(row["id"])
    assert (row["articleGroupName"], row["unitName"], row["kind"]) == ("Bremsen", "Stk", "without_stock")
