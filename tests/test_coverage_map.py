"""KAN-1075 (ADR-354): the backend test selection of scripts/dev/check, read from a coverage map.

A small repository is recorded with real per-test coverage (the contexts pytest-cov and
tests/coverage_map_plugin.py write), turned into a map by scripts/coverage_map.py, and each rule of
the selection is tried against a diff of it: a change in a function body reaches the tests that ran
the file, a module-level change under app/ runs everything (app.main builds routes, the API schema
and the registries from it at import), one under scripts/ the modules importing it, a new module or
test support module what imports it, a migration the tests that name Alembic, and what the map
cannot answer runs everything.
The registry case is the one KAN-997's layer order missed (criterion 2): a sales provider called by
platform code at run time.
"""

from __future__ import annotations

import contextlib
import importlib.machinery
import importlib.util
import json
import pathlib
import shutil
import sqlite3
import subprocess
import sys
import textwrap
from collections.abc import Callable

import pytest

_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load(name: str, path: pathlib.Path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    sys.modules[name] = module  # dataclasses look their module up while it executes
    loader.exec_module(module)
    return module


cmap = _load("coverage_map_under_test", _ROOT / "scripts" / "coverage_map.py")
plugin = _load("coverage_map_plugin_under_test", _ROOT / "tests" / "coverage_map_plugin.py")

FILES = {
    ".gitignore": "__pycache__/\n",
    "app/__init__.py": "",
    "app/main.py": """\
        from app.registry import register
        from app.sales import api  # noqa: F401
        from app.sales.ownership import SalesProvider

        register(SalesProvider())
        """,
    "app/registry.py": """\
        PROVIDERS = []


        def register(provider):
            PROVIDERS.append(provider)


        def open_items():
            return [item for provider in PROVIDERS for item in provider.list_open()]
        """,
    "app/sales/__init__.py": "",
    "app/sales/offer.py": """\
        import functools

        RATE = 2


        def price(n):
            return n * RATE


        def label():
            "The label of an offer."
            return "offer"


        def build_table():
            return {"a": 1}


        TABLE = build_table()


        def shared_setup():
            return "seeded"


        @functools.lru_cache
        def catalogue():
            return ["x"]


        QUERY = '''
        SELECT 1
        # a line of the string, not a comment
        '''
        """,
    "app/sales/api.py": """\
        from app.sales.offer import price


        def route():
            return price(3)
        """,
    "app/sales/ownership.py": """\
        class SalesProvider:
            def list_open(self):
                return ["offer-1"]
        """,
    "app/sales/unused.py": """\
        def never():
            return 1
        """,
    "app/sales/rules.py": "LIMIT = 5\n",
    "app/sales/checks.py": """\
        from app.sales.rules import LIMIT


        def make(n):
            return n * LIMIT


        CHECKS = [make(1)]
        """,
    "scripts/limits.py": "LIMIT = 5\n",
    "scripts/report.py": """\
        from scripts.limits import LIMIT


        def report(n):
            return n * LIMIT
        """,
    "scripts/wired.py": """\
        from scripts.limits import LIMIT


        def make(n):
            return n * LIMIT


        CHECKS = [make(1)]
        """,
    "tests/tooling/test_report.py": "from scripts.report import report\n\n\ndef test_report():\n"
                                    "    assert report(1)\n",
    "app/platform/__init__.py": "",
    "app/platform/user.py": """\
        from app.registry import open_items


        def deactivate():
            return open_items()
        """,
    "tests/__init__.py": "",
    "tests/conftest.py": "import sys\n\nfrom tests import harness_support  # noqa: F401\n\n"
                         "NAMED = sys.modules.get(\"tests.named_support\")\n",
    "tests/harness_support.py": "X = 1\n",
    "tests/named_support.py": "Y = 1\n",
    "tests/sales/offer_support.py": "def an_offer():\n    return 1\n",
    "tests/migration_support.py": "from alembic import command\n",
    "tests/platform/test_upgrade.py": "from tests.migration_support import command\n\n\ndef test_up():\n"
                                      "    assert command\n",
    "tests/platform/test_migration_names.py": "def test_names():\n    assert 'alembic'\n",
    "tests/test_root.py": "def test_root():\n    assert True\n",
    "tests/sales/test_offer.py": "from app.sales.offer import RATE\nfrom tests.sales.offer_support import an_offer\n\n\n"
                                 "def test_price():\n    assert RATE and an_offer\n",
    "tests/sales/test_api.py": "from app.sales import api\n\n\ndef test_route():\n    assert api\n",
    "tests/platform/test_user.py": "from app.platform.user import deactivate\n\n\ndef test_deactivate():\n"
                                   "    assert deactivate\n",
    "tests/platform/test_reads_source.py": "import subprocess\n\n\ndef test_x():\n    assert subprocess\n",
}

# What each test ran, recorded as pytest-cov names it (`<nodeid>|run`); import time is context "".
RECORD = """\
import sys

import coverage

cov = coverage.Coverage(data_file=sys.argv[1], source=["app", "scripts"])
cov.start()
import app.main  # noqa: E402,F401  (context "": import time)
import app.sales.checks  # noqa: E402,F401
import app.platform.user as user  # noqa: E402
import app.sales.api as api  # noqa: E402
import app.sales.offer as offer  # noqa: E402
import scripts.report as report  # noqa: E402
import scripts.wired  # noqa: E402,F401

cov.switch_context("shared|session|")
offer.shared_setup()
for nodeid, call in [
    ("tests/sales/test_offer.py::test_price", lambda: offer.price(2)),
    ("tests/sales/test_offer.py::test_label", offer.label),
    ("tests/sales/test_offer.py::test_catalogue", offer.catalogue),
    ("tests/sales/test_api.py::test_route", api.route),
    ("tests/platform/test_user.py::test_deactivate", user.deactivate),
    ("tests/tooling/test_report.py::test_report", lambda: report.report(2)),
]:
    cov.switch_context(nodeid + "|run")
    call()
cov.switch_context("")
cov.stop()
cov.save()
"""


def _git(repo: pathlib.Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, check=True, stdout=subprocess.PIPE, text=True).stdout.strip()


@pytest.fixture()
def repo(tmp_path):
    for rel, text in FILES.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text))
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "config", "user.email", "t@example.invalid")
    _git(tmp_path, "config", "user.name", "t")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "base")
    _git(tmp_path, "update-ref", "refs/remotes/origin/main", "HEAD")
    data_file = tmp_path.parent / (tmp_path.name + ".coverage")
    recorded = subprocess.run([sys.executable, "-c", RECORD, str(data_file)], cwd=tmp_path, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, check=False)
    assert recorded.returncode == 0, recorded.stdout
    data = cmap.build([str(data_file)], str(tmp_path), _git(tmp_path, "rev-parse", "HEAD"))
    return tmp_path, data


