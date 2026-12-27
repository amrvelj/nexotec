"""KAN-740 (ADR-190): a list sorts a word column under the text sort collation (`app.core.sorting.
SortField`); an index behind such a sort is built under the same collation
(`app.core.text_collation.text_sort_index_key`), or it serves neither the ORDER BY nor the keyset
cursor's `>` and every page becomes a full sort. A code or an identifier (`IDENTIFIER_TEXT`) keeps
byte order and its plain index.

The sort columns are read from every list's own declaration — the `parse_sort` allow-lists (a
dict of column attributes), the list-query layer's `ColumnSpec` registries and the module-level
`SortField` lists — in every `app` module the application imports, so a new list is covered
without being named here."""

import sys
from typing import Any

from sqlalchemy import Table
from sqlalchemy.orm.attributes import InstrumentedAttribute

import app.main  # noqa: F401  imports every router, so every list's declaration
from app.core.list_query import ColumnSpec
from app.core.sorting import SortField
from app.core.text_collation import TextSortKey, is_identifier_text, is_plain_text_column

# A word a list sorts on that is no column of the list's own table: a read-only expression
# mapped on the model (`column_property`, or the query a read-only class is mapped to, KAN-914),
# read where the word lives. It has no index of its own
# to build under the collation — the sort runs over the Betrieb's rows — so each is named here
# with why that is acceptable. A new one fails until someone decides.
_VEHICLE_GRID_REASON = (
    "KAN-461 PR-3: {what}, worked out from {source} and never stored on the record; it sorts as a word under the "
    "collation. The cars the caller's dealer group knows are sorted (KAN-1339); no index serves it. At 200'000 "
    "records the worked-out columns take 760–2'560 ms p95, over the 250 ms budget — KAN-1112 decides the read model "
    "that indexes them"
)
_CONTACT_GRID_REASON = (
    "KAN-461 PR-2 (ADR-067): {what}, worked out from `{table}` and never stored on the contact; it sorts as a word "
    "under the collation, as its source column would. One group's contacts are sorted; no index serves it. At 50'000 "
    "contacts the worked-out columns hold 59 of the 60 cases over the 250 ms p95 budget (up to 1.7 s) — KAN-1086 "
    "decides the read model that indexes them"
)
_USER_GRID_REASON = (
    "KAN-461 PR-4b (U-10): {what}, worked out from `{table}` and never stored on the user; it sorts as a word under "
    "the collation, as the cell reads it. One business's people are sorted (about 100, 1'000 measured); no index "
    "serves it, and none is needed: at 1'000 people the worst p95 of all 191 cases is 31 ms "
    "(`scripts/measure_user_list_query_performance.py`)"
)
_STAFF_CHANGE_REASON = (
    "KAN-914: {what}, worked out by the query «Änderungen durch Nexotec» reads the audit log with, never stored on "
    "the audit row; one business's rows are sorted. No index serves it, and none is needed: with 200'000 audit rows "
    "of one business, 1'000 of them Nexotec's, a page takes 80–180 ms, under the 250 ms budget"
)
_DERIVED_WORD_SORTS: dict[tuple[str, str], str] = {
    ("app.platform.administration.services.staff_change_grid.STAFF_CHANGE_COLUMNS", "staff_name"): (
        _STAFF_CHANGE_REASON.format(what="the Nexotec employee's name")
    ),
    ("app.platform.administration.services.staff_change_grid.STAFF_CHANGE_COLUMNS", "stated_reason"): (
        _STAFF_CHANGE_REASON.format(what="the reason, where a person stated one")
    ),
    ("app.parts.services.article_grid.ARTICLE_COLUMNS", "article_group_name"): (
        "KAN-963: the article group's name, read from `parts_article_group` — never copied onto the article; "
        "one Betrieb's articles are sorted, the default sort (the number) has its index"
    ),
    ("app.parts.services.article_grid.ARTICLE_COLUMNS", "unit_name"): (
        "KAN-963: the unit's name, read from `parts_unit` — as the article group's"
    ),
    ("app.parts.services.article_grid.ARTICLE_COLUMNS", "replaced_by_number"): (
        "KAN-963 (decision 121): the successor's number, read from the successor's own row — never copied onto "
        "the old article; one Betrieb's articles are sorted. A read-only expression carries no `IDENTIFIER_TEXT`, "
        "so it sorts as a word, where the article's own number keeps byte order"
    ),
    ("app.contact.services.contact_grid.CONTACT_COLUMNS", "grid_phone_mobile"): _CONTACT_GRID_REASON.format(
        what="the usable mobile number (the flagged primary, else the oldest)", table="contact_phone"
    ),
    ("app.contact.services.contact_grid.CONTACT_COLUMNS", "grid_phone_landline"): _CONTACT_GRID_REASON.format(
        what="the usable landline number", table="contact_phone"
    ),
    ("app.contact.services.contact_grid.CONTACT_COLUMNS", "grid_phone_work"): _CONTACT_GRID_REASON.format(
        what="the usable work number", table="contact_phone"
    ),
    ("app.contact.services.contact_grid.CONTACT_COLUMNS", "grid_email"): _CONTACT_GRID_REASON.format(
        what="the personal e-mail address, else the work one", table="contact_email"
    ),
    ("app.contact.services.contact_grid.CONTACT_COLUMNS", "grid_email_secondary"): _CONTACT_GRID_REASON.format(
        what="the work e-mail address beside a personal one", table="contact_email"
    ),
    ("app.contact.services.contact_grid.CONTACT_COLUMNS", "grid_address_street"): _CONTACT_GRID_REASON.format(
        what="the domicile address's street", table="contact_address"
    ),
    ("app.contact.services.contact_grid.CONTACT_COLUMNS", "grid_address_house_number"): _CONTACT_GRID_REASON.format(
        what="the domicile address's house number", table="contact_address"
    ),
    ("app.contact.services.contact_grid.CONTACT_COLUMNS", "grid_address_line2"): _CONTACT_GRID_REASON.format(
        what="the domicile address's second line", table="contact_address"
    ),
    ("app.contact.services.contact_grid.CONTACT_COLUMNS", "grid_address_postal_code"): _CONTACT_GRID_REASON.format(
        what="the domicile address's postal code", table="contact_address"
    ),
    ("app.contact.services.contact_grid.CONTACT_COLUMNS", "grid_address_locality"): _CONTACT_GRID_REASON.format(
        what="the domicile address's locality", table="contact_address"
    ),
    ("app.contact.services.contact_grid.CONTACT_COLUMNS", "grid_address_canton"): _CONTACT_GRID_REASON.format(
        what="the domicile address's canton", table="contact_address"
    ),
    ("app.contact.services.contact_grid.CONTACT_COLUMNS", "grid_address_country"): _CONTACT_GRID_REASON.format(
        what="the domicile address's country", table="contact_address"
    ),
    ("app.contact.services.contact_grid.CONTACT_COLUMNS", "grid_phone"): _CONTACT_GRID_REASON.format(
        what="«Telefon» (KAN-1206): the usable mobile number, else the landline, else the work one", table="contact_phone"
    ),
    ("app.contact.services.contact_grid.CONTACT_COLUMNS", "grid_reach"): _CONTACT_GRID_REASON.format(
        what="«Kontakt»: the mobile number, else the e-mail address", table="contact_phone` / `contact_email"
    ),
    ("app.contact.services.contact_grid.CONTACT_COLUMNS", "grid_tags_sort"): _CONTACT_GRID_REASON.format(
        what="the first tag in collation order", table="contact_tag"
    ),
    ("app.contact.services.contact_grid.CONTACT_COLUMNS", "grid_roles_sort"): _CONTACT_GRID_REASON.format(
        what="the first open role's code", table="contact_role"
    ),
    ("app.contact.services.contact_grid.CONTACT_COLUMNS", "grid_contact_groups_sort"): _CONTACT_GRID_REASON.format(
        what="the first contact-group code", table="contact_group_assignment"
    ),
    ("app.vehicle.services.vehicle_grid.VEHICLE_COLUMNS", "grid_make"): _VEHICLE_GRID_REASON.format(
        what="the catalogue match's brand name", source="`vehicle_brand`"
    ),
    ("app.vehicle.services.vehicle_grid.VEHICLE_COLUMNS", "grid_model"): _VEHICLE_GRID_REASON.format(
        what="the catalogue match's model group name", source="`vehicle_model_group`"
    ),
    ("app.vehicle.services.vehicle_grid.VEHICLE_COLUMNS", "grid_variant"): _VEHICLE_GRID_REASON.format(
        what="the catalogue match's variant name", source="`vehicle_model_variant`"
    ),
    ("app.vehicle.services.vehicle_grid.VEHICLE_COLUMNS", "grid_ausstattung_codes_sort"): _VEHICLE_GRID_REASON.format(
        what="the first equipment code in collation order", source="the JSON list `vehicle_mdm.ausstattung_codes`"
    ),
    ("app.vehicle.services.vehicle_grid.VEHICLE_COLUMNS", "grid_extras_sort"): _VEHICLE_GRID_REASON.format(
        what="the first extra in collation order", source="the JSON list `vehicle_mdm.extras`"
    ),
    ("app.vehicle.services.vehicle_grid.VEHICLE_COLUMNS", "grid_eigenschaften_sort"): _VEHICLE_GRID_REASON.format(
        what="the first Eigenschaft in collation order", source="the JSON list `vehicle_mdm.eigenschaften`"
    ),
    ("app.vehicle.services.vehicle_grid.VEHICLE_COLUMNS", "grid_provider_ausstattung_sort"): _VEHICLE_GRID_REASON.format(
        what="the provider's equipment texts, the first of all languages in collation order", source="the JSON object `vehicle_mdm.provider_ausstattung` (one text per language)"
    ),
    ("app.platform.identity.services.user_grid.USER_COLUMNS", "grid_primary_location"): _USER_GRID_REASON.format(
        what="the primary site's name", table="location"
    ),
    ("app.platform.identity.services.user_grid.USER_COLUMNS", "grid_additional_locations_sort"): _USER_GRID_REASON.format(
        what="the first further site's name", table="location"
    ),
    ("app.platform.identity.services.user_grid.USER_COLUMNS", "grid_line_manager"): _USER_GRID_REASON.format(
        what="the line manager's name", table="user"
    ),
    ("app.platform.identity.services.user_grid.USER_COLUMNS", "grid_created_by"): _USER_GRID_REASON.format(
        what="the creator's name", table="user"
    ),
    ("app.platform.identity.services.user_grid.USER_COLUMNS", "grid_updated_by"): _USER_GRID_REASON.format(
        what="the last editor's name", table="user"
    ),
    ("app.platform.identity.services.user_grid.USER_COLUMNS", "grid_other_dealerships"): _USER_GRID_REASON.format(
        what="the first sister business's name the reader may see", table="dealership"
    ),
    ("app.valuation.services.valuation_grid.VALUATION_COLUMNS", "grid_vehicle"): (
        "KAN-461 PR-4a: «Fahrzeug» — make, model and trim, else the VIN — an expression over the valuation's own "
        "columns, the label the list always showed. One business's valuations are sorted; within the 250 ms p95 "
        "budget at 50'000 valuations (worst p95 138.5 ms). An expression index could serve it if one is needed"
    ),
    ("app.contact.services.contact_grid.CONTACT_COLUMNS", "grid_name_sort"): (
        "KAN-461 PR-2: «Name» — the company, else last name then first name — an expression over the contact's own "
        "columns, the order the list had when it sorted by `lastName`. One group's contacts are sorted; within the "
        "250 ms p95 budget at 50'000 contacts. An expression index could serve it if a larger group needs one"
    ),
}


