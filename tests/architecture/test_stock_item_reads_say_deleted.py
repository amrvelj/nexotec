"""ADR-NEW-926 (KAN-926): a deleted stock car stays as a row (`stock_item.deleted_at`), so every read
of `StockItem` says itself whether it means to see one.

No session-wide filter hides the row: a filter would also hide it from the consumer that looks a car
up by its contract to recognise a redelivered `sales.contract.confirmed`, and it does not reach a Core
statement on the table or an object already loaded. So the rule is made of two halves, both here:

- a statement that reads `StockItem` carries `not_deleted(...)` in that same statement, or
- its function stands in `_SEES_DELETED` or `_NEVER_MEETS_DELETED` below with the reason, and with how
  many such statements it holds: one more read in a listed function is a new decision.

`_NEVER_MEETS_DELETED` rests on the CHECK `ck_stock_item_deleted_is_a_free_pipeline_car`: a deleted row
holds no vehicle record, no reservation, no purchase, was never in stock and never left it, so a read
keyed on one of those cannot return it (`tests/inventory/test_kan926_deleted_stock_item_migration.py` proves the CHECK).

Raw SQL that reads the table is refused outright: this check cannot judge a string."""

import ast
import pathlib
import re
from collections import Counter
from collections.abc import Iterator

ROOT = pathlib.Path(__file__).resolve().parents[2]
MODEL = "StockItem"
PREDICATE = "not_deleted"

# A statement holding one of these calls and the model builds a query on it.
_QUERY_CALLS = {
    "select", "update", "delete", "insert", "exists", "aliased", "query", "select_from", "join", "outerjoin",
    "with_only_columns", "scalar_subquery", "table_of", "ReferenceCheck", "StateCheck", "RowsCheck",
}  # fmt: skip

_RAW_SQL = re.compile(r"\b(?:FROM|JOIN|UPDATE|INTO)\s+(?:ONLY\s+)?\"?(?:public\.)?\"?stock_item\"?(?![\w])", re.IGNORECASE)

# «path::function» -> (how many reads without the predicate, why a deleted car belongs in them).
_SEES_DELETED: dict[str, tuple[int, str]] = {
    "app/inventory/reconciliation.py::<module>": (2, "the reference checks and the actor columns: what a deleted row names must still exist"),
    "app/inventory/reconciliation.py::_draft_of_another_betrieb": (1, "the draft row's own Betrieb, whatever became of the car"),
    "app/inventory/reconciliation.py::_names_an_untaken_configuration": (1, "the row still names its configuration, so Vehicle must not purge it"),
    "app/inventory/reconciliation.py::_order_names_a_merged_contact": (1, "the merge moves a deleted row's order contact too (`repoint_merged_supplier`)"),
    "app/inventory/services/configuration_reference.py::referenced_configuration_ids": (1, "Vehicle never purges a configuration a row names"),
    "app/inventory/services/data_export.py::InventoryExporter.exported_tables": (1, "the export is the Betrieb's whole record"),
    "app/inventory/services/location_labels.py::oldest_location_label_age_seconds": (1, "the gauge counts what the refresh below restamps"),
    "app/inventory/services/location_labels.py::refresh_location_labels": (2, "the copy on the row stays right; it costs nothing"),
    "app/inventory/services/pipeline.py::_create_pipeline_item_idempotent": (2, "a confirmation delivered again finds the deleted car and takes none in anew"),
    "app/inventory/services/pipeline.py::_item_for_ref": (1, "as `_create_pipeline_item_idempotent`: the car was already taken in"),
    "app/inventory/services/reconciliation_targets.py::stock_item_exists": (1, "another context's reference to a deleted car is no orphan"),
    "app/inventory/services/reconciliation_targets.py::stock_item_reference_check": (1, "as `stock_item_exists`"),
    "app/inventory/services/reconciliation_targets.py::stock_item_was_deleted": (1, "asks for exactly the deleted car: Sales' check for a missed notice"),
    "app/inventory/services/reservation.py::reserve_for_contract": (1, "answers Sales 409 `vehicle_removed_from_stock` instead of a bare 404"),
    "app/inventory/services/reservation_backfill.py::_backfill_live": (1, "reports the deleted car (`STOCK_ITEM_DELETED`) and never reserves it"),
    "app/inventory/services/reservation_backfill.py::_read_phase": (1, "as `_backfill_live`, which judges the row again under its lock"),
    "app/inventory/services/stock_item.py::get_stock_numbers": (1, "the number an old deal shows is still the car's"),
    "app/inventory/services/stock_item_deletion.py::stock_item_deleted_at": (1, "asks for exactly the deleted car: a deal reopened or copied on it"),
    "app/inventory/services/supplier_labels.py::_refresh": (3, "a contact's name on the row stays right while the row is kept (personal data)"),
    "app/inventory/services/supplier_labels.py::oldest_supplier_label_age_seconds": (1, "the gauge counts what `_refresh` restamps"),
    "app/inventory/services/supplier_labels.py::repoint_merged_supplier": (1, "a merged contact is left on no row"),
    "scripts/backfill_trade_in_seller_on_stock_items.py::_backfill": (2, "who traded the car in is the row's own record; nothing is published"),
}