def _edit(repo: pathlib.Path, rel: str, old: str, new: str) -> None:
    path = repo / rel
    text = path.read_text()
    assert old in text, (rel, old)
    path.write_text(text.replace(old, new, 1))


def _select(repo: pathlib.Path, data: dict):
    base = _git(repo, "rev-parse", "origin/main")
    return cmap.select(data, cmap.checkout_repo(str(repo), base, str(data["commit"])))


def test_the_map_records_which_tests_ran_each_file_and_what_ran_early(repo):
    _repo, data = repo
    tests = data["tests"]
    ran = {rel: {tests[i] for i in entry["tests"]} for rel, entry in data["files"].items()}
    assert ran["app/sales/offer.py"] == {
        "tests/sales/test_offer.py::test_price", "tests/sales/test_offer.py::test_label",
        "tests/sales/test_offer.py::test_catalogue", "tests/sales/test_api.py::test_route"}
    assert ran["app/sales/ownership.py"] == {"tests/platform/test_user.py::test_deactivate"}
    # build_table ran at import, shared_setup in a session-wide fixture; price only inside tests
    assert set(data["files"]["app/sales/offer.py"]["import"]) == {"build_table", "shared_setup"}
    assert "register" in data["files"]["app/registry.py"]["import"]


def _keep_only(source: pathlib.Path, target: pathlib.Path, keep: Callable[[str], bool]) -> str:
    """A copy of a recording with the lines of some contexts only: what one part of the night records."""
    shutil.copy(source, target)
    with contextlib.closing(sqlite3.connect(target)) as con, con:
        for cid, context in con.execute("SELECT id, context FROM context").fetchall():
            if not keep(context):
                con.execute("DELETE FROM line_bits WHERE context_id = ?", (cid,))
                con.execute("DELETE FROM context WHERE id = ?", (cid,))
    return str(target)


