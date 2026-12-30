"""Architecture test (KAN-1112, ADR-474): whoever changes a car, its mileage or a plate of it works
the car's list rows out again, in the same transaction.

`vehicle_group_vehicle` carries what the list «Fahrzeuge» sorts and filters by. A writer that forgets
`refresh_list_rows` leaves the list saying something else than the car's own page until the daily fill;
the nightly reconciliation names the car then, but nobody has to wait for it: this test reads Vehicle's
modules for a write to one of the three tables, and asks each function that makes one for the refresh.

It reads what the code says, not what it does: a write through a name this test does not know (a column
set in a loop by `setattr`) is seen as well, by the attribute call on a record. A record is a name the
function annotates as one of the models, assigns from an expression naming one, or assigns from a call
to a Vehicle function whose return annotation names one (`vehicle = get_vehicle_mdm_or_404(…)`, KAN-1722).
The notes that a group or a Betrieb knows the car (`note_group_knows`, `note_betrieb_knows`,
`note_vehicles_known_to_groups`) work out only a pair that is new, so they count as the refresh only in a
function that creates the car (`VehicleMdm(…)`): there every pair is new (KAN-1722).

What it still cannot see (KAN-1722): a record handed in without an annotation, or loaded through a
helper of another module that is not annotated, or through a loop over a query's rows; a write through
a helper the writer calls (the helper is a writer of its own and asked on its own); a refresh that is
called but not reached (a branch, an early return); a function that both creates a car and changes
another, whose note then counts as the refresh of both.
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
# What works the rows out again: directly, or through a merge.
_REFRESHES = {"refresh_list_rows", "follow_merge"}
# What works out only a pair that is new: a refresh only where the car itself is new (KAN-1722).
_NOTES_OF_A_NEW_PAIR = {"note_group_knows", "note_betrieb_knows", "note_vehicles_known_to_groups"}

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


def _loaders(source: str) -> set[str]:
    """The functions of `source` whose return annotation names one of the models (`-> VehicleMdm | None`)."""

    return {
        node.name
        for node in ast.walk(ast.parse(source))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.returns is not None
        and any(model in ast.unparse(node.returns) for model in _MODELS)
    }


def _loads_a_record(value: ast.AST, loaders: frozenset[str]) -> bool:
    if any(model in ast.unparse(value) for model in _MODELS):
        return True
    call = value.value if isinstance(value, ast.Await) else value
    return isinstance(call, ast.Call) and _name(call.func) in loaders


def _assigns_a_record(function: ast.FunctionDef | ast.AsyncFunctionDef, loaders: frozenset[str] = frozenset()) -> bool:
    """Sets an attribute on (or `setattr`s) a name the function annotates or loads as one of the models,
    directly or through one of `loaders`."""

    records = {
        arg.arg
        for arg in (*function.args.args, *function.args.kwonlyargs)
        if arg.annotation is not None and any(model in ast.unparse(arg.annotation) for model in _MODELS)
    }
    for node in ast.walk(function):
        if isinstance(node, ast.Assign) and _loads_a_record(node.value, loaders):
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
    calls = {_name(node.func) for node in ast.walk(function) if isinstance(node, ast.Call)}
    if calls & _REFRESHES:
        return True
    return bool(calls & _NOTES_OF_A_NEW_PAIR) and "VehicleMdm" in calls


def _writers(source: str, loaders: frozenset[str] = frozenset()) -> dict[str, bool]:
    """Every top-level function that writes one of the models, and whether it works the rows out again."""

    return {
        node.name: _refreshes(node)
        for node in ast.parse(source).body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and (_writes_in(node) or _assigns_a_record(node, loaders))
    }


def _all_writers() -> dict[str, bool]:
    sources = {path: path.read_text(encoding="utf-8") for path in sorted(_VEHICLE.rglob("*.py"))}
    loaders = frozenset(name for source in sources.values() for name in _loaders(source))
    return {
        f"{path.relative_to(_REPO_ROOT).as_posix()}::{function}": refreshes
        for path, source in sources.items()
        for function, refreshes in _writers(source, loaders).items()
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


def test_a_note_of_a_new_pair_is_no_refresh_of_a_car_that_changed():
    """KAN-1722: the notes work out only a pair that is new; a changed car's pairs are not."""

    source = '''
def changes(db, vehicle_id, betrieb_id):
    vehicle = db.get(VehicleMdm, vehicle_id)
    vehicle.extras = []
    note_betrieb_knows(db, vehicle_id=vehicle.id, dealership_id=betrieb_id)

def creates(db, group_id):
    vehicle = VehicleMdm(vin="x")
    db.add(vehicle)
    note_group_knows(db, vehicle_id=vehicle.id, group_id=group_id)
'''
    assert _writers(source) == {"changes": False, "creates": True}


def test_a_record_loaded_through_a_helper_is_seen():
    """KAN-1722: `vehicle = get_vehicle_mdm_or_404(…)`, then `vehicle.vin = …`."""

    source = '''
def get_vehicle_mdm_or_404(db, vehicle_id) -> VehicleMdm:
    return db.get(VehicleMdm, vehicle_id)

async def a_plate(db, plate_id) -> VehiclePlate | None:
    return None

def corrects(db, vehicle_id):
    vehicle = get_vehicle_mdm_or_404(db, vehicle_id)
    vehicle.vin = "x"

async def ends(db, plate_id):
    plate = await a_plate(db, plate_id)
    plate.valid_to = None

def reads(db, vehicle_id):
    vehicle = get_vehicle_mdm_or_404(db, vehicle_id)
    return vehicle.vin
'''
    loaders = frozenset(_loaders(source))
    assert loaders == {"get_vehicle_mdm_or_404", "a_plate"}
    assert _writers(source, loaders) == {"corrects": False, "ends": False}
    assert _writers(source) == {}, "without the loaders the helper's record is not seen"


def test_the_scan_knows_the_vehicle_loaders():
    loaders = {name for path in _VEHICLE.rglob("*.py") for name in _loaders(path.read_text(encoding="utf-8"))}
    assert {"get_vehicle_mdm_or_404", "get_vehicle_mdm_by_vin", "live_vehicle_mdm"} <= loaders


def test_no_other_context_writes_a_car():
    """Rule 1; a write from outside would escape the scan above."""

    offenders = [
        path.relative_to(_REPO_ROOT).as_posix()
        for path in sorted((_REPO_ROOT / "app").rglob("*.py"))
        if not path.is_relative_to(_VEHICLE)
        and any(_writes_in(node) for node in ast.parse(path.read_text(encoding="utf-8")).body)
    ]
    assert offenders == []