# «path::function» -> (how many reads without the predicate, which fact of the car keeps a deleted one out).
_NEVER_MEETS_DELETED: dict[str, tuple[int, str]] = {
    "app/inventory/reconciliation.py::_draft_on_a_bought_car": (1, "bought or out of stock"),
    "app/inventory/reconciliation.py::_names_a_merged_vehicle": (1, "names a vehicle record"),
    "app/inventory/reconciliation.py::_two_live_items_name_one_record": (2, "names a vehicle record, on both sides"),
    "app/inventory/reconciliation.py::_vin_differs_from_its_configuration": (1, "names a vehicle record"),
    "app/inventory/reconciliation.py::_vin_differs_from_its_vehicle": (1, "names a vehicle record"),
    "app/inventory/services/ageing_alert.py::state_crossed_thresholds": (2, "`in_stock_at` set; the stamp writes the rows read"),
    "app/inventory/services/configuration_label.py::refresh_configuration_labels": (1, "the stamp writes the rows the statement above it read"),
    "app/inventory/services/group_listing.py::get_stock_items_for_vehicles": (1, "by vehicle record"),
    "app/inventory/services/group_listing.py::list_group_stock_items": (1, "pages the statement built with `not_deleted()` above it"),
    "app/inventory/services/listing_withdrawal.py::withdraw_live_listings": (1, "published: a listed car cannot be deleted, nor a deleted one listed"),
    "app/inventory/services/margin.py::grid_margin_expression": (1, "the row's own ledger lines, inside a statement that chose the row"),
    "app/inventory/services/marketplace_transmission.py::assemble_and_transmit": (1, "published, as `withdraw_live_listings`"),
    "app/inventory/services/reconciliation_targets.py::held_stock_item_check": (1, "names a vehicle record"),
    "app/inventory/services/reconciliation_targets.py::purchased_stock_item_check": (1, "bought (`is_invoiceable`)"),
    "app/inventory/services/reconciliation_targets.py::stock_item_cost_known": (1, "bought (`purchase_price`)"),
    "app/inventory/services/reconciliation_targets.py::stock_item_differs_from_holding": (1, "named by a holding, which only a car with a vehicle record has"),
    "app/inventory/services/reconciliation_targets.py::stock_item_reservation_exists": (1, "by its reservation"),
    "app/inventory/services/reconciliation_targets.py::stock_item_vehicle_check": (1, "names a vehicle record"),
    "app/inventory/services/reservation.py::_release": (1, "by its reservation"),
    "app/inventory/services/reservation.py::record_contract_cancelled": (1, "reserved"),
    "app/inventory/services/reservation_backfill.py::_backfill_cancelled": (1, "reserved"),
    "app/inventory/services/reservation_sweep.py::_list_reservations": (1, "reserved"),
    "app/inventory/services/reservation_sweep.py::_release_one": (1, "by its reservation"),
    "app/inventory/services/stock_grid.py::read_stock_plates": (1, "names a vehicle record"),
    "app/inventory/services/stock_item.py::_item_in_stock_with_vehicle": (1, "by vehicle record"),
    "app/inventory/services/stock_item.py::is_stock_item_purchased": (1, "asks whether it is bought: a deleted car answers no, as an unknown one"),
    "app/inventory/services/stock_list.py::_joined_facts": (1, "joins onto the statement `_listed` built with `not_deleted()`"),
    "app/inventory/services/stock_list.py::list_stock_items": (2, "pages the statement `_listed` built"),
    "app/inventory/services/stock_list.py::stock_figures": (4, "counts the statement `_listed` built"),
    "app/inventory/services/vehicle_link.py::list_held_vehicle_records": (1, "names a vehicle record"),
    "app/inventory/services/vehicle_link.py::list_promoted_stock_items": (1, "names a vehicle record"),
    "app/inventory/services/vehicle_link.py::vehicles_named_by_stock_items": (1, "names a vehicle record"),
    "app/inventory/services/vehicle_merge.py::_chassis_record_held_live": (1, "by vehicle record"),
    "app/inventory/services/vehicle_merge.py::move_stock_items_on_vehicle_merge": (1, "by vehicle record"),
    "app/inventory/services/vehicle_merge.py::repair_items_left_on_merged_records": (2, "by vehicle record"),
    "app/inventory/services/website_listing.py::withdraw_all": (1, "on the website, as `withdraw_live_listings`"),
}


