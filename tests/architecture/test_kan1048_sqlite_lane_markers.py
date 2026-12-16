"""KAN-1048: two tests went red on the SQLite fast lane for reasons `tests/postgres_only.py`
already names, because they were added without the marker their siblings carry. These checks
keep three classes marked as they are written (KAN-651: the lane stays usable, ADR-011: it
never counts as verification); the third since KAN-1170.

1. A test whose cursor hook judges the rendered SQL for «FOR UPDATE» waits for a statement
   SQLite never renders (its dialect drops the row-lock clause), so the hook never runs there.
2. In the catalogue-details-on-open suite, a test that asserts a successful provider call
   committed the gateway's call log inside `_load_one`'s per-detail savepoint: on the lane's
   one shared connection that commit ends the caller's transaction and the RELEASE fails («no
   such savepoint», KAN-90 / ADR-123).
3. A test that runs Postgres-only trigger SQL (`DISABLE TRIGGER`, `session_replication_role`)
   through `text()`: SQLite cannot parse it. Such a test writes its refused row inside
   `tests/append_only_support.past_the_refusal`, or is marked (KAN-1170).
"""

import ast
from pathlib import Path

TESTS = Path(__file__).resolve().parents[1]
MARKERS = {"ROW_LOCKS", "POSTGRES_SQL", "NEEDS_ITS_OWN_CONNECTION", "SAVEPOINT_ROLLBACK", "TIMESTAMPTZ"}


def _test_functions(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    module_marked = any(
        isinstance(node, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in node.targets)
        and {n.id for n in ast.walk(node.value) if isinstance(n, ast.Name)} & MARKERS
        for node in tree.body
    )
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
            marked = module_marked or bool(
                {n.id for d in node.decorator_list for n in ast.walk(d) if isinstance(n, ast.Name)} & MARKERS
            )
            yield node, marked


def test_a_hook_waiting_for_for_update_is_marked_postgres_only():
    unmarked = []
    for path in sorted(TESTS.rglob("test_*.py")):
        if path.name == Path(__file__).name:
            continue
        for node, marked in _test_functions(path):
            # `"FOR UPDATE" in statement` / `not in statement`: a hook judging the rendered SQL.
            waits = any(
                isinstance(c, ast.Compare)
                and isinstance(c.left, ast.Constant) and isinstance(c.left.value, str) and "FOR UPDATE" in c.left.value
                and any(isinstance(op, ast.In | ast.NotIn) for op in c.ops)
                for c in ast.walk(node)
            )
            if waits and not marked:
                unmarked.append(f"{path.relative_to(TESTS)}::{node.name}")
    assert unmarked == [], (
        "SQLite never renders FOR UPDATE, so these hooks never run on the fast lane; mark them "
        f"ROW_LOCKS (tests/postgres_only.py): {unmarked}"
    )


def test_a_catalogue_open_that_logs_a_successful_call_is_marked_needs_its_own_connection():
    path = TESTS / "vehicle" / "test_catalogue_details_on_open.py"
    unmarked = []
    for node, marked in _test_functions(path):
        logs_a_success = any(
            isinstance(c, ast.Attribute) and c.attr == "SUCCESS"
            and isinstance(c.value, ast.Name) and c.value.id == "CallStatus"
            for c in ast.walk(node)
        )
        if logs_a_success and not marked:
            unmarked.append(node.name)
    assert unmarked == [], (
        "the call log commits inside _load_one's savepoint, which the SQLite lane's shared "
        f"connection cannot keep; mark these NEEDS_ITS_OWN_CONNECTION: {unmarked}"
    )


# KAN-1170: Postgres-only trigger statements, run straight from a test. The SQLite lane cannot
# parse them (`ALTER TABLE … DISABLE TRIGGER` is no SQLite syntax; it has no
# `session_replication_role`), so such a test fails there for no reason of its own. The two
# classes above did not cover it, which is how KAN-1141's reconciliation test went red there.
_POSTGRES_TRIGGER_SQL = ("DISABLE TRIGGER", "ENABLE TRIGGER", "SESSION_REPLICATION_ROLE")


def _module_skips_the_sqlite_lane(path: Path) -> bool:
    """A module-level `pytestmark = pytest.mark.skipif(...)` on the Postgres lane's own variable —
    the Postgres-only skip a whole file takes (`tests/test_postgres_test_isolation.py`); any other
    module-level skip is no answer here."""

    tree = ast.parse(path.read_text(encoding="utf-8"))
    return any(
        isinstance(node, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in node.targets)
        and any(isinstance(n, ast.Attribute) and n.attr == "skipif" for n in ast.walk(node.value))
        and any(
            isinstance(n, ast.Constant) and n.value == "DMS_TEST_DATABASE_URL" for n in ast.walk(node.value)
        )
        for node in tree.body
    )


def test_a_test_running_postgres_trigger_sql_is_marked_or_writes_past_the_refusal():
    unmarked = []
    for path in sorted(TESTS.rglob("test_*.py")):
        if path.parent.name == "architecture":
            continue  # the rulings scan such statements as text, they never run them
        if _module_skips_the_sqlite_lane(path):
            continue
        for node, marked in _test_functions(path):
            runs = any(
                isinstance(c, ast.Call)
                and isinstance(c.func, ast.Name) and c.func.id == "text"
                and any(
                    isinstance(a, ast.Constant) and isinstance(a.value, str)
                    and any(s in a.value.upper() for s in _POSTGRES_TRIGGER_SQL)
                    for a in c.args
                )
                for c in ast.walk(node)
            )
            if runs and not marked:
                unmarked.append(f"{path.relative_to(TESTS)}::{node.name}")
    assert unmarked == [], (
        "these tests run Postgres-only trigger SQL the SQLite lane cannot parse; write the refused row "
        "inside tests/append_only_support.py's past_the_refusal (it does nothing where there is no "
        f"trigger), or mark the test POSTGRES_SQL (tests/postgres_only.py): {unmarked}"
    )
