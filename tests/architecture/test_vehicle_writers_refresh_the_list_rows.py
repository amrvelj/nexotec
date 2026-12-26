"""Architecture test (KAN-1112, ADR-NEW-1112): whoever changes a car, its mileage or a plate of it works
the car's list rows out again, in the same transaction.

`vehicle_group_vehicle` carries what the list «Fahrzeuge» sorts and filters by. A writer that forgets
`refresh_list_rows` leaves the list saying something else than the car's own page until the daily fill;
the nightly reconciliation names the car then, but nobody has to wait for it: this test reads Vehicle's
modules for a write to one of the three tables, and asks each function that makes one for the refresh.

It reads what the code says, not what it does: a write through a name this test does not know (a column
set in a loop by `setattr`) is seen as well, by the attribute call on a record.
`tests/vehicle/test_kan1112_list_read_model.py` proves each writer's rows.
"""

from __future__ import annotations

import ast
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_VEHICLE = _REPO_ROOT / "app" / "vehicle"

# What a list row is worked out from, beside the catalogue (whose rename the fill settles).
_MODELS = {"VehicleMdm", "VehicleOdometerReading", "VehiclePlate"}
_WRITES = {"insert", "update", "delete", "postgresql_insert", "sqlite_insert", "_repoint"}
# What works the rows out again: directly, or through the note that a group knows the car or a merge.
_REFRESHES = {
    "refresh_list_rows", "note_group_knows", "note_betrieb_knows", "note_vehicles_known_to_groups", "follow_merge",
}

# «file::function»: why the write leaves no list row behind.
_NO_ROW_BEHIND = {
    "app/vehicle/services/service_stay_readings.py::_apply": (
        "it stamps the workshop stay on the reading, which the list does not show; the reading's car, day and value "
        "are `record_odometer_reading`'s and `_move`'s, which both work the rows out again"
    ),
    "app/vehicle/services/vin_correction.py::_take_over_vin": (
        "the record it writes is merged away: the merge moved its rows to the car, whose own are "
        "`_correct_record`'s"
    ),
}


def _name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    return node.attr if isinstance(node, ast.Attribute) else None


def _writes_in(function: ast.AST) -> set[str | None]:
    """The models of `_MODELS` this function creates a row of, or names in an INSERT, UPDATE or DELETE
    (or the merge's `_repoint`, whose second argument the model is)."""

    found: set[str | None] = set()
    for node in ast.walk(function):
        if not isinstance(node, ast.Call):
            continue
        called = _name(node.func)
        if called in _MODELS:
            found.add(called)
        elif called in _WRITES:
            found |= {name for name in map(_name, node.args[:2]) if name in _MODELS}
    return found


def _assigns_a_record(function: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Sets an attribute on (or `setattr`s) a name the function annotates or loads as one of the models."""

    records = {
        arg.arg
        for arg in (*function.args.args, *function.args.kwonlyargs)
        if arg.annotation is not None and any(model in ast.unparse(arg.annotation) for model in _MODELS)
    }
    for node in ast.walk(function):
        if isinstance(node, ast.Assign) and any(model in ast.unparse(node.value) for model in _MODELS):
            records |= {target.id for target in node.targets if isinstance(target, ast.Name)}
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and any(
            model in ast.unparse(node.annotation) for model in _MODELS
        ):
            records.add(node.target.id)

    def attribute_of_a_record(target: ast.AST) -> bool:
        if isinstance(target, ast.Tuple):
            return any(attribute_of_a_record(element) for element in target.elts)
        return isinstance(target, ast.Attribute) and _name(target.value) in records

    for node in ast.walk(function):
        if isinstance(node, ast.Assign) and any(attribute_of_a_record(target) for target in node.targets):
            return True
        if isinstance(node, ast.AugAssign) and attribute_of_a_record(node.target):
            return True
        if isinstance(node, ast.Call) and _name(node.func) == "setattr" and _name(node.args[0]) in records:
            return True
    return False


def _refreshes(function: ast.AST) -> bool:
    return any(isinstance(node, ast.Call) and _name(node.func) in _REFRESHES for node in ast.walk(function))


def _writers(source: str) -> dict[str, bool]:
    """Every top-level function that writes one of the models, and whether it works the rows out again."""

    return {
        node.name: _refreshes(node)
        for node in ast.parse(source).body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and (_writes_in(node) or _assigns_a_record(node))
    }


def _all_writers() -> dict[str, bool]:
    return {
        f"{path.relative_to(_REPO_ROOT).as_posix()}::{function}": refreshes
        for path in sorted(_VEHICLE.rglob("*.py"))
        for function, refreshes in _writers(path.read_text(encoding="utf-8")).items()
    }


def test_every_writer_of_a_car_works_its_list_rows_out_again():
    missing = {writer for writer, refreshes in _all_writers().items() if not refreshes}

    assert missing == set(_NO_ROW_BEHIND), (
        "A change to a car, its mileage or a plate ends with `list_values.refresh_list_rows(db, [vehicle_id])` "
        "in the same transaction, or the list «Fahrzeuge» goes on saying the old value. Name the function in "
        "`_NO_ROW_BEHIND` only when no list row can carry what it writes."
    )


def test_the_scan_finds_the_known_writers():
    writers = _all_writers()
    for expected in (
        "app/vehicle/services/vehicle_mdm.py::update_vehicle_mdm",
        "app/vehicle/services/vehicle_mdm.py::create_vehicle_mdm",
        "app/vehicle/services/vehicle_history.py::record_odometer_reading",
        "app/vehicle/services/plate.py::record_plate",
        "app/vehicle/services/plate.py::end_plate",
        "app/vehicle/services/plate.py::correct_assignment",
        "app/vehicle/services/service_stay_readings.py::_move",
        "app/vehicle/services/stock_purchase_record.py::_fill_record_from_configuration",
        "app/vehicle/services/vin_correction.py::_correct_record",
        "app/vehicle/services/merge.py::merge_vehicles",
    ):
        assert expected in writers, expected


def test_the_scan_sees_a_writer_that_forgot():
    source = '''
def loads(db, vehicle_id):
    vehicle = db.get(VehicleMdm, vehicle_id)
    vehicle.vin = "x"

def takes(db, *, row: VehiclePlate):
    before, row.valid_to = row.valid_to, None

def loops(db, vehicle: VehicleMdm):
    for name in ("vin",):
        setattr(vehicle, name, None)

def bulk(db):
    db.execute(update(VehicleOdometerReading).values(value=1))

def creates(db):
    db.add(VehicleOdometerReading(value=1))
    refresh_list_rows(db, [1])

def reads(db, vehicle: VehicleMdm):
    return select(VehicleMdm).where(VehicleMdm.vin == vehicle.vin)
'''
    assert _writers(source) == {"loads": False, "takes": False, "loops": False, "bulk": False, "creates": True}


def test_no_other_context_writes_a_car():
    """Rule 1; a write from outside would escape the scan above."""

    offenders = [
        path.relative_to(_REPO_ROOT).as_posix()
        for path in sorted((_REPO_ROOT / "app").rglob("*.py"))
        if not path.is_relative_to(_VEHICLE)
        and any(_writes_in(node) for node in ast.parse(path.read_text(encoding="utf-8")).body)
    ]
    assert offenders == []
