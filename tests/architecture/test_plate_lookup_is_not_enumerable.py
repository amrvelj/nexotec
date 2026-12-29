"""WP-5 PR-4, ADR-039: "test this, not a code review" — a plate already
held can be resolved, but the plate table on its own can never be listed,
browsed, paged or exported. Since ADR-361 a plate is no restricted
information, and since KAN-1168 (Anto, 2026-12-15; ADR-039 as amended) the
Vehicles grid shows, sorts and filters each listed car's current plate in the
caller's group - read from the vehicle side, never the register as a list of its
own. Since KAN-1112 that plate stands on the group's list row of the car
(`vehicle_group_vehicle.grid_plate`, `current_plate_of`): the files that may name
it are listed below, and the list reads it for the token's group alone. Two
independent guards, so a future PR that adds either kind of hole fails CI
immediately:

1. Every public function in app.vehicle.services.plate that queries
   VehiclePlate must require an exact plate identifier — never expose a
   bare "give me everything" call.
2. No FastAPI route anywhere in the app resolves vehicle_plate rows
   without a plate (or vehicle) identifier in the path/query — introspects
   the live route table via app.main, not a hand-maintained list of
   "known-safe" paths.

The plate-lookup cache (`vehicle_plate_lookup_cache`, the provider's kept
answers) has the same two guards and exactly one listing: the Betrieb's own
plate lookups under the field where a plate is typed (Anto, 2026-12-24,
KAN-1169) — one function, one route, one caller. A second one fails here.
"""

import inspect
import re
from collections.abc import Callable

from fastapi import APIRouter, FastAPI

from app.vehicle.services import plate as plate_service
from tests.route_walk import api_routes, path_segments

# Functions in this module that legitimately don't take a bare plate+canton
# pair — they operate on the already-created row itself, or on a known VEHICLE id
# (WP-5 PR-9's Vehicle 360 Plates tab: "this car's own history", the
# targeted lookup from the other direction — not an open-ended query over
# every Kontrollschild).
_NOT_PLATE_LOOKUP_FUNCTIONS = {
    "list_plates_for_vehicle",
    # KAN-1129: the current plate of known VEHICLE ids (the search hit, the shared lookup, the
    # workshop's cars) — targeted from the vehicle side like the Plates tab.
    "current_plates",
    # KAN-1168 (Anto, 2026-12-15; ADR-039 as amended, ADR-361), KAN-1112: the plate the Vehicles list
    # shows of a car — `current_plates`' rule as SQL for one car in one group's register, and the day it
    # next changes. Each builds an expression and reads no row itself; the one caller is the list row's
    # definition (asserted in `test_the_lists_plate_is_the_groups_own_copy`), and the register on its own is
    # still never listed.
    "current_plate_of",
    "next_plate_change_of",
    # KAN-467: one assignment by its own id, of a known vehicle, in the
    # caller's group — the Plates tab's «beenden» target, never a search.
    "get_vehicle_plate_or_404",
    # KAN-942: the assignments the workshop's desk answered about, by their own ids, in the caller's
    # group — what the plate question showed it, never a search.
    "assignments_named",
    # KAN-467: operates on the already-loaded row («beenden»).
    "end_plate",
    # KAN-1630 («VIN korrigieren»): one assignment by its own id, under its plate's lock; the write on
    # that loaded row; and whether a loaded row's days meet others — none looks for a plate.
    "locked_assignment",
    "correct_assignment",
    "overlaps",
    # KAN-1664: the locks a merge of two known VEHICLE records takes on the duplicate's plates; it
    # answers nothing.
    "lock_for_merge",
    # KAN-1379: the locks of a contract's plate correction, over a loaded row and one exact plate, and the
    # write that voids that row; neither answers anything.
    "lock_for_replacement",
    "void_assignment",
    # KAN-1379: whether a loaded row ever covered a day.
    "was_valid",
    # KAN-467: the Swiss calendar day a plate is "current" on — a clock,
    # it reads no row at all.
    "swiss_today",
    # KAN-218: declares the register for the export (left out of it, ADR-039)
    # — it reads no row and hands out no plate.
    "register_export_table",
}