def test_a_map_from_the_nights_parts_is_the_map_of_one_run(repo, tmp_path_factory):
    """KAN-1661: each part records its own modules, import time in every part. A fixture shared by a folder
    may run in one part and serve tests that ran in another."""
    root, _map = repo
    whole = root.parent / (root.name + ".coverage")
    with contextlib.closing(sqlite3.connect(whole)) as con, con:
        row = con.execute("SELECT file_id, numbits FROM line_bits JOIN file ON file.id = file_id "
                          "WHERE path LIKE '%/app/platform/user.py'").fetchone()
        shared = con.execute("INSERT INTO context (context) VALUES ('shared|package|tests/sales')").lastrowid
        con.execute("INSERT INTO line_bits (file_id, context_id, numbits) VALUES (?, ?, ?)", (row[0], shared, row[1]))
    parts = tmp_path_factory.mktemp("parts")
    first = _keep_only(whole, parts / "1", lambda c: not c.startswith("tests/sales/test_offer.py"))
    second = _keep_only(whole, parts / "2", lambda c: c.startswith("tests/sales/test_offer.py") or c == "")
    one = cmap.build([str(whole)], str(root), "c0")
    assert cmap.build([first, second], str(root), "c0") == cmap.build([second, first], str(root), "c0") == one
    ran = {one["tests"][i] for i in one["files"]["app/platform/user.py"]["tests"]}
    assert {"tests/sales/test_offer.py::test_price", "tests/sales/test_api.py::test_route"} <= ran
    with pytest.raises(ValueError, match="holds no file under"):
        cmap.build([first], str(parts), "c0")


def test_a_body_change_runs_the_tests_that_ran_the_file(repo):
    root, data = repo
    _edit(root, "app/sales/offer.py", 'return "offer"', 'return "Offerte"')
    sel = _select(root, data)
    assert sel.whole_suite is None
    assert sel.tests == {"tests/sales/test_offer.py::test_price", "tests/sales/test_offer.py::test_label",
                         "tests/sales/test_offer.py::test_catalogue", "tests/sales/test_api.py::test_route"}
    assert "tests/platform/test_user.py" not in sel.modules
    # always: the root tests and a module reading what coverage cannot see
    assert {"tests/test_root.py", "tests/platform/test_reads_source.py"} <= sel.modules


def test_a_provider_called_through_a_registry_runs_the_test_that_called_it(repo):
    """Criterion 2: a planted break in the sales provider selects the platform test that reaches it
    only at run time, through the registry app.main filled - the case KAN-997 missed."""
    root, data = repo
    _edit(root, "app/sales/ownership.py", 'return ["offer-1"]', "raise RuntimeError('planted')")
    sel = _select(root, data)
    assert sel.whole_suite is None
    assert sel.tests == {"tests/platform/test_user.py::test_deactivate"}


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("RATE = 2", "RATE = 3"),  # a constant
        ("def price(n):", "def price(n=1):"),  # a signature: FastAPI reads it into the route and its dependencies
        ('"The label of an offer."', '"An offer\'s label."'),  # a docstring: the API schema's description
        ("# a line of the string, not a comment", "# another line of the string"),  # a `#` line inside a string
    ],
)
def test_a_module_level_change_under_app_runs_the_whole_suite(repo, old, new):
    """ADR-354: app.main builds the routes, the API schema and the registries from module-level
    definitions at import, outside any test, so a test reading them is never credited to the file."""
    root, data = repo
    _edit(root, "app/sales/offer.py", old, new)
    sel = _select(root, data)
    assert sel.whole_suite and "app/sales/offer.py changed outside a function body" in sel.whole_suite, sel.whole_suite