def _own_expressions(stmt: ast.stmt) -> Iterator[ast.AST]:
    """The statement's own nodes: not the statements nested in it, no annotation, no `def` header."""

    if isinstance(stmt, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef | ast.Import | ast.ImportFrom):
        return
    skipped = getattr(stmt, "annotation", None)
    queue: list[ast.AST] = [
        child for child in ast.iter_child_nodes(stmt) if child is not skipped and not isinstance(child, ast.stmt)
    ]
    while queue:
        node = queue.pop()
        yield node
        queue.extend(child for child in ast.iter_child_nodes(node) if not isinstance(child, ast.stmt))


def _called(node: ast.AST) -> str | None:
    if not isinstance(node, ast.Call):
        return None
    func = node.func
    return func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else None


def _is_model(node: ast.AST, names: set[str]) -> bool:
    return (isinstance(node, ast.Name) and node.id in names) or (isinstance(node, ast.Attribute) and node.attr == MODEL)


def _reads_unscoped(stmt: ast.stmt, names: set[str]) -> bool:
    nodes = list(_own_expressions(stmt))
    mentioned = [node for node in nodes if _is_model(node, names)]
    if not mentioned:
        return False
    # `StockItem.vin` is a column and `StockItem(...)` a new car; the class handed on as a value
    # (`db.get(StockItem, …)`, `model=StockItem`, a tuple of models, `StockItem.__table__`) is a read.
    columns = {
        id(node.value) for node in nodes if isinstance(node, ast.Attribute) and node.attr not in ("__table__", MODEL)
    }
    constructed = {id(node.func) for node in nodes if isinstance(node, ast.Call)}
    handed_on = any(id(node) not in columns and id(node) not in constructed for node in mentioned)
    calls = {_called(node) for node in nodes}
    return PREDICATE not in calls and (handed_on or bool(calls & _QUERY_CALLS))


def _functions(tree: ast.Module) -> Iterator[tuple[str, ast.stmt]]:
    """Every statement with the dotted name of the function or class it stands in."""

    def walk(body: list[ast.stmt], scope: str) -> Iterator[tuple[str, ast.stmt]]:
        for stmt in body:
            yield scope or "<module>", stmt
            inner = scope
            if isinstance(stmt, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                inner = f"{scope}.{stmt.name}" if scope else stmt.name
            nested: list[ast.stmt] = []
            for _, value in ast.iter_fields(stmt):
                for item in value if isinstance(value, list) else [value]:
                    if isinstance(item, ast.stmt):
                        nested.append(item)
                    elif isinstance(item, ast.excepthandler | ast.match_case):
                        nested.extend(item.body)
            yield from walk(nested, inner)

    yield from walk(tree.body, "")


def _names_of_the_model(tree: ast.Module) -> set[str]:
    names = {MODEL}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            names |= {alias.asname for alias in node.names if alias.name == MODEL and alias.asname}
    return names


def _docstrings(tree: ast.Module) -> set[int]:
    return {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef)
        and node.body
        and isinstance(node.body[0], ast.Expr)
    }