def test_every_plate_query_function_requires_an_exact_identifier():
    for name, func in inspect.getmembers(plate_service, inspect.isfunction):
        if func.__module__ != plate_service.__name__:
            continue  # imported helper (and_, or_, select, ...), not defined here
        if name.startswith("_") or name in _NOT_PLATE_LOOKUP_FUNCTIONS:
            continue
        params = inspect.signature(func).parameters
        if name in {"record_plate", "normalise_kontrollschild"}:
            # The writer (KAN-467) and the one-spelling rule: each takes the
            # exact plate + canton it writes or spells; neither reads a list.
            assert "plate" in params and "canton" in params
            continue
        # Every remaining public function (today: resolve_plate) must take
        # an exact plate + canton — never a bare Session with nothing else,
        # which is what a list-everything function would look like.
        assert "plate" in params, f"{name} has no 'plate' parameter — is this an enumerable query?"
        assert "canton" in params, f"{name} has no 'canton' parameter — is this an enumerable query?"


# KAN-1169 (Anto, 2026-12-24): the one read that lists the plate-lookup cache — a Betrieb's own
# lookups, plate, car and day. By its exact path and function name, never a pattern: an export
# beside it, a second path or a second function still fails.
_PLATE_LOOKUPS_ROUTE = "/v1/vehicle-identification/plate-lookups"
_PLATE_LOOKUPS_FUNCTION = "recent_plate_lookups"


def _is_plate_path(path: str) -> bool:
    """The guard's original rule — `vehicle-plate`/`vehicle_plate` anywhere in
    the path (`vehicle-plates.csv`, `vehicle-platenumbers`) — plus a plate token
    in any segment (`plates`, `plate-history`), but not `document-template`."""

    if "vehicle-plate" in path or "vehicle_plate" in path:
        return True
    return any(re.search(r"(^|[-_])plates?($|[^a-z])", segment) for segment in path_segments(path))


def _plate_list_violations(routes) -> tuple[int, list[str]]:
    """(GET routes over plates inspected, those with no identifier in the path).

    A safe route names its target in the path itself (a plate value, a
    vehicle id) — {plate}/{vehicle_id}/etc. A route with no path parameter
    at all is exactly the "list everything" shape this guard forbids. The
    Betrieb's own plate lookups are no list of the register (KAN-1169)."""

    inspected, violations = 0, []
    for path, route in api_routes(routes):
        if "GET" not in route.methods or not _is_plate_path(path) or path == _PLATE_LOOKUPS_ROUTE:
            continue
        inspected += 1
        if "{" not in path:
            violations.append(f"{path} is a GET route over plates with no identifier in the path")
    return inspected, violations


def test_no_route_lists_vehicle_plate_without_an_identifier():
    from app.main import app

    inspected, violations = _plate_list_violations(app.routes)

    # KAN-241: today GET /v1/vehicle-mdm/{vehicle_id}/plates. Zero means the
    # walk no longer reaches the API routes, not that there is nothing to guard.
    assert inspected >= 1, "the guard inspected no plate route — it is not reaching the API routes"
    assert not violations, violations


def test_the_plate_list_guard_catches_a_route_listing_every_plate():
    """KAN-241, exit criterion 3: the guard fails on a violating route mounted
    the way the real ones are (an included router), not only on a flat list."""

    app = FastAPI()
    router = APIRouter(prefix="/v1")

    @router.get("/vehicle-plates")
    def list_every_plate() -> list[str]:
        return []

    @router.get("/vehicle-plate-history")
    def export_plate_history() -> list[str]:
        return []

    @router.get("/vehicle-plates.csv")
    def export_every_plate() -> list[str]:
        return []

    @router.get("/dealerships/document-template")
    def not_a_plate_route() -> list[str]:
        return []

    @router.get("/vehicle-mdm/{vehicle_id}/plates")
    def plates_of_one_vehicle(vehicle_id: str) -> list[str]:
        return []

    app.include_router(router)

    inspected, violations = _plate_list_violations(app.routes)

    assert inspected == 4
    assert violations == [
        "/v1/vehicle-plates is a GET route over plates with no identifier in the path",
        "/v1/vehicle-plate-history is a GET route over plates with no identifier in the path",
        "/v1/vehicle-plates.csv is a GET route over plates with no identifier in the path",
    ]