def test_a_module_level_change_under_scripts_runs_the_tests_of_every_module_importing_it(repo):
    root, data = repo
    _edit(root, "scripts/report.py", "from scripts.limits import LIMIT", "from scripts.limits import LIMIT\n\nUNIT = 1")
    sel = _select(root, data)
    assert sel.whole_suite is None, sel.whole_suite
    assert sel.tests == {"tests/tooling/test_report.py::test_report"}
    assert "tests/tooling/test_report.py" in sel.modules and "tests/sales/test_offer.py" not in sel.modules


def test_a_comment_changes_no_test(repo):
    root, data = repo
    _edit(root, "app/sales/offer.py", "RATE = 2", "# the rate, per item\n\nRATE = 2")
    _edit(root, "app/sales/offer.py", "    return n * RATE", "    # doubled\n    return n * RATE")
    sel = _select(root, data)
    assert sel.whole_suite is None and sel.tests == set()


@pytest.mark.parametrize(
    ("rel", "old", "new", "reason"),
    [
        ("app/sales/offer.py", 'return {"a": 1}', 'return {"a": 2}', "build_table ran at import"),
        ("app/sales/offer.py", 'return "seeded"', 'return "seeded twice"', "shared_setup ran at import time or in a"),
        ("app/sales/offer.py", 'return ["x"]', 'return ["y"]', "@lru_cache"),
        ("app/sales/unused.py", "return 1", "return 2", "the map has never seen it"),
        ("tests/conftest.py", "", "X = 1\n", "the test harness"),
        ("tests/harness_support.py", "X = 1", "X = 2", "tests/conftest.py loads or names it"),
        ("tests/named_support.py", "Y = 1", "Y = 2", "tests/conftest.py loads or names it"),
        ("app/main.py", "register(SalesProvider())", "register(SalesProvider())\nregister(SalesProvider())",
         "a composition root"),
        ("app/sales/rules.py", "LIMIT = 5", "LIMIT = 6", "changed outside a function body"),
        # a function that ran at import reads what changed: in a module importing it, or in the module itself
        ("scripts/limits.py", "LIMIT = 5", "LIMIT = 6", "scripts/wired.py ran make at import time"),
        ("scripts/wired.py", "CHECKS = [make(1)]", "CHECKS = [make(2)]", "scripts/wired.py ran make at import time"),
        # a new route: its decorator is a module-level change (KAN-1152: no route rule of its own)
        ("app/sales/api.py", "def route():", "@router.get(\"/x\")\ndef route():", "changed outside a function body"),
    ],
)
def test_what_the_map_cannot_answer_runs_the_whole_suite(repo, rel, old, new, reason):
    root, data = repo
    if old:
        _edit(root, rel, old, new)
    else:
        (root / rel).write_text(new)
    sel = _select(root, data)
    assert sel.whole_suite and reason in sel.whole_suite, sel.whole_suite


@pytest.mark.parametrize(
    ("rel", "reason"),
    [
        ("app/core/thing.py", "app/core"),
        ("app/sales/rates.csv", "data file"),
        ("pyproject.toml", "dependencies"),
        ("tests/fixtures/data.json", "the test harness"),
    ],
)
def test_core_data_files_and_dependencies_run_the_whole_suite(repo, rel, reason):
    root, data = repo
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_text("x = 1\n")
    sel = _select(root, data)
    assert sel.whole_suite and reason in sel.whole_suite, sel.whole_suite