def _scan() -> tuple[dict[tuple[str, str], str], set[tuple[str, str]]]:
    """(table, column) -> where it is declared, for every word column a list sorts on; and the
    (where, attribute) of every word sort that is no table column."""

    found: dict[tuple[str, str], str] = {}
    derived: set[tuple[str, str]] = set()

    def add(column: Any, where: str) -> None:
        attribute = getattr(column, "attribute", column)  # a SortField's column is wrapped
        if isinstance(attribute, InstrumentedAttribute) and is_plain_text_column(attribute):
            table_column = attribute.property.columns[0]
            if not isinstance(getattr(table_column, "table", None), Table):
                derived.add((where, attribute.key))
                return
            found.setdefault((table_column.table.name, table_column.name), where)

    for module_name, module in list(sys.modules.items()):
        if not module_name.startswith("app.") or module_name.startswith("app.core."):
            continue
        for name, value in vars(module).items():
            where = f"{module_name}.{name}"
            if isinstance(value, dict):
                for column in value.values():
                    add(column, where)
            elif isinstance(value, (list, tuple)):
                for item in value:
                    if isinstance(item, ColumnSpec) and item.sortable:
                        add(item.sort_column if item.sort_column is not None else item.column, where)
                    elif isinstance(item, SortField):
                        add(item.column, where)
    return found, derived