# KAN-42 (C-D): the plate-lookup cache holds plate → Stammnummer pairs, licensed provider data
# the auto-i-dat agreement lets a Betrieb look up one by one and not pass on. Two functions read the
# table without an exact identifier: the TTL purge, which deletes and returns a count, and the
# Betrieb's own list (KAN-1169).
_CACHE_FUNCTIONS_WITHOUT_AN_IDENTIFIER = {"purge_expired_plate_lookups"}


def _enumerable_cache_functions(functions: dict[str, Callable]) -> tuple[int, list[str]]:
    """(functions held to the rule, what breaks it) among the public functions of the cache's service."""

    checked, violations = 0, []
    for name, func in functions.items():
        signature = inspect.signature(func)
        if name in _CACHE_FUNCTIONS_WITHOUT_AN_IDENTIFIER:
            if signature.return_annotation is not int:
                violations.append(f"{name} must return a count, never rows")
            continue
        params = signature.parameters
        if "tenant_id" not in params or params["tenant_id"].default is not inspect.Parameter.empty:
            violations.append(f"{name} reads the cache without a tenant — ADR-013")
        if name != _PLATE_LOOKUPS_FUNCTION and "plate" not in params and "stammnummer" not in params:
            violations.append(f"{name} has no exact identifier — is it enumerable?")
        checked += 1
    return checked, violations


def test_every_plate_lookup_cache_function_requires_an_exact_identifier():
    from app.vehicle.services import plate_lookup_cache

    functions = {
        name: func
        for name, func in inspect.getmembers(plate_lookup_cache, inspect.isfunction)
        if func.__module__ == plate_lookup_cache.__name__ and not name.startswith("_")
    }

    checked, violations = _enumerable_cache_functions(functions)

    assert checked >= 4
    assert not violations, violations
    # The one listing reads one Betrieb: it takes no group, and no way to name several.
    assert set(inspect.signature(functions[_PLATE_LOOKUPS_FUNCTION]).parameters) == {"db", "tenant_id", "params", "now"}


def test_the_cache_function_guard_still_catches_any_other_listing():
    def export_plate_lookups(db, *, tenant_id): ...

    def recent_plate_lookups_of_the_group(db, *, group_id): ...

    def recent_plate_lookups(db, *, tenant_id=None, params): ...

    def purge_expired_plate_lookups(db) -> list[str]: ...

    functions = {
        f.__name__: f
        for f in (export_plate_lookups, recent_plate_lookups_of_the_group, recent_plate_lookups, purge_expired_plate_lookups)
    }

    assert _enumerable_cache_functions(functions) == (
        3,
        [
            "export_plate_lookups has no exact identifier — is it enumerable?",
            "recent_plate_lookups_of_the_group reads the cache without a tenant — ADR-013",
            "recent_plate_lookups_of_the_group has no exact identifier — is it enumerable?",
            "recent_plate_lookups reads the cache without a tenant — ADR-013",
            "purge_expired_plate_lookups must return a count, never rows",
        ],
    )


def _plate_lookup_cache_routes(routes) -> tuple[int, list[str], list[str]]:
    """(API routes inspected, the one list route as found, any other exposing the plate-lookup cache)."""

    inspected, the_list, exposing = 0, [], []
    for path, route in api_routes(routes):
        inspected += 1
        if path == _PLATE_LOOKUPS_ROUTE and route.methods == {"GET"}:
            the_list.append(path)
        elif "plate-lookup" in path or "plate_lookup" in path:
            exposing.append(
                f"{'/'.join(sorted(route.methods))} {path} exposes the plate-lookup cache; it is read through "
                f"vehicle-identification and listed only by GET {_PLATE_LOOKUPS_ROUTE}"
            )
    return inspected, the_list, exposing