def unscoped_reads(source: str) -> Counter[str]:
    tree = ast.parse(source)
    names = _names_of_the_model(tree)
    return Counter(scope for scope, stmt in _functions(tree) if _reads_unscoped(stmt, names))


def raw_reads(source: str) -> list[int]:
    tree = ast.parse(source)
    docstrings = _docstrings(tree)
    return [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstrings
        and _RAW_SQL.search(node.value)
    ]


def _sources() -> Iterator[tuple[str, str]]:
    for top in ("app", "scripts"):
        for path in sorted((ROOT / top).rglob("*.py")):
            yield path.relative_to(ROOT).as_posix(), path.read_text(encoding="utf-8")


def test_every_stock_item_read_says_whether_it_sees_a_deleted_car():
    found = {
        f"{path}::{scope}": count
        for path, source in _sources()
        if MODEL in source
        for scope, count in unscoped_reads(source).items()
    }
    ruled = {**_SEES_DELETED, **_NEVER_MEETS_DELETED}
    undecided = {where: count for where, count in found.items() if count != ruled.get(where, (0, ""))[0]}
    assert undecided == {}, (
        "These functions read StockItem without `not_deleted()` in the statement, so a deleted car comes back "
        "from them (ADR-NEW-926). Add the predicate, or list the function here with its count and its reason: "
        f"{undecided}"
    )
    stale = {where: count for where, (count, _why) in ruled.items() if where not in found}
    assert stale == {}, f"Listed here, but no longer a read without `not_deleted()`; take it off the list: {stale}"


def test_a_function_stands_on_one_list_with_its_reason():
    assert not set(_SEES_DELETED) & set(_NEVER_MEETS_DELETED)
    assert all(count > 0 and why.strip() for count, why in {**_SEES_DELETED, **_NEVER_MEETS_DELETED}.values())


def test_no_raw_sql_reads_the_stock_item_table():
    offenders = [f"{path}:{line}" for path, source in _sources() for line in raw_reads(source)]
    assert offenders == [], f"Raw SQL on stock_item: read it through the model with `not_deleted()`: {offenders}"


def test_the_check_sees_a_planted_read():
    planted = """
from app.inventory.models.stock_item import StockItem as Car

def bare(db, ref):
    return db.scalar(select(Car).where(Car.pipeline_ref == ref))

def by_id(db, car_id):
    return db.get(Car, car_id)

def core(db):
    if db:
        table = Car.__table__
    return table

def joined(db):
    return db.execute(select(Other.id).join(Car, Car.id == Other.stock_item_id))

def implicit(db):
    return db.execute(select(Other.id).where(Other.stock_item_id == Car.id))

def scoped(db, ref):
    return db.scalar(select(Car).where(Car.pipeline_ref == ref, not_deleted()))

def one_of_two(db, ref):
    first = db.scalar(select(Car).where(not_deleted()))
    return first or db.scalar(select(Car).where(Car.pipeline_ref == ref))

def writes(db, item: Car) -> Car:
    db.add(Car(tenant_id=item.tenant_id))
    return item

def only_an_expression():
    return Car.vin.is_not(None)
"""
    assert unscoped_reads(planted) == {
        "bare": 1, "by_id": 1, "core": 1, "joined": 1, "implicit": 1, "one_of_two": 1,
    }  # fmt: skip


def test_the_check_sees_planted_raw_sql():
    assert raw_reads('q = text("SELECT id FROM stock_item WHERE vin = :v")') == [1]
    assert raw_reads('q = text("UPDATE stock_item SET vin = NULL")') == [1]
    assert raw_reads('q = "select 1 from public.stock_item s join x on true"') == [1]
    assert raw_reads('q = text("SELECT id FROM stock_item_ledger")') == []
    assert raw_reads('"""Reads nothing from stock_item itself."""') == []