def test_a_new_plain_function_is_a_change_to_its_own_file(repo):
    root, data = repo
    _edit(root, "app/sales/offer.py", "def label():", "def discount(n):\n    return n - 1\n\n\ndef label():")
    sel = _select(root, data)
    assert sel.whole_suite is None
    assert "tests/sales/test_offer.py::test_price" in sel.tests
    assert "tests/sales/test_offer.py" not in sel.modules  # not module level: importers are not followed


@pytest.mark.parametrize(
    "extra",
    [
        {"tests/sales/test_star.py": "from app.sales.offer import *  # noqa: F403\n"},  # a star import
        {"app/platform/lookup.py": "import sys\n\n\ndef find(name):\n    return sys.modules[name]\n"},
    ],
)
def test_a_new_function_is_module_level_where_more_than_its_name_reaches_it(repo, extra):
    root, data = repo
    for rel, text in extra.items():
        (root / rel).write_text(text)
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "the lookup is on main")
    _git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    _edit(root, "app/sales/offer.py", "def label():", "def discount(n):\n    return n - 1\n\n\ndef label():")
    sel = _select(root, data)
    assert sel.whole_suite and "changed outside a function body" in sel.whole_suite, sel.whole_suite


def test_a_decorated_or_rebinding_new_function_is_module_level(repo):
    root, data = repo
    _edit(root, "app/sales/offer.py", "def label():", "@functools.wraps(price)\ndef discount(n):\n    return n\n\n\n"
          "def label():")
    assert "changed outside a function body" in (_select(root, data).whole_suite or "")
    _git(root, "checkout", "-q", "--", ".")
    _edit(root, "app/sales/offer.py", "RATE = 2", "RATE = 2\n\n\ndef functools():\n    return 1")
    assert "changed outside a function body" in (_select(root, data).whole_suite or "")  # rebinds an imported name


def test_a_route_registered_in_a_function_body_selects_like_any_body_change(repo):
    """KAN-1152 (ADR-354 amended): a route line is no reason of its own to run every test - the
    always-run guard tests/architecture/test_no_route_shadows_another.py fails on a capture. A
    router wired inside a function body reaches the tests that ran the file."""
    root, data = repo
    _edit(root, "app/sales/api.py", "    return price(3)", "    router.include_router(other)\n    router.add_api_route(\"/x\", route)\n"
          "    return price(3)")
    sel = _select(root, data)
    assert sel.whole_suite is None, sel.whole_suite
    assert "tests/sales/test_api.py::test_route" in sel.tests


def test_a_new_module_runs_the_tests_of_what_imports_it(repo):
    root, data = repo
    (root / "app/sales/discount.py").write_text("OFF = 1\n")
    sel = _select(root, data)
    assert sel.whole_suite is None and sel.tests == set()  # nothing imports it yet: no test reaches it
    # imported inside a function body: the importer's body changed, and the new module is reached through it
    _edit(root, "app/sales/api.py", "    return price(3)", "    from app.sales.discount import OFF\n\n"
          "    return price(3) - OFF")
    sel = _select(root, data)
    assert sel.whole_suite is None, sel.whole_suite
    assert "tests/sales/test_api.py::test_route" in sel.tests and "tests/sales/test_api.py" in sel.modules
    assert "tests/platform/test_user.py::test_deactivate" not in sel.tests
    # imported at module level: that import is a module-level change under app/, so everything runs
    _git(root, "checkout", "-q", "--", ".")
    _edit(root, "app/sales/api.py", "from app.sales.offer import price", "from app.sales.discount import OFF\n"
          "from app.sales.offer import price")
    assert "app/sales/api.py changed outside a function body" in (_select(root, data).whole_suite or "")


def test_a_new_module_runs_the_whole_suite_where_app_imports_by_a_computed_name(repo):
    root, data = repo
    (root / "app/sales/discount.py").write_text("OFF = 1\n")
    (root / "app/platform/plugins.py").write_text("import importlib\n\n\ndef load(name):\n"
                                                  "    return importlib.import_module(name)\n")
    sel = _select(root, data)
    assert sel.whole_suite and "imports modules by a computed name" in sel.whole_suite, sel.whole_suite