def test_one_route_lists_the_plate_lookup_cache_and_no_other():
    from app.main import app

    inspected, the_list, exposing = _plate_lookup_cache_routes(app.routes)

    # KAN-241: a guard that sees no route at all would pass whatever the routes are.
    assert inspected >= 100, f"the guard inspected only {inspected} routes — it is not reaching the API routes"
    assert the_list == [_PLATE_LOOKUPS_ROUTE]
    assert not exposing, exposing


def test_the_plate_lookup_cache_guard_catches_any_other_route_exposing_the_cache():
    app = FastAPI()
    router = APIRouter(prefix="/v1")

    @router.get("/vehicle-identification/plate-lookups")
    def list_plate_lookups() -> list[str]:
        return []

    @router.post("/vehicle-identification/plate-lookups")
    def write_plate_lookups() -> list[str]:
        return []

    @router.get("/vehicle-identification/plate-lookups/export")
    def export_plate_lookups() -> list[str]:
        return []

    @router.get("/vehicle-identification/plate-lookups.csv")
    def plate_lookups_csv() -> list[str]:
        return []

    @router.get("/plate-lookups")
    def list_every_plate_lookup() -> list[str]:
        return []

    app.include_router(router)

    inspected, the_list, exposing = _plate_lookup_cache_routes(app.routes)

    assert inspected == 5
    assert the_list == [_PLATE_LOOKUPS_ROUTE]
    assert [entry.split(" exposes ")[0] for entry in exposing] == [
        "POST /v1/vehicle-identification/plate-lookups",
        "GET /v1/vehicle-identification/plate-lookups/export",
        "GET /v1/vehicle-identification/plate-lookups.csv",
        "GET /v1/plate-lookups",
    ]
    # The register's own guard excuses the one path only, too.
    assert _plate_list_violations(app.routes)[1] == [
        f"{path} is a GET route over plates with no identifier in the path"
        for path in (
            "/v1/vehicle-identification/plate-lookups/export", "/v1/vehicle-identification/plate-lookups.csv",
            "/v1/plate-lookups",
        )
    ]


def test_the_plate_lookups_have_one_caller_and_the_cache_table_one_reader():
    """A route under another name, or a query beside the service, would list the cache past the
    guards above: the listing is called by the identification's API only, and the table is read by
    its service alone (the model registry registers it, the export names it to leave it out)."""

    import pathlib

    app_root = pathlib.Path(plate_service.__file__).resolve().parents[2]
    sources = {path.relative_to(app_root.parent).as_posix(): path.read_text(encoding="utf-8") for path in app_root.rglob("*.py")}

    service = "app/vehicle/services/plate_lookup_cache.py"
    assert {path for path, source in sources.items() if _PLATE_LOOKUPS_FUNCTION in source} == {
        service, "app/vehicle/api/identification.py",
    }
    raw_sql = re.compile(r"\b(from|join)\s+vehicle_plate_lookup_cache\b", re.IGNORECASE)
    assert {path for path, source in sources.items() if "PlateLookupCacheEntry" in source or raw_sql.search(source)} == {
        service, "app/vehicle/models/plate_lookup_cache.py", "app/model_registry.py", "app/vehicle/services/data_export.py",
    }


