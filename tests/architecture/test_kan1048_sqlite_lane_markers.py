"""KAN-1048: two tests went red on the SQLite fast lane for reasons `tests/postgres_only.py`
already names, because they were added without the marker their siblings carry. These checks
keep three classes marked as they are written (KAN-651: the lane stays usable, ADR-011: it
never counts as verification); the third since KAN-1170. A test is a module-level `test_*`
function or a `test_*` method of a `Test…` class (KAN-1218).

1. A test whose cursor hook judges the rendered SQL for «FOR UPDATE» waits for a statement
   SQLite never renders (its dialect drops the row-lock clause), so the hook never runs there.
2. In the catalogue-details-on-open suite, a test that asserts a successful provider call
   committed the gateway's call log inside `_load_one`'s per-detail savepoint: on the lane's
   one shared connection that commit ends the caller's transaction and the RELEASE fails («no
   such savepoint», KAN-90 / ADR-123).
3. A test that runs Postgres-only trigger SQL (`DISABLE TRIGGER`, `session_replication_role`)
   — as a string or an f-string, through `text()`, `exec_driver_sql()` or a helper it calls
   (KAN-1215), or through a fixture it uses (KAN-1218): SQLite cannot parse it. Such a test
   writes its refused row inside `tests/append_only_support.past_the_refusal`, or is marked
   (KAN-1170).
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


def _carries_a_marker(nodes) -> bool:
    return bool({n.id for node in nodes for n in ast.walk(node) if isinstance(n, ast.Name)} & MARKERS)


def _pytestmark(body: list[ast.stmt]) -> list[ast.expr]:
    """The values a module or class body assigns to `pytestmark`."""
    return [
        node.value
        for node in body
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in node.targets)
    ]


def _test_classes(body: list[ast.stmt], outer: tuple[ast.ClassDef, ...] = ()):
    """The `Test…` classes pytest collects from a body, nested ones too, each with the classes around it."""
    for node in body:
        if isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            yield (*outer, node)
            yield from _test_classes(node.body, (*outer, node))


def _test_functions(path: Path | ast.Module):
    """Every test pytest collects from a module — a module-level `test_*` function and a `test_*` method of
    a `Test…` class (KAN-1218) — as (its name in the module, its node, whether it is marked, the classes
    around it). A marker counts on the function, on a class around it, or in a `pytestmark` of the module
    or of a class around it."""

    tree = _tree(path)
    module_marked = _carries_a_marker(_pytestmark(tree.body))
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name.startswith("test_"):
            yield node.name, node, module_marked or _carries_a_marker(node.decorator_list), ()
    for classes in _test_classes(tree.body):
        class_marked = module_marked or any(
            _carries_a_marker(c.decorator_list) or _carries_a_marker(_pytestmark(c.body)) for c in classes
        )
        for node in classes[-1].body:
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name.startswith("test_"):
                name = ".".join(c.name for c in classes) + f".{node.name}"
                yield name, node, class_marked or _carries_a_marker(node.decorator_list), classes


def test_a_hook_waiting_for_for_update_is_marked_postgres_only():
    unmarked = []
    for path in sorted(TESTS.rglob("test_*.py")):
        if path.name == Path(__file__).name:
            continue
        for name, node, marked, _ in _test_functions(path):
            # `"FOR UPDATE" in statement` / `not in statement`: a hook judging the rendered SQL.
            waits = any(
                isinstance(c, ast.Compare)
                and isinstance(c.left, ast.Constant) and isinstance(c.left.value, str) and "FOR UPDATE" in c.left.value
                and any(isinstance(op, ast.In | ast.NotIn) for op in c.ops)
                for c in ast.walk(node)
            )
            if waits and not marked:
                unmarked.append(f"{path.relative_to(TESTS)}::{name}")
    assert unmarked == [], (
        "SQLite never renders FOR UPDATE, so these hooks never run on the fast lane; mark them "
        f"ROW_LOCKS (tests/postgres_only.py): {unmarked}"
    )


def test_a_catalogue_open_that_logs_a_successful_call_is_marked_needs_its_own_connection():
    path = TESTS / "vehicle" / "test_catalogue_details_on_open.py"
    unmarked = []
    for name, node, marked, _ in _test_functions(path):
        logs_a_success = any(
            isinstance(c, ast.Attribute) and c.attr == "SUCCESS"
            and isinstance(c.value, ast.Name) and c.value.id == "CallStatus"
            for c in ast.walk(node)
        )
        if logs_a_success and not marked:
            unmarked.append(name)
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
                  own_module: str, classes: dict[str, str], own_class: str | None) -> set[tuple[str, str]]:
    """The functions this one calls, as (module, name in the module): its own module's by name, a name
    imported with `from tests.x import name [as alias]`, `alias.name` for `import tests.x as alias` or
    `from tests import x`, and a method — `self.name` / `cls.name` in a class, `Class.name` from anywhere
    in the module — as «Class.name» (KAN-1218)."""

    called: set[tuple[str, str]] = set()
    for node in ast.walk(function):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name):
            called.add(imported.get(node.func.id, (own_module, node.func.id)))
        elif isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
            owner = node.func.value.id
            if owner in modules:
                called.add((modules[owner], node.func.attr))
            elif owner in {"self", "cls"} and own_class is not None:
                called.add((own_module, f"{own_class}.{node.func.attr}"))
            elif owner in classes:
                called.add((own_module, f"{classes[owner]}.{node.func.attr}"))
    return called


# KAN-1218: a test runs the fixtures it takes as parameters, those named in `usefixtures` (on it, its
# class or the module's `pytestmark`) or by `request.getfixturevalue("name")`, and every autouse fixture
# it can see — and, transitively, the fixtures those take. A test sees, nearest first, the fixtures of
# its classes (innermost first), of its module (a fixture imported into it counts), and of each
# `conftest.py` from its own package up to `tests/`. A fixture asking for its own name gets the next
# one out, as pytest overrides one.
_NOT_FIXTURES = {"self", "cls"}


def _fixture(node: ast.AST) -> tuple[str, bool] | None:
    """(the fixture's name, whether it is autouse) for a function decorated `@pytest.fixture`,
    `@pytest.fixture(...)`, `@fixture` or `@pytest_asyncio.fixture(...)`; None for any other function."""

    if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
        return None
    for decorator in node.decorator_list:
        target = decorator.func if isinstance(decorator, ast.Call) else decorator
        if not (
            (isinstance(target, ast.Name) and target.id == "fixture")
            or (isinstance(target, ast.Attribute) and target.attr == "fixture")
        ):
            continue
        name, autouse = node.name, False
        for keyword in decorator.keywords if isinstance(decorator, ast.Call) else []:
            if keyword.arg == "name" and isinstance(keyword.value, ast.Constant) and isinstance(keyword.value.value, str):
                name = keyword.value.value
            elif keyword.arg == "autouse" and isinstance(keyword.value, ast.Constant):
                autouse = keyword.value.value is True
        return name, autouse
    return None


def _usefixtures(nodes: list[ast.expr]) -> set[str]:
    """The names `pytest.mark.usefixtures("a", "b")` carries, anywhere in these expressions."""
    return {
        arg.value
        for node in nodes
        for call in ast.walk(node)
        if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == "usefixtures"
        for arg in call.args
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str)
    }


def _requested(function: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    """The fixtures a function asks for itself: its parameters, its `usefixtures`, its `getfixturevalue`."""
    arguments = function.args
    requested = {a.arg for a in [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs]} - _NOT_FIXTURES
    requested |= _usefixtures(function.decorator_list)
    requested |= {
        call.args[0].value
        for call in ast.walk(function)
        if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == "getfixturevalue"
        and call.args and isinstance(call.args[0], ast.Constant) and isinstance(call.args[0].value, str)
    }
    return requested


def _conftests_above(module: str, trees: dict[str, ast.Module]) -> list[str]:
    """The `conftest` modules whose fixtures a module sees, nearest first — not itself."""
    package = module.split(".")[:-1]
    found = []
    while package:
        conftest = ".".join([*package, "conftest"])
        if conftest != module and conftest in trees:
            found.append(conftest)
        package = package[:-1]
    return found


def unmarked_tests_running_trigger_sql(sources: dict[str, str | ast.Module]) -> list[str]:
    """`sources` maps a module name under `tests` («tests.x.test_y») to its code or its tree. The tests
    (`test_*` functions and `Test…` class methods in `test_*` modules) that run Postgres-only trigger
    SQL — themselves, through a helper, or through a fixture they use — and are neither marked nor in a
    module that skips the SQLite lane."""

    trees = {module: code if isinstance(code, ast.Module) else ast.parse(code) for module, code in sources.items()}
    # Keyed by (module, name in the module): «helper» for a module function, «Class.helper» for a method,
    # so neither hides the other (KAN-1218).
    functions: dict[tuple[str, str], ast.FunctionDef | ast.AsyncFunctionDef] = {}
    owner_class: dict[tuple[str, str], str | None] = {}
    # The fixtures each scope defines, by fixture name: a module («tests.x.test_y», None) or a class in it.
    scopes: dict[tuple[str, str | None], dict[str, tuple[str, str]]] = {}
    autouse: set[tuple[str, str]] = set()
    imports: dict[str, tuple[dict[str, tuple[str, str]], dict[str, str]]] = {}
    classes_of: dict[str, dict[str, str]] = {}

    def collect(module: str, body: list[ast.stmt], prefix: str | None) -> None:
        for node in body:
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                key = (module, f"{prefix}.{node.name}" if prefix else node.name)
                functions[key], owner_class[key] = node, prefix
                fixture = _fixture(node)
                if fixture is not None:
                    scopes.setdefault((module, prefix), {})[fixture[0]] = key
                    if fixture[1]:
                        autouse.add(key)
            elif isinstance(node, ast.ClassDef):
                qualname = f"{prefix}.{node.name}" if prefix else node.name
                if prefix is None:
                    classes_of[module][node.name] = qualname
                collect(module, node.body, qualname)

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
        classes_of[module] = {}
        collect(module, tree.body, None)

    # A fixture imported into a module is that module's fixture too (pytest collects it from there).
    for module, (names, _) in imports.items():
        for imported in names.values():
            fixture = _fixture(functions[imported]) if imported in functions else None
            if fixture is not None:
                scopes.setdefault((module, None), {}).setdefault(fixture[0], imported)
                if fixture[1]:
                    autouse.add(imported)

    calls = {
        key: _called_names(fn, *imports[key[0]], key[0], classes_of[key[0]], owner_class[key])
        for key, fn in functions.items()
    }
    runners = {key for key, fn in functions.items() if key not in _SAFE_HELPERS and _runs_trigger_sql(fn)}
    changed = True
    while changed:  # a helper calling a helper that runs it runs it too
        changed = False
        for key in functions.keys() - runners - _SAFE_HELPERS:
            if calls[key] & runners:
                runners.add(key)
                changed = True

    def runs_through_its_fixtures(module: str, classes: tuple[ast.ClassDef, ...], wanted: set[str]) -> bool:
        qualnames = [".".join(c.name for c in classes[: i + 1]) for i in range(len(classes))]
        visible = [scopes.get((module, q), {}) for q in reversed(qualnames)]
        visible += [scopes.get((module, None), {})]
        visible += [scopes.get((conftest, None), {}) for conftest in _conftests_above(module, trees)]

        def definitions(name: str) -> list[tuple[str, str]]:
            return [scope[name] for scope in visible if name in scope]

        pending = [d[0] for name in wanted if (d := definitions(name))]
        pending += [d[0] for scope in visible for name, key in scope.items() if key in autouse if (d := definitions(name))]
        seen: set[tuple[str, str]] = set()
        while pending:
            key = pending.pop()
            if key in seen:
                continue
            seen.add(key)
            if key in runners:
                return True
            fixture = _fixture(functions[key])
            own_name = fixture[0] if fixture else None
            for name in _requested(functions[key]):
                found = definitions(name)
                if name == own_name:  # an override asking for the fixture it overrides
                    found = found[found.index(key) + 1:] if key in found else []
                if found:
                    pending.append(found[0])
        return False

    unmarked = []
    for module, tree in trees.items():
        if not module.rsplit(".", 1)[-1].startswith("test_") or _module_skips_the_sqlite_lane(tree):
            continue
        module_uses = _usefixtures(_pytestmark(tree.body))
        for name, node, marked, classes in _test_functions(tree):
            if marked:
                continue
            uses = _requested(node) | module_uses
            for c in classes:
                uses |= _usefixtures(c.decorator_list) | _usefixtures(_pytestmark(c.body))
            if (module, name) in runners or runs_through_its_fixtures(module, classes, uses):
                unmarked.append(f"{module}::{name}")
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


# KAN-1218: the fixtures a test uses, the methods of a `Test…` class, and a method and a module function
# of one name, each proved on a probe.
_QUIET = 'db.execute(text("ALTER TABLE contact DISABLE TRIGGER USER"))'
_CONFTEST_HEAD = "import pytest\nfrom sqlalchemy import text\n"


def test_the_guard_follows_a_fixture_the_test_takes_as_a_parameter():
    assert _probe(
        f"@pytest.fixture\ndef quiet(db):\n    {_QUIET}\n    yield\n\n"
        "def test_it(quiet):\n    pass\n\n"
        "def test_without(db):\n    pass\n"
    ) == ["tests.x.test_probe::test_it"]


def test_the_guard_follows_a_fixture_named_in_usefixtures_or_by_getfixturevalue():
    assert _probe(
        f"@pytest.fixture(name='quiet')\ndef _quiet_fixture(db):\n    {_QUIET}\n\n"
        "@pytest.mark.usefixtures('quiet')\ndef test_named(db):\n    pass\n\n"
        "def test_asked(request):\n    request.getfixturevalue('quiet')\n"
    ) == ["tests.x.test_probe::test_named", "tests.x.test_probe::test_asked"]


def test_the_guard_follows_an_autouse_fixture_in_the_module_and_in_a_conftest_up_the_tree():
    assert _probe(
        f"@pytest.fixture(autouse=True)\ndef _quiet(db):\n    {_QUIET}\n\n"
        "def test_it():\n    pass\n"
    ) == ["tests.x.test_probe::test_it"]
    conftest = f"{_CONFTEST_HEAD}\n@pytest.fixture(autouse=True)\ndef _quiet(db):\n    {_QUIET}\n"
    assert _probe("def test_it():\n    pass\n", **{"tests.conftest": conftest}) == ["tests.x.test_probe::test_it"]
    assert _probe("def test_it():\n    pass\n", **{"tests.x.conftest": conftest}) == ["tests.x.test_probe::test_it"]
    # a conftest in a sibling package is not up the tree
    assert _probe("def test_it():\n    pass\n", **{"tests.y.conftest": conftest}) == []


def test_the_guard_follows_fixtures_through_fixtures_they_take():
    conftest = (
        f"{_CONFTEST_HEAD}\n@pytest.fixture\ndef quiet(db):\n    {_QUIET}\n\n"
        "@pytest.fixture\ndef seeded(quiet):\n    yield\n"
    )
    assert _probe(
        "@pytest.fixture\ndef order(seeded):\n    return 1\n\n"
        "def test_it(order):\n    pass\n",
        **{"tests.conftest": conftest},
    ) == ["tests.x.test_probe::test_it"]


def test_the_guard_resolves_a_fixture_as_pytest_overrides_it():
    conftest = f"{_CONFTEST_HEAD}\n@pytest.fixture\ndef db(engine):\n    {_QUIET}\n"
    # the module's own `db` hides the conftest's …
    assert _probe("@pytest.fixture\ndef db():\n    return 1\n\ndef test_it(db):\n    pass\n",
                  **{"tests.conftest": conftest}) == []
    # … unless it asks for the one it overrides
    assert _probe("@pytest.fixture\ndef db(db):\n    return db\n\ndef test_it(db):\n    pass\n",
                  **{"tests.conftest": conftest}) == ["tests.x.test_probe::test_it"]


def test_the_guard_lets_a_fixture_past_the_refusal_be():
    assert _probe(
        "from tests.append_only_support import past_the_refusal\n\n"
        "@pytest.fixture(autouse=True)\ndef _seeded(db):\n    with past_the_refusal(db, 'audit_event'):\n        yield\n\n"
        "def test_it():\n    pass\n",
        **{"tests.append_only_support": (TESTS / "append_only_support.py").read_text(encoding="utf-8")},
    ) == []


def test_the_guard_checks_the_methods_of_a_test_class():
    assert _probe(
        f"class TestIt:\n    def test_direct(self, db):\n        {_QUIET}\n\n"
        "    def test_clean(self, db):\n        pass\n\n"
        f"    class TestInner:\n        def test_nested(self, db):\n            {_QUIET}\n"
    ) == ["tests.x.test_probe::TestIt.test_direct", "tests.x.test_probe::TestIt.TestInner.test_nested"]
    assert _probe(
        f"class TestIt:\n    @pytest.fixture(autouse=True)\n    def _quiet(self, db):\n        {_QUIET}\n\n"
        "    def test_it(self):\n        pass\n\n"
        "def test_outside():\n    pass\n"
    ) == ["tests.x.test_probe::TestIt.test_it"]
    # a marker on the class or in its `pytestmark` covers its methods
    assert _probe(
        f"@POSTGRES_SQL\nclass TestDecorated:\n    def test_it(self, db):\n        {_QUIET}\n\n"
        f"class TestPytestmark:\n    pytestmark = POSTGRES_SQL\n\n    def test_it(self, db):\n        {_QUIET}\n"
    ) == []


def test_a_method_and_a_module_function_of_one_name_hide_neither():
    method_runs = (
        "def _seed(db):\n    pass\n\n"
        f"class TestIt:\n    def _seed(self, db):\n        {_QUIET}\n\n"
        "    def test_self(self, db):\n        self._seed(db)\n\n"
        "    def test_module(self, db):\n        _seed(db)\n"
    )
    assert _probe(method_runs) == ["tests.x.test_probe::TestIt.test_self"]
    function_runs = (
        f"def _seed(db):\n    {_QUIET}\n\n"
        "class Helpers:\n    def _seed(self, db):\n        pass\n\n"
        "def test_module(db):\n    _seed(db)\n\n"
        "def test_method(db):\n    Helpers._seed(None, db)\n"
    )
    assert _probe(function_runs) == ["tests.x.test_probe::test_module"]