def test_a_test_support_module_runs_the_test_modules_importing_it(repo):
    root, data = repo
    _edit(root, "tests/sales/offer_support.py", "return 1", "return 2")
    sel = _select(root, data)
    assert sel.whole_suite is None
    assert "tests/sales/test_offer.py" in sel.modules and "tests/sales/test_api.py" not in sel.modules


def test_a_migration_runs_the_test_modules_that_name_alembic(repo):
    root, data = repo
    (root / "alembic/versions").mkdir(parents=True)
    (root / "alembic/versions/a1_kan1_x.py").write_text("revision = 'a1'\n")
    sel = _select(root, data)
    assert sel.whole_suite is None, sel.whole_suite
    # by name, and through a support module that imports Alembic
    assert {"tests/platform/test_migration_names.py", "tests/platform/test_upgrade.py"} <= sel.modules
    assert "tests/sales/test_offer.py" not in sel.modules and sel.tests == set()


def test_a_migration_runs_the_whole_suite_once_conftest_runs_alembic(repo):
    root, data = repo
    (root / "tests/conftest.py").write_text("from alembic import command  # noqa: F401\n")
    _git(root, "commit", "-qam", "conftest runs alembic")
    _git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    (root / "alembic.ini").write_text("[alembic]\n")
    sel = _select(root, data)
    assert sel.whole_suite and "tests/conftest.py runs Alembic" in sel.whole_suite, sel.whole_suite


def test_a_deleted_module_runs_the_tests_of_a_module_still_importing_it(repo):
    root, data = repo
    (root / "scripts/report.py").unlink()
    sel = _select(root, data)
    assert sel.whole_suite is None, sel.whole_suite
    assert "tests/tooling/test_report.py" in sel.modules
    (root / "app/sales/offer.py").unlink()  # under app/: module level, so everything runs
    assert "app/sales/offer.py changed outside a function body" in (_select(root, data).whole_suite or "")


def test_a_changed_test_module_runs_whole(repo):
    root, data = repo
    _edit(root, "tests/platform/test_user.py", "assert deactivate", "assert deactivate()")
    sel = _select(root, data)
    assert "tests/platform/test_user.py" in sel.modules and sel.tests == set()


def test_the_plan_leaves_out_only_tests_the_map_knows(repo):
    root, data = repo
    _edit(root, "app/sales/api.py", "return price(3)", "return price(4)")
    sel = _select(root, data)
    plan = cmap.selection_plan(data, sel)
    assert "tests/sales/test_api.py" in plan["modules"]
    assert plan["skip"] == []  # test_api's one known test is selected
    sel.tests = {"tests/sales/test_offer.py::test_price"}
    sel.modules = set()
    plan = cmap.selection_plan(data, sel)
    assert plan == {"modules": ["tests/sales/test_offer.py"],
                    "skip": ["tests/sales/test_offer.py::test_catalogue", "tests/sales/test_offer.py::test_label"]}
    assert cmap.describe(data, sel, 3).startswith("selected 1 test modules, 2 known tests left out (map ")


def test_a_map_off_heads_history_or_too_old_is_not_used(repo):
    root, data = repo
    assert cmap.usable(str(root), data) == (0, "")
    assert "not on HEAD's history" in cmap.usable(str(root), dict(data, commit="0" * 40))[1]
    for n in range(cmap.MAX_AGE + 1):
        _git(root, "commit", "-q", "--allow-empty", "-m", str(n))
    _git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    behind, problem = cmap.usable(str(root), data)
    assert behind == cmap.MAX_AGE + 1 and "commits of main old" in problem


def test_the_map_round_trips_and_a_foreign_blob_is_refused(repo, tmp_path):
    _root, data = repo
    path = tmp_path / "map.json.gz"
    cmap.dump(data, str(path))
    assert cmap.loads(path.read_bytes()) == data
    assert cmap.loads(b"not gzip") is None
    assert cmap.loads(__import__("gzip").compress(json.dumps(dict(data, version=99)).encode())) is None