# KAN-231/KAN-279, as KAN-1129 left it: the plate table is read in one module,
# `services/plate.py`, which takes the caller's group (KAN-467). Since Anto's ruling of
# 2026-12-11 (superseding ADR-085) a plate read is neither limited nor audited, but it still
# goes through that one module, so the group scoping cannot be forgotten by a second reader.
# The guard flags, anywhere in `app/` outside `plate.py`:
#   - any use of the `VehiclePlate` or `VehiclePlateConflict` model (it
#     stores plate and canton too) as a value (`select(VehiclePlate)`,
#     `db.query(VehiclePlate)`, `db.get(plate.VehiclePlate, …)`,
#     `VehiclePlate.vehicle_id`, passing the class to a helper), followed
#     through `import … as …`,
#   - raw SQL text that reads `vehicle_plate` or `vehicle_plate_conflict` (FROM / JOIN).
# Type annotations and the import line itself are not reads. Calling `plate.py`'s readers
# (`list_plates_for_vehicle`, `current_plates`, `resolve_plate`) is the door, not a read of the
# table. The few legitimate uses that hand out no plate are named below per enclosing
# function, so a new read added beside them in the same file still fails.
_PLATE_TABLE_READERS = {"app/vehicle/services/plate.py"}
_PLATE_TABLE_USES_THAT_HAND_OUT_NO_PLATE = {
    # The model's own definition.
    ("app/vehicle/models/plate.py", "<module>"),
    # Registers every model for metadata; touches no row.
    ("app/model_registry.py", "<module>"),
    # FR-V-12 merge: re-points the duplicate's plate rows to the survivor in
    # one local transaction and returns a count; no plate leaves the service.
    ("app/vehicle/services/merge.py", "merge_vehicles"),
    # Nightly reconciliation (rule 10): checks recording_tenant_id against the
    # dealership table and reports dangling row ids, never a plate value.
    ("app/vehicle/reconciliation.py", "<module>"),
    # KAN-1339: which cars the group's register names, as ids (the list «Fahrzeuge» before the first
    # fill, the caller's group only; the fill, every group's into its own rows). Never a plate value.
    ("app/vehicle/services/group_vehicle.py", "_own_rows_of"),
    ("app/vehicle/services/group_vehicle.py", "note_vehicles_vehicle_holds"),
}
_RAW_PLATE_SQL = re.compile(r"\b(from|join)\s+vehicle_plate(_conflict)?\b", re.IGNORECASE)


def _plate_reads_outside_plate_py(sources: dict[str, str]) -> list[str]:
    """`file:line (function) what` for every plate-table read outside
    `plate.py`, per the rule above. `sources` maps an `app/…` path to its text."""

    import ast

    offenders: list[str] = []
    for relative, source in sorted(sources.items()):
        if relative in _PLATE_TABLE_READERS:
            continue
        tree = ast.parse(source)
        model_names = {"VehiclePlate", "VehiclePlateConflict"}
        annotation_nodes: set[int] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    if alias.name in {"VehiclePlate", "VehiclePlateConflict"}:
                        model_names.add(alias.asname or alias.name)
            annotations: list[ast.expr | None] = []
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                every_arg = [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]
                every_arg += [a for a in (node.args.vararg, node.args.kwarg) if a is not None]
                annotations += [node.returns, *(a.annotation for a in every_arg)]
            elif isinstance(node, ast.AnnAssign):
                annotations.append(node.annotation)
            for annotation in annotations:
                if annotation is not None:
                    annotation_nodes.update(id(n) for n in ast.walk(annotation))

        offenders += _visit(tree, "<module>", relative, model_names, annotation_nodes)
    return offenders


def _visit(node, function: str, relative: str, names: set[str], skipped: set[int]) -> list[str]:
    """Walk `node` keeping the enclosing function's name, for the per-function
    allowlist."""

    import ast

    found: list[str] = []
    for child in ast.iter_child_nodes(node):
        if id(child) in skipped:
            continue
        scope = child.name if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef) else function
        what = None
        if isinstance(child, ast.Name) and child.id in names:
            what = f"uses {child.id}"
        elif isinstance(child, ast.Attribute) and child.attr in names | {"VehiclePlate"}:
            what = f"uses .{child.attr}"
        elif isinstance(child, ast.Constant) and isinstance(child.value, str) and _RAW_PLATE_SQL.search(child.value):
            what = "reads vehicle_plate in raw SQL"
        if what and (relative, scope) not in _PLATE_TABLE_USES_THAT_HAND_OUT_NO_PLATE:
            found.append(f"{relative}:{getattr(child, 'lineno', '?')} ({scope}) {what}")
        found += _visit(child, scope, relative, names, skipped)
    return found


