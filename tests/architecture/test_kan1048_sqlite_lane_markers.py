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
   — as a string or an f-string, through `text()`, `exec_driver_sql()` or a helper it calls
   (KAN-1215): SQLite cannot parse it. Such a test writes its refused row inside
   `tests/append_only_support.past_the_refusal`, or is marked (KAN-1170).
"""

import ast
import functools
from pathlib import Path

TESTS = Path(__file__).resolve().parents[1]
MARKERS = {"ROW_LOCKS", "POSTGRES_SQL", "NEEDS_ITS_OWN_CONNECTION", "SAVEPOINT_ROLLBACK", "TIMESTAMPTZ"}


@functools.cache
def _parsed(path: Path) -> ast.Module:
    """Each file is parsed once for the three checks (KAN-1215 reads every module under tests)."""
    return ast.parse(path.read_text(encoding="utf-8"))


def _tree(source: Path | ast.Module) -> ast.Module:
    return source if isinstance(source, ast.Module) else _parsed(source)


def _test_functions(path: Path | ast.Module):
    tree = _tree(path)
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


def _module_skips_the_sqlite_lane(path: Path | ast.Module) -> bool:
    """A module-level `pytestmark = pytest.mark.skipif(...)` on the Postgres lane's own variable —
    the Postgres-only skip a whole file takes (`tests/test_postgres_test_isolation.py`); any other
    module-level skip is no answer here."""

    tree = _tree(path)
    return any(
        isinstance(node, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in node.targets)
        and any(isinstance(n, ast.Attribute) and n.attr == "skipif" for n in ast.walk(node.value))
        and any(
            isinstance(n, ast.Constant) and n.value == "DMS_TEST_DATABASE_URL" for n in ast.walk(node.value)
        )
        for node in tree.body
    )


# KAN-1215: the statement in any shape a test can send it — a plain string or an f-string
# (`text(f"ALTER TABLE {t} DISABLE TRIGGER USER")`), through `text()`, `exec_driver_sql()` or a
# helper's argument (`_execute(url, "SET session_replication_role = replica")`) — and from a helper
# the test calls, in its own module or imported from another one under `tests/`. The one helper
# that runs it and is safe on SQLite is `past_the_refusal`: it does nothing where there is no
# trigger (it reads the dialect first).
_SAFE_HELPERS = {("tests.append_only_support", "past_the_refusal")}


def _is_trigger_sql(node: ast.AST) -> bool:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        written = node.value
    elif isinstance(node, ast.JoinedStr):
        written = "".join(v.value for v in node.values if isinstance(v, ast.Constant) and isinstance(v.value, str))
    else:
        return False
    return any(s in written.upper() for s in _POSTGRES_TRIGGER_SQL)


def _runs_trigger_sql(function: ast.AST) -> bool:
    """A string or f-string holding the statement, anywhere in the function's code — passed to
    `text()`, `exec_driver_sql()` or a helper, or put in a name first; never its docstring."""

    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(function)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        and node.body and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant)
    }
    return any(_is_trigger_sql(node) and id(node) not in docstrings for node in ast.walk(function))


def _module_name(path: Path, root: Path) -> str:
    return ".".join(path.relative_to(root.parent).with_suffix("").parts)


def _called_names(function: ast.AST, imported: dict[str, tuple[str, str]], modules: dict[str, str],
                  own_module: str) -> set[tuple[str, str]]:
    """The functions this one calls, as (module, name): its own module's by name, a name imported
    with `from tests.x import name [as alias]`, and `alias.name` for `import tests.x as alias` or
    `from tests import x`."""

    called: set[tuple[str, str]] = set()
    for node in ast.walk(function):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name):
            called.add(imported.get(node.func.id, (own_module, node.func.id)))
        elif isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
            module = modules.get(node.func.value.id)
            if module is not None:
                called.add((module, node.func.attr))
    return called


def unmarked_tests_running_trigger_sql(sources: dict[str, str | ast.Module]) -> list[str]:
    """`sources` maps a module name under `tests` («tests.x.test_y») to its code or its tree. The tests
    (`test_*` functions in `test_*` modules) that run Postgres-only trigger SQL — themselves or
    through a helper — and are neither marked nor in a module that skips the SQLite lane."""

    trees = {module: code if isinstance(code, ast.Module) else ast.parse(code) for module, code in sources.items()}
    functions: dict[tuple[str, str], ast.AST] = {}
    imports: dict[str, tuple[dict[str, tuple[str, str]], dict[str, str]]] = {}
    for module, tree in trees.items():
        names: dict[str, tuple[str, str]] = {}
        modules: dict[str, str] = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("tests"):
                for alias in node.names:
                    if f"{node.module}.{alias.name}" in trees:
                        modules[alias.asname or alias.name] = f"{node.module}.{alias.name}"
                    else:
                        names[alias.asname or alias.name] = (node.module, alias.name)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("tests.") and alias.asname:
                        modules[alias.asname] = alias.name
        imports[module] = (names, modules)
        for node in tree.body:
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                functions[(module, node.name)] = node
            elif isinstance(node, ast.ClassDef):
                for item in node.body:
                    if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef):
                        functions[(module, item.name)] = item

    calls = {key: _called_names(fn, *imports[key[0]], key[0]) for key, fn in functions.items()}
    runners = {key for key, fn in functions.items() if key not in _SAFE_HELPERS and _runs_trigger_sql(fn)}
    changed = True
    while changed:  # a helper calling a helper that runs it runs it too
        changed = False
        for key in functions.keys() - runners - _SAFE_HELPERS:
            if calls[key] & runners:
                runners.add(key)
                changed = True

    unmarked = []
    for module, tree in trees.items():
        if not module.rsplit(".", 1)[-1].startswith("test_") or _module_skips_the_sqlite_lane(tree):
            continue
        for node, marked in _test_functions(tree):
            if (module, node.name) in runners and not marked:
                unmarked.append(f"{module}::{node.name}")
    return unmarked


def _test_sources() -> dict[str, str | ast.Module]:
    return {
        _module_name(path, TESTS): _parsed(path)
        for path in sorted(TESTS.rglob("*.py"))
        # the rulings scan such statements as text, they never run them
        if "architecture" not in path.relative_to(TESTS).parts
    }


def test_a_test_running_postgres_trigger_sql_is_marked_or_writes_past_the_refusal():
    unmarked = unmarked_tests_running_trigger_sql(_test_sources())
    assert unmarked == [], (
        "these tests run Postgres-only trigger SQL the SQLite lane cannot parse; write the refused row "
        "inside tests/append_only_support.py's past_the_refusal (it does nothing where there is no "
        f"trigger), or mark the test POSTGRES_SQL (tests/postgres_only.py): {unmarked}"
    )


# KAN-1215: the guard is proved on probes — each shape it must catch, and the ones it must let be.
_PROBE_HEAD = "import pytest\nfrom sqlalchemy import text\nfrom tests.postgres_only import POSTGRES_SQL\n"


def _probe(body: str, **others: str) -> list[str]:
    return unmarked_tests_running_trigger_sql({"tests.x.test_probe": _PROBE_HEAD + body, **others})


def test_the_guard_catches_an_f_string():
    assert _probe(
        'def test_it(db):\n    t = "audit_event"\n    db.execute(text(f"ALTER TABLE {t} DISABLE TRIGGER USER"))\n'
    ) == ["tests.x.test_probe::test_it"]


def test_the_guard_catches_exec_driver_sql():
    assert _probe(
        'def test_it(conn):\n    conn.exec_driver_sql("SET session_replication_role = replica")\n'
    ) == ["tests.x.test_probe::test_it"]


def test_the_guard_catches_a_statement_passed_to_a_helper():
    # tests/integration/test_kan215_mail_migrations.py's shape: the helper runs `text(statement)`.
    assert _probe(
        "def _execute(url, *statements):\n    for s in statements:\n        run(text(s))\n\n"
        'def test_it(url):\n    _execute(url, "SET session_replication_role = replica")\n'
    ) == ["tests.x.test_probe::test_it"]


def test_the_guard_catches_a_helper_in_the_same_module():
    assert _probe(
        'def _quiet(db):\n    db.execute(text("ALTER TABLE contact ENABLE TRIGGER USER"))\n\n'
        "def _through(db):\n    _quiet(db)\n\n"
        "def test_it(db):\n    _through(db)\n"
    ) == ["tests.x.test_probe::test_it"]


def test_the_guard_catches_a_helper_imported_from_a_support_module():
    support = 'from sqlalchemy import text\n\ndef quiet(db, t):\n    db.execute(text(f"ALTER TABLE {t} DISABLE TRIGGER ALL"))\n'
    assert _probe(
        "from tests.y.support import quiet\n\ndef test_it(db):\n    quiet(db, 'contact')\n",
        **{"tests.y.support": support},
    ) == ["tests.x.test_probe::test_it"]
    assert _probe(
        "from tests.y import support\n\ndef test_it(db):\n    support.quiet(db, 'contact')\n",
        **{"tests.y.support": support},
    ) == ["tests.x.test_probe::test_it"]


def test_the_guard_lets_a_marked_test_past_the_refusal_and_a_docstring_be():
    assert _probe(
        '@POSTGRES_SQL\ndef test_marked(db):\n    db.execute(text("ALTER TABLE t DISABLE TRIGGER USER"))\n\n'
        'def test_docstring(db):\n    """Never runs `DISABLE TRIGGER` itself."""\n    db.execute(text("SELECT 1"))\n\n'
        "from tests.append_only_support import past_the_refusal\n\n"
        "def test_past_the_refusal(db):\n    with past_the_refusal(db, 'audit_event'):\n        pass\n",
        **{"tests.append_only_support": (TESTS / "append_only_support.py").read_text(encoding="utf-8")},
    ) == []