def _sort_columns() -> dict[tuple[str, str], str]:
    return _scan()[0]


def test_a_word_sort_that_is_no_column_of_its_table_is_named_with_its_reason():
    derived = _scan()[1]
    assert derived == set(_DERIVED_WORD_SORTS), (
        "A list sorts on a word that is no column of its own table: no index can serve it. Name it in "
        "`_DERIVED_WORD_SORTS` with why that is acceptable, or sort on a column."
    )
    assert all(reason.strip() for reason in _DERIVED_WORD_SORTS.values())


def test_the_scan_finds_the_lists_it_guards():
    columns = _sort_columns()
    for expected in (("contact", "last_name"), ("contact", "company_name"), ("sales_deal", "owner_label"), ("stock_item", "vehicle_label")):
        assert expected in columns, expected


def test_every_index_behind_a_word_sort_is_built_under_the_collation():
    from app.db import Base

    offending = []
    for (table_name, column_name), where in sorted(_sort_columns().items()):
        table = Base.metadata.tables[table_name]
        column = table.c[column_name]
        for index in table.indexes:
            plain = [e for e in index.expressions if e is column]
            if plain:
                offending.append(f"{index.name} on {table_name}.{column_name} (sorted by {where})")
        if column.index:
            offending.append(f"index=True on {table_name}.{column_name} (sorted by {where})")
    assert not offending, (
        "An index behind a word sort must be built under the text sort collation "
        "(`text_sort_index_key`, KAN-740) — or the column is a code (`IDENTIFIER_TEXT`):\n" + "\n".join(offending)
    )


def test_an_identifier_column_has_no_collated_index():
    """The other direction: a code keeps byte order, and so does its index (its exact lookups)."""

    from app.db import Base

    offending = [
        f"{index.name} on {table.name}"
        for table in Base.metadata.tables.values()
        for index in table.indexes
        for expression in index.expressions
        if isinstance(expression, TextSortKey) and is_identifier_text(expression.column)
    ]
    assert not offending, offending