def test_the_plate_table_is_read_only_in_plate_py():
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[2]
    sources = {
        path.relative_to(root).as_posix(): path.read_text(encoding="utf-8") for path in (root / "app").rglob("*.py")
    }
    assert len(sources) > 100, "the guard read almost no source — it is not reaching app/"
    offenders = _plate_reads_outside_plate_py(sources)
    assert not offenders, "plate table read outside app/vehicle/services/plate.py (KAN-279): " + ", ".join(offenders)


def test_the_guard_catches_every_shape_of_a_direct_read():
    """KAN-279: each shape the name-only guard missed, in a module of its
    own, is caught; `plate.py` itself, a call of its readers and type
    annotations are not, and an allowed use in one function does not excuse a
    read in another."""

    sources = {
        "app/vehicle/services/lookup_select.py": (
            "from sqlalchemy import select\n"
            "from app.vehicle.models.plate import VehiclePlate\n"
            "def current(db, vid):\n"
            "    return db.scalar(select(VehiclePlate).where(VehiclePlate.vehicle_id == vid))\n"
        ),
        "app/sales/services/aliased.py": (
            "from app.vehicle.models.plate import VehiclePlate as Kontrollschild\n"
            "def rows(db, vid):\n"
            "    return db.query(Kontrollschild).filter_by(vehicle_id=vid).all()\n"
        ),
        "app/vehicle/services/by_get.py": (
            "from app.vehicle.models import plate\n"
            "def one(db, pid):\n"
            "    return db.get(plate.VehiclePlate, pid)\n"
        ),
        "app/vehicle/services/raw.py": (
            "from sqlalchemy import text\n"
            "def raw(db, vid):\n"
            "    return db.execute(text('SELECT plate FROM vehicle_plate WHERE vehicle_id = :v'), {'v': vid})\n"
        ),
        "app/vehicle/api/history.py": (
            "from app.vehicle.services import plate\n"
            "def tab(db, vid, gid):\n"
            "    return plate.list_plates_for_vehicle(db, vehicle_id=vid, group_id=gid)\n"
        ),
        "app/vehicle/api/conflict_alias.py": (
            "from app.vehicle.models.plate import VehiclePlateConflict as Clash\n"
            "def rows(db):\n"
            "    return db.scalars(select(Clash))\n"
        ),
        "app/vehicle/services/merge.py": (
            "from app.vehicle.models.plate import VehiclePlate\n"
            "def merge_vehicles(db):\n"
            "    return VehiclePlate.vehicle_id\n"
            "def sneaky(db, vid):\n"
            "    return db.scalars(select(VehiclePlate).where(VehiclePlate.vehicle_id == vid))\n"
        ),
        "app/vehicle/services/plate.py": (
            "from app.vehicle.models.plate import VehiclePlate\n"
            "def read(db, vid):\n"
            "    return db.scalars(select(VehiclePlate).where(VehiclePlate.vehicle_id == vid))\n"
        ),
        "app/contact/services/conflicts.py": (
            "from app.vehicle.models.plate import VehiclePlateConflict\n"
            "def open_ones(db):\n"
            "    return db.scalars(select(VehiclePlateConflict))\n"
        ),
        "app/vehicle/services/raw_conflict.py": (
            "from sqlalchemy import text\n"
            "def raw(db):\n"
            "    return db.execute(text('SELECT * FROM vehicle_plate_conflict'))\n"
        ),
        "app/vehicle/api/typed.py": (
            "from app.vehicle.models.plate import VehiclePlate\n"
            "def show(rows: list[VehiclePlate]) -> VehiclePlate | None:\n"
            "    first: VehiclePlate | None = rows[0] if rows else None\n"
            "    return first\n"
        ),
    }

    offenders = _plate_reads_outside_plate_py(sources)

    assert {entry.split(":")[0] for entry in offenders} == {
        "app/vehicle/services/lookup_select.py",
        "app/sales/services/aliased.py",
        "app/vehicle/services/by_get.py",
        "app/vehicle/services/raw.py",
        "app/vehicle/api/conflict_alias.py",
        "app/vehicle/services/merge.py",
        "app/contact/services/conflicts.py",
        "app/vehicle/services/raw_conflict.py",
    }, offenders
    merge_entries = [entry for entry in offenders if entry.startswith("app/vehicle/services/merge.py")]
    assert merge_entries and all("(sneaky)" in entry for entry in merge_entries), merge_entries