def test_a_wide_fixture_is_labelled_for_every_test_it_serves():
    assert plugin.shared_context("session", "tests/sales/test_offer.py::test_price") == "shared|session|"
    assert plugin.shared_context("module", "tests/sales/test_offer.py::test_price") == \
        "shared|module|tests/sales/test_offer.py"
    assert plugin.shared_context("package", "tests/sales/test_offer.py::test_price") == "shared|package|tests/sales"
    assert cmap._context_kind("shared|module|tests/sales/test_offer.py") == ("path", "tests/sales/test_offer.py")
    assert cmap._context_kind("shared|package|tests/sales") == ("path", "tests/sales/")
    assert cmap._context_kind("tests/x.py::test_a[a|b]|setup") == ("test", "tests/x.py::test_a[a|b]")
    assert cmap._context_kind("") == ("import", "")


def test_the_plugin_deselects_only_what_the_plan_leaves_out(tmp_path, monkeypatch):
    class Item:
        def __init__(self, nodeid):
            self.nodeid = nodeid

    deselected: list[str] = []

    class Hook:
        def pytest_deselected(self, items):
            deselected.extend(i.nodeid for i in items)

    class Config:
        hook = Hook()

    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"modules": ["tests/a.py"], "skip": ["tests/a.py::test_b"]}))
    items = [Item("tests/a.py::test_a"), Item("tests/a.py::test_b"), Item("tests/a.py::test_new")]
    monkeypatch.delenv(plugin.SELECTION_ENV, raising=False)
    plugin.pytest_collection_modifyitems(Config(), items)
    assert len(items) == 3  # no plan: nothing deselected
    monkeypatch.setenv(plugin.SELECTION_ENV, str(plan))
    plugin.pytest_collection_modifyitems(Config(), items)
    assert [i.nodeid for i in items] == ["tests/a.py::test_a", "tests/a.py::test_new"]
    assert deselected == ["tests/a.py::test_b"]


def test_the_real_suites_always_run_set_holds_the_spa_twin_and_the_rulings():
    found = cmap.always_run_modules(str(_ROOT))
    assert "tests/test_frontend_knows_backend_refusals.py" in found  # KAN-732's twin
    assert "tests/architecture/test_no_vat_treatment_field.py" in found
    # KAN-1152: what lets a route change select like any other line - the shadowing guard always runs
    assert "tests/architecture/test_no_route_shadows_another.py" in found
    assert all(cmap.TEST_MODULE.match(rel) for rel in found)


def test_the_nightly_job_records_the_map_and_a_job_of_its_own_publishes_it():
    import yaml

    jobs = yaml.safe_load((_ROOT / ".github" / "workflows" / "test.yml").read_text(encoding="utf-8"))["jobs"]
    # KAN-1661: every part records its own tests, `postgres` makes one map of all of them
    pytest_run = next(step["run"] for step in jobs["postgres-part"]["steps"]
                      if step.get("run", "").startswith("pytest -n auto"))
    runs = [step.get("run", "") for step in jobs["postgres"]["steps"]]
    for arg in ("-p tests.coverage_map_plugin", "--cov=app", "--cov=scripts", "--cov-context=test"):
        assert arg in pytest_run
    assert any("scripts/coverage_map.py build parts/*/coverage.sqlite" in run for run in runs)
    # write access in the one job that runs none of the repository's code
    publish = jobs["coverage-map"]
    assert publish["needs"] == "postgres" and publish["permissions"] == {"contents": "write"}
    assert publish["if"] == "${{ github.ref == 'refs/heads/main' }}"  # a branch dispatch keeps main's map
    assert not any(step.get("uses", "").startswith("actions/checkout@") for step in publish["steps"])
    assert "HEAD:refs/heads/" + cmap.MAP_BRANCH in publish["steps"][-1]["run"]
    assert all(job.get("permissions", {}).get("contents") != "write" for name, job in jobs.items()
               if name != "coverage-map")