def test_every_plate_read_route_reads_through_plate_py():
    """The routes that hand out a vehicle's plates — the Plates tab, the
    resolved search hit and the shared identity lookup (KAN-279) — read them
    through `plate.py`'s readers, each scoped by the caller's group (KAN-467).
    The Vehicles grid's is the next test's."""

    import inspect as _inspect

    from app.vehicle.api import vehicle_mdm, vehicle_mdm_detail
    from app.vehicle.services import lookup

    assert "list_plates_for_vehicle" in _inspect.getsource(vehicle_mdm_detail.list_plates)
    assert "current_plates" in _inspect.getsource(vehicle_mdm._search_hit)
    assert "current_plates" in _inspect.getsource(lookup._to_shared_identity)
    for reader in (
        plate_service.list_plates_for_vehicle, plate_service.current_plates, plate_service.current_plate_of,
        plate_service.next_plate_change_of,
    ):
        assert "group_id" in inspect.signature(reader).parameters


# KAN-1112: every file that may name the plate kept on the list's row. The table's one writer, the
# registry, the list's query and the cell; a new one fails here until someone says why the register
# is still not listed through it.
_THE_LISTS_PLATE = {
    "app/vehicle/api/vehicle_mdm.py",
    "app/vehicle/models/group_vehicle.py",
    "app/vehicle/services/list_values.py",
    "app/vehicle/services/search.py",
    "app/vehicle/services/vehicle_grid.py",
}


def test_the_lists_plate_is_the_groups_own_copy():
    """KAN-1168, KAN-1112: the Vehicles grid's plate column reads the caller's group's list rows, whose
    plate only `list_values.py` works out, from the group's own register."""

    import inspect as _inspect
    import pathlib

    from app.vehicle.api import vehicle_mdm
    from app.vehicle.services import vehicle_grid

    app_root = pathlib.Path(plate_service.__file__).resolve().parents[2]

    def files_naming(word: str, *, under: str = "") -> set[str]:
        return {
            path.relative_to(app_root.parent).as_posix()
            for path in (app_root / under).rglob("*.py")
            if word in path.read_text(encoding="utf-8")
        }

    # Vehicle's alone: Stock's and Valuations' `grid_plate` are columns of their own lists.
    assert files_naming("grid_plate", under="vehicle") == _THE_LISTS_PLATE
    for builder in ("current_plate_of", "next_plate_change_of"):
        assert files_naming(builder) == {"app/vehicle/services/plate.py", "app/vehicle/services/list_values.py"}

    source = _inspect.getsource(vehicle_mdm.search_vehicles)
    assert "known = known_rows(db, group_id=principal.group_id)" in source
    assert "vehicle_columns(known.rows)" in source and "known=known" in source
    assert "_plate_filter(rows.grid_plate)" in _inspect.getsource(vehicle_grid.vehicle_columns)


def test_the_list_never_reads_a_plate_row_without_its_group(db_session):
    """Whatever `known_rows` reads, stored rows or some worked out live, the group is a condition of it."""

    import uuid as _uuid

    from sqlalchemy import select

    from app.vehicle.services.group_vehicle import known_rows, record_group_vehicle_fill

    group_id = _uuid.uuid4()
    for filled in (False, True):
        if filled:
            record_group_vehicle_fill(db_session, rows_added=0)
        known = known_rows(db_session, group_id=group_id)
        assert "group_id = " in str(known.scope[0])
        assert db_session.scalars(select(known.rows.grid_plate).where(*known.scope)).all() == []
