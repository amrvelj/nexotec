"""KAN-300: scripts/dev/check runs the migration lanes for every app/ file a
migration run loads — the models and everything they import, the app modules
the migrations import themselves, and the data files in those packages —
derived from alembic/env.py's and the migrations' imports rather than kept as
a list. The list missed app/core/enum_type.py, which env.py and every enum
column import.

KAN-732: an app/ change runs a lane whose pytest collects the SPA's
backend-reading twin. The config lane runs this file too.
"""

import importlib.machinery
import importlib.util
import json
import os
import pathlib
import subprocess
import sys

import pytest

_CHECK = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "dev" / "check"


@pytest.fixture(scope="module")
def check():
    loader = importlib.machinery.SourceFileLoader("dev_check", str(_CHECK))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("dev_check", loader))
    loader.exec_module(module)
    module.PY = sys.executable  # this interpreter has the app installed (CI has no .venv)
    return module


@pytest.mark.parametrize(
    "path",
    [
        "app/core/enum_type.py",  # env.py and every enum column
        "app/core/base.py",  # every model's base class
        "app/core/types.py",  # EncryptedString on contact.tax_id
        "app/contact/models/contact.py",
        "app/platform/reference_data_seed/__init__.py",  # imported by a migration only
        "app/platform/reference_data_seed/countries.csv",  # read by that migration
        "app/core/postal_codes.py",  # imported by a migration only
    ],
)
def test_a_file_the_migrations_load_runs_the_migration_lanes(check, path):
    assert "migrations" in check.lanes_for([path])


def test_an_app_file_the_migrations_do_not_load_does_not(check):
    assert check.lanes_for(["app/sales/api/contracts.py"]) == ["backend", "api-types"]


def test_the_derived_inputs_are_the_models_and_their_imports(check):
    inputs = check.migration_inputs()
    assert inputs is not None
    assert {"app/core/enum_type.py", "app/model_registry.py", "app/db.py", "app/core/config.py"} <= inputs
    assert all(path.startswith("app/") for path in inputs)
    assert "app/platform/reference_data_seed/countries.csv" in inputs  # a migration reads it
    assert not any("/api/" in path for path in inputs)


def test_when_the_inputs_cannot_be_derived_any_app_change_runs_the_lanes(check, monkeypatch):
    monkeypatch.setattr(check, "migration_inputs", lambda: None)
    assert "migrations" in check.lanes_for(["app/sales/api/contracts.py"])
    assert "migrations" not in check.lanes_for(["frontend/apps/dms/src/main.tsx"])


# KAN-732: the SPA's backend-reading twin (KAN-679). A backend-only change must run it, or a new
# refusal reason without its four sentences merges green and leaves main red. Narrowing the
# backend lane's patterns or its pytest selection would drop it silently; this fails instead.
# scripts/dev/check's config lane runs this file, so a diff touching only the check meets it.
_TWIN = "tests/test_frontend_knows_backend_refusals.py"


def test_an_app_change_runs_the_lane_that_collects_the_spa_refusal_twin(check):
    assert "backend" in check.lanes_for(["app/x.py"])
    collected = subprocess.run(
        [sys.executable, *check.backend_pytest(parallel=False), "--collect-only", "-p", "no:cacheprovider"],
        cwd=_CHECK.parents[2],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )
    assert collected.returncode == 0, collected.stdout[-2000:]
    assert any(line.startswith(_TWIN + "::") for line in collected.stdout.splitlines()), (
        f"the backend lane's pytest no longer collects {_TWIN}"
    )


# KAN-757 (4): the pin above collects with backend_pytest(); this one holds lane_backend to it, so a
# lane_backend that builds its own pytest list cannot slip past. The lane runs with its steps recorded.
def test_the_backend_lane_runs_pytest_with_exactly_backend_pytest(check, monkeypatch):
    ran: list[list[str]] = []
    monkeypatch.setattr(check, "step", lambda label, cmd, **kw: ran.append(list(cmd)) or True)
    monkeypatch.setattr(check, "ensure_postgres", lambda: True)
    monkeypatch.setattr(check, "recreate_db", lambda name: True)
    monkeypatch.setattr(check, "backend_selection", lambda: (None, "whole suite (no map)"))
    assert check.lane_backend(fast=False)
    pytest_runs = [cmd for cmd in ran if "pytest" in cmd]
    assert pytest_runs == [[check.PY, *check.backend_pytest()]], pytest_runs
    assert check.SELECTION == ["whole suite (no map)"]


# KAN-1075: a selection runs the same pytest over the modules it names, the plugin deselecting within
# them; --full never asks for one; a selection that fails runs the whole suite and says why.
def test_a_selection_runs_its_modules_and_full_never_selects(check, monkeypatch, tmp_path):
    ran: list[tuple[list[str], dict]] = []
    # never the checkout's own plan: a check running this test hands that file to its workers
    monkeypatch.setattr(check, "selection_plan_path", lambda: str(tmp_path / "plan.json"))
    monkeypatch.setattr(check, "step", lambda label, cmd, **kw: ran.append((list(cmd), kw.get("env") or {})) or True)
    monkeypatch.setattr(check, "ensure_postgres", lambda: True)
    monkeypatch.setattr(check, "recreate_db", lambda name: True)
    plan = {"modules": ["tests/test_frontend_knows_backend_refusals.py", "tests/sales/test_x.py"],
            "skip": ["tests/sales/test_x.py::test_b"]}
    monkeypatch.setattr(check, "backend_selection", lambda: (plan, "selected 2 test modules"))
    assert check.lane_backend(fast=False)
    cmd, env = next((c, e) for c, e in ran if "pytest" in c)
    assert cmd == [check.PY, *check.backend_pytest(), "-p", "tests.coverage_map_plugin", *plan["modules"]]
    assert env["NEXOTEC_TEST_SELECTION"] == str(tmp_path / "plan.json")
    with open(env["NEXOTEC_TEST_SELECTION"]) as fh:
        assert json.load(fh) == plan
    ran.clear()
    monkeypatch.setattr(check, "backend_selection", lambda: pytest.fail("--full asked for a selection"))
    assert check.lane_backend(fast=False, full=True)
    assert [c for c, _e in ran if "pytest" in c] == [[check.PY, *check.backend_pytest()]]
    assert check.SELECTION == ["whole suite (--full)"]


def test_a_selection_that_fails_runs_the_whole_suite(check, monkeypatch):
    def broken():
        raise RuntimeError("no git")

    monkeypatch.setattr(check, "coverage_map_module", broken)
    plan, note = check.backend_selection()
    assert plan is None and note == "whole suite (the selection failed: RuntimeError: no git)"


# KAN-530: a frontend-only diff never ran the backend tests that read the SPA's source
# (tests/architecture/test_no_vat_treatment_field.py among them), so a `vatTreatment` in
# frontend/ recorded a PASS locally. The cross-tree lane runs them when the backend lane does not.
# The other direction is the backend lane's: test_an_app_change_runs_the_lane_that_collects_... above.
def test_a_frontend_only_diff_runs_the_backend_tests_that_read_the_frontend(check):
    for path in ("frontend/apps/dms/src/modules/stock/x.tsx", "frontend/packages/ui-kit/src/x.ts"):
        lanes = check.lanes_for([path])
        assert "cross-tree" in lanes and "backend" not in lanes, (path, lanes)


def test_the_cross_tree_lane_is_left_out_when_the_backend_lane_runs(check):
    assert "cross-tree" not in check.lanes_for(["frontend/apps/dms/src/x.tsx", "tests/test_x.py"])
    assert "cross-tree" not in check.lanes_for(["app/x.py"])


def test_the_frontend_reading_tests_are_derived_and_collect(check):
    found = check.frontend_reading_tests()
    assert {
        "tests/architecture/test_no_vat_treatment_field.py",
        "tests/architecture/test_rule_globs_match_a_file.py",
        "tests/test_frontend_knows_backend_refusals.py",
        # reach frontend/ only through an imported path constant (DMS_SRC, DEFAULT_BUNDLES_DIR, LOCALES_DIR)
        "tests/test_refusal_reason_value_sites.py",
        "tests/platform/test_platform_ui_translations.py",
        "tests/test_locale_bundle_split.py",
    } <= set(found)
    assert all(path.startswith("tests/") and path.endswith(".py") for path in found)
    collected = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", *found],
        cwd=_CHECK.parents[2],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )
    assert collected.returncode == 0, collected.stdout[-2000:]


# KAN-705: a change to the budget script or its test re-runs the config lane, which runs it.
@pytest.mark.parametrize("path", ["scripts/rule_budget.py", "tests/test_rule_budget.py"])
def test_the_rule_budget_script_and_its_test_run_the_config_lane(check, path):
    assert "config" in check.lanes_for([path])


# KAN-822: the rule-glob guard runs in the config lane, and a diff that deletes or renames a
# tracked file selects it - a glob can only lose its last file that way.
def test_a_removed_file_runs_the_config_lane(check):
    assert "config" not in check.lanes_for(["frontend/apps/dms/src/x.tsx"])
    assert "config" in check.lanes_for(["frontend/apps/dms/src/x.tsx"], removed=["frontend/apps/dms/src/x.tsx"])


def test_removed_files_are_the_deleted_and_the_renamed_away(check, monkeypatch):
    name_status = "M\ta.py\nD\tgone.py\nR087\told/name.py\tnew/name.py\nA\tnew.py"
    monkeypatch.setattr(check, "git", lambda *args: "base" if args[0] == "merge-base" else name_status)
    assert check.removed_files() == ["gone.py", "old/name.py"]


def _repo_with_origin_main(tmp_path, files):
    """A git repository at tmp_path whose origin/main holds `files` ({path: text})."""

    def run(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    run("init", "-q", "-b", "main")
    run("config", "user.email", "t@example.invalid")
    run("config", "user.name", "t")
    for path, text in files.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(text)
    run("add", "-A")
    run("commit", "-q", "-m", "base")
    run("update-ref", "refs/remotes/origin/main", "HEAD")
    return run


# KAN-889: git lists only the new path of a rename, so a test moved out of tests/ ran no backend lane.
def test_a_rename_out_of_a_tree_selects_the_lane_of_the_tree_it_left(check, monkeypatch, tmp_path):
    run = _repo_with_origin_main(tmp_path, {"tests/test_moved.py": "def test_x():\n    assert True\n" * 3})
    (tmp_path / "docs").mkdir()
    run("mv", "tests/test_moved.py", "docs/test_moved.py")
    run("commit", "-q", "-m", "move")
    monkeypatch.setattr(check, "ROOT", str(tmp_path))
    files = check.changed_files()
    assert files == ["docs/test_moved.py", "tests/test_moved.py"]
    assert "backend" in check.lanes_for(files, check.removed_files())


def test_the_run_passes_the_removed_files_to_the_lane_choice(check, monkeypatch):
    monkeypatch.setattr(check, "removed_files", lambda: ["frontend/apps/dms/src/gone.tsx"])
    assert "config" in check.choose_lanes(["frontend/apps/dms/src/gone.tsx"], full=False)
    assert "cross-tree" not in check.choose_lanes([], full=True)


def _commands(check, monkeypatch, lane, **stubs):
    """The commands `lane` would run, in order, without running them."""
    ran = []
    monkeypatch.setattr(check, "step", lambda title, cmd, **kwargs: ran.append(list(cmd)) or True)
    for name, value in stubs.items():
        monkeypatch.setattr(check, name, value)
    assert lane()
    return ran


def test_the_config_lane_runs_the_rule_glob_guard(check, monkeypatch):
    ran = _commands(check, monkeypatch, check.lane_config)
    assert any("tests/architecture/test_rule_globs_match_a_file.py" in cmd and "--noconftest" in cmd for cmd in ran)


# KAN-341: the migrated schema is compared with the models after each migration path, as CI does.
# KAN-697: only the upgrade-from-main seed writes the party row (the round trip's downgrade would refuse it).
def test_the_migrations_lane_compares_the_schema_and_seeds_the_party_row_from_main_only(check, monkeypatch):
    ran = _commands(
        check,
        monkeypatch,
        check.lane_migrations,
        ensure_postgres=lambda: True,
        recreate_db=lambda name, drop=False: True,
        main_heads=lambda: ["abc123"],
        ci_downgrade_target=lambda: "d2f7b0e9c453",
    )
    text = [" ".join(cmd) for cmd in ran]
    seeds = [i for i, cmd in enumerate(text) if "seed_migration_smoke_test.py" in cmd]
    assert len(seeds) == 2
    assert "--upgrade-from-main" not in text[seeds[0]] and text[seeds[1]].endswith("--upgrade-from-main")
    diffs = [i for i, cmd in enumerate(text) if "tests.schema_diff_support" in cmd and cmd.endswith("--fail")]
    upgrades = [i for i, cmd in enumerate(text) if cmd.endswith("upgrade heads")]
    assert len(diffs) == 2, text
    # one right after the round trip's final upgrade, one after the upgrade from main's heads
    assert diffs[0] == upgrades[1] + 1 and diffs[1] > upgrades[2], text


# KAN-660: the throwaway settings name the environment, so app.main imports without a .env.
def test_app_main_imports_with_only_the_throwaway_settings(check, tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("DMS_")}
    env["PYTHONPATH"] = str(_CHECK.parents[2])
    out = subprocess.run(
        [sys.executable, "-c", check.DMS_ENV_DEFAULTS + "import app.main\nprint(os.environ['DMS_ENVIRONMENT'])"],
        cwd=tmp_path,  # no .env here
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )
    assert out.returncode == 0, out.stdout[-2000:]
    assert out.stdout.strip().splitlines()[-1] == "development"


# KAN-545: main's heads are read with the throwaway settings from a folder with no .env, and a
# failure prints alembic's error.
def test_the_heads_are_read_without_a_dotenv(check, monkeypatch, tmp_path):
    monkeypatch.setattr(check, "ENV", {k: v for k, v in check.ENV.items() if not k.startswith("DMS_")})
    heads = check.alembic_heads(str(_CHECK.parents[2] / "alembic.ini"), cwd=str(tmp_path))
    assert heads, "no heads read from a folder without .env"


def test_reading_the_heads_prints_the_error_it_hit(check, monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(
        check, "DMS_ENV_DEFAULTS", "import sys\nsys.stderr.write('settings-refused-545')\nsys.exit(1)\n"
    )
    assert check.alembic_heads(str(_CHECK.parents[2] / "alembic.ini"), cwd=str(tmp_path)) is None
    assert "settings-refused-545" in capsys.readouterr().out


# KAN-530: a tests/ file the SPA's tests read runs the frontend lane (the twin apiRefusal.test.ts checks).
def test_a_backend_file_the_spa_tests_read_runs_the_frontend_lane(check):
    read = check.backend_files_frontend_tests_read()
    assert "tests/test_frontend_knows_backend_refusals.py" in read
    assert all((_CHECK.parents[2] / path).exists() for path in read), read
    assert "frontend" in check.lanes_for(["tests/test_frontend_knows_backend_refusals.py"])


# KAN-999: api-types regenerates schema.d.ts first, alone - the frontend lane type-checks against it
# and backend tests read it; then the frontend lane runs beside the others, its output replayed whole.
def test_api_types_runs_first_then_the_frontend_lane_beside_the_others(check, tmp_path, capsys):
    import threading

    frontend_started = threading.Event()
    order: list[str] = []

    def backend():
        order.append("backend")
        print("backend says hello")
        # waits for the frontend lane: one after the other, this would time out and fail
        return frontend_started.wait(timeout=20)

    def api_types():
        order.append("api-types")
        print("api-types regenerated")
        return True

    def frontend():
        order.append("frontend")
        frontend_started.set()
        print("frontend checked")
        return True

    runners = {"backend": backend, "api-types": api_types, "frontend": frontend}
    log = tmp_path / "side.log"
    results = check.run_lanes(["backend", "api-types", "frontend"], runners, str(log))
    assert results == {"backend": True, "api-types": True, "frontend": True}
    assert order[0] == "api-types" and set(order[1:]) == {"backend", "frontend"}  # nothing reads it mid-write
    out = capsys.readouterr().out
    assert "backend says hello" not in log.read_text() and "frontend checked" in log.read_text()
    assert out.index("api-types regenerated") < out.index("backend says hello") < \
        out.index("==== output of frontend") < out.index("frontend checked")


def test_npm_ci_runs_once_before_the_lanes_never_beside_them(check, monkeypatch, tmp_path):
    """KAN-999: npm ci rewrites node_modules, which a backend test walks; it runs before the lanes
    start, once, and the frontend lane reuses its result."""
    fe = tmp_path / "frontend"
    (fe / "node_modules").mkdir(parents=True)
    (fe / "package-lock.json").write_text("{}")  # newer than the missing install marker
    ran: list[str] = []
    monkeypatch.setattr(check, "ROOT", str(tmp_path))
    monkeypatch.setattr(check, "_FRONTEND_INSTALLED", [])
    monkeypatch.setattr(check, "step", lambda title, cmd, **kw: ran.append(title) or True)
    assert check.frontend_install() and check.frontend_install()
    assert ran == ["npm ci (package-lock.json is newer than node_modules)"]
    assert check.lane_frontend()
    assert ran.count("npm ci (package-lock.json is newer than node_modules)") == 1 and "dms vitest" in ran
    source = _CHECK.read_text()
    main = source[source.index("def main(argv)"):]
    assert main.index("frontend_install()") < main.index("results = run_lanes(")


def test_a_side_lane_that_fails_or_crashes_is_a_fail(check, tmp_path, capsys):
    def boom():
        raise RuntimeError("lane crashed")

    results = check.run_lanes(["backend", "api-types", "frontend"],
                              {"backend": lambda: True, "api-types": lambda: False, "frontend": boom},
                              str(tmp_path / "side.log"))
    assert results == {"backend": True, "api-types": False, "frontend": False}
    assert "RuntimeError: lane crashed" in capsys.readouterr().out


def test_without_a_lane_to_run_beside_the_lanes_run_one_after_the_other(check, tmp_path):
    log = tmp_path / "side.log"
    assert check.run_lanes(["api-types", "frontend"], {"api-types": lambda: True, "frontend": lambda: True},
                           str(log)) == {"api-types": True, "frontend": True}
    assert not log.exists()


def test_a_step_in_a_side_lane_pipes_its_command_into_the_lane_log(check, tmp_path, capsys):
    out = check.LaneOutput(sys.stdout)
    log = tmp_path / "side.log"
    real = sys.stdout
    with open(log, "w") as fh:
        out.local.sink = fh
        sys.stdout = out
        try:
            assert check.step("echo", [sys.executable, "-c", "print('from the command')"])
        finally:
            sys.stdout = real
            out.local.sink = None
    assert "from the command" in log.read_text()
    assert "from the command" not in capsys.readouterr().out


def test_the_counts_are_recorded_in_lane_order(check, monkeypatch):
    monkeypatch.setattr(check, "COUNTS", ["dms vitest 9 passed", "pytest cross-tree 2 passed", "ui-kit vitest 3 passed",
                                          "pytest 5 passed"])
    assert check.ordered_counts() == ["pytest 5 passed", "pytest cross-tree 2 passed", "ui-kit vitest 3 passed",
                                      "dms vitest 9 passed"]


# KAN-1118: the pass records what each lane took and the load at the end, for the evidence trailer
def test_each_lane_records_its_seconds_and_the_seconds_field_lists_them_in_run_order(check, monkeypatch, tmp_path):
    clock = iter([100.0, 112.4, 200.0, 290.6])
    monkeypatch.setattr(check.time, "time", lambda: next(clock))
    check.SECONDS.clear()
    results = check.run_lanes(["config", "backend"], {"config": lambda: True, "backend": lambda: True},
                              str(tmp_path / "side.log"))
    assert results == {"config": True, "backend": True}
    assert check.SECONDS == {"config": 12, "backend": 91}
    assert check.seconds_field(["config", "backend", "frontend"], 958.4) == "config:12,backend:91,total:958"


def test_the_load_average_is_three_figures_or_nothing(check, monkeypatch):
    monkeypatch.setattr(check.os, "getloadavg", lambda: (4.123, 6.0, 7.689))
    assert check.load_average() == "4.12 6.00 7.69"

    def missing():
        raise OSError("no load average here")
    monkeypatch.setattr(check.os, "getloadavg", missing)
    assert check.load_average() == ""


@pytest.mark.parametrize("path", [
    "frontend/packages/ui-kit/src/shell/Sidebar.tsx",
    "frontend/apps/dms/src/layout/AppShell.tsx",
    "frontend/apps/dms/e2e-layout/sidebar.layout.ts",
    "frontend/apps/dms/playwright.layout.config.ts",
    "frontend/package-lock.json",  # the Playwright pin
])
def test_a_shell_or_layout_change_takes_the_layout_step(check, path):
    """KAN-986 (ADR-323): the layout lane runs in scripts/dev/check when what it guards changes."""
    assert check.layout_selected([path], full=False)


def test_other_frontend_changes_leave_the_layout_step_out_and_full_takes_it(check):
    assert not check.layout_selected(["frontend/apps/dms/src/modules/contact/ContactsListPage.tsx"], full=False)
    assert check.layout_selected([], full=True)


@pytest.mark.parametrize("taken", [True, False])
def test_the_frontend_lane_runs_the_layout_step_only_when_taken(check, monkeypatch, taken):
    ran: list[tuple[str, list[str]]] = []
    monkeypatch.setattr(check, "frontend_install", lambda: True)
    monkeypatch.setattr(check, "LAYOUT", {"run": taken})
    monkeypatch.setattr(check, "step", lambda title, cmd, **kw: ran.append((title, cmd)) or True)
    assert check.lane_frontend()
    layout = [cmd for title, cmd in ran if title == "dms layout"]
    assert layout == ([["npx", "playwright", "test", "-c", "playwright.layout.config.ts"]] if taken else [])
    if taken:  # after the unit lane, before the build
        titles = [title for title, _ in ran]
        assert titles.index("dms vitest") < titles.index("dms layout") < titles.index("dms vite build")


def test_main_sets_the_layout_step_from_the_lanes_and_the_diff(check):
    main = _CHECK.read_text()
    main = main[main.index("def main(argv)"):]
    assert 'LAYOUT["run"] = "frontend" in lanes and layout_selected(files, full)' in main
    assert main.index("choose_lanes(files, full)") < main.index('LAYOUT["run"]') < main.index("run_lanes(")


def test_the_nightly_frontend_job_runs_the_layout_lane():
    import yaml
    jobs = yaml.safe_load((_CHECK.parents[2] / ".github" / "workflows" / "test.yml").read_text())["jobs"]
    runs = [step.get("run", "") for step in jobs["frontend"]["steps"]]
    assert "npx playwright install --with-deps chromium" in runs
    assert runs.index("npx playwright install --with-deps chromium") < runs.index("npm run test:layout")


def test_bootstrap_provides_the_layout_lanes_browser():
    text = (_CHECK.parent / "bootstrap").read_text()
    assert "npx playwright install chromium" in text and "PLAYWRIGHT_BROWSERS_PATH" in text


# --- KAN-998 (ADR-154 as amended): a run carried across a clean merge of main


def _carry(check, monkeypatch, **plan):
    monkeypatch.setattr(check, "CARRY", dict({"from": "a" * 40, "to": "b" * 40, "static": False, "carried": [],
                                              "tests": {"modules": set(), "tests": set()},
                                              "data": {"tests": ["tests/parts/test_p.py::test_known"]}}, **plan))
    monkeypatch.setattr(check, "SELECTION", [])
    ran: list[tuple[str, list[str]]] = []
    monkeypatch.setattr(check, "step", lambda title, cmd, **kw: ran.append((title, cmd)) or True)
    monkeypatch.setattr(check, "ensure_postgres", lambda: True)
    monkeypatch.setattr(check, "recreate_db", lambda name, drop=False: True)
    return ran


def test_a_carried_run_with_nothing_both_sides_reach_runs_no_backend_step(check, monkeypatch):
    ran = _carry(check, monkeypatch)
    assert check.lane_backend(False) and ran == []
    assert check.SELECTION == ["carried across a merge of main: no backend test both sides reach"]


def test_a_carried_run_checks_the_whole_program_and_runs_only_the_shared_tests(check, monkeypatch, tmp_path):
    ran = _carry(check, monkeypatch, static=True,
                 tests={"modules": {"tests/sales/test_s.py"}, "tests": {"tests/parts/test_p.py::test_known"}})
    monkeypatch.setattr(check, "selection_plan_path", lambda: str(tmp_path / "plan.json"))
    assert check.lane_backend(False)
    titles = [title for title, _ in ran]
    assert titles[:3] == ["ruff (CI: ruff check app tests scripts)", "mypy (as a module; CI: mypy app scripts)",
                          "import-linter"], titles
    pytest_cmd = ran[-1][1]
    assert pytest_cmd[-2:] == ["tests/parts/test_p.py", "tests/sales/test_s.py"], pytest_cmd
    assert json.loads((tmp_path / "plan.json").read_text()) == {
        "modules": ["tests/parts/test_p.py", "tests/sales/test_s.py"], "skip": []}
    assert check.SELECTION[0].startswith("carried across a merge of main: selected 2 test modules")


def test_main_takes_the_merge_plan_only_without_full_or_fast_and_records_it(check):
    main = _CHECK.read_text()
    main = main[main.index("def main(argv)"):]
    assert "merge_plan = None if full or fast else merge_carry_plan()" in main
    assert main.index("choose_lanes(files, full)") < main.index("merge_carry_plan()") < main.index("run_lanes(")
    assert '"carried={} -> {}; lanes {}".format(CARRY["from"], CARRY["to"]' in main


def _merged_repo(tmp_path, main_file):
    """A ticket branch (app/parts) merged with main's new commit (`main_file`), origin/main fetched."""
    def git(*args, cwd=tmp_path / "w"):
        subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)
    git("init", "-q", "--bare", str(tmp_path / "o.git"), cwd=tmp_path)
    git("init", "-q", "-b", "main", str(tmp_path / "w"), cwd=tmp_path)
    for key, value in (("user.name", "t"), ("user.email", "t@example.invalid"), ("commit.gpgsign", "false")):
        git("config", key, value)
    git("remote", "add", "origin", str(tmp_path / "o.git"))
    work = tmp_path / "w"

    def commit(name, text):
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        (work / name).write_text(text)
        git("add", "-A")
        git("commit", "-q", "-m", name)
    commit("app/parts/stock.py", "x = 1\n")
    git("push", "-q", "origin", "main")
    git("switch", "-q", "-c", "ticket")
    commit("app/parts/stock.py", "x = 2\n")
    first_tree = subprocess.run(["git", "rev-parse", "HEAD^{tree}"], cwd=work, capture_output=True,
                                text=True, check=True).stdout.strip()
    git("switch", "-q", "main")
    commit(main_file, "y = 1\n")
    git("push", "-q", "origin", "main")
    git("switch", "-q", "ticket")
    git("merge", "-q", "--no-edit", "origin/main")
    return work, first_tree


class _FakeMap:
    """What merge_carry_plan reads from scripts/coverage_map.py: app/<context>/ reaches tests/<context>/."""
    TEST_MODULE = __import__("re").compile(r"^tests/.*test_[^/]*\.py$")

    def fetch_map(self, root):
        return {"commit": "c", "tests": []}, ""

    def usable(self, root, data):
        return 0, ""

    def checkout_repo(self, root, base, commit, frontend_reading_tests):
        out = subprocess.run(["git", "diff", "--name-only", base, "HEAD"], cwd=root, capture_output=True, text=True,
                             check=True)
        return type("Repo", (), {"changed": out.stdout.split(), "changed_since_map": []})()

    def select(self, data, repo):
        modules = {"tests/{0}/test_{0}.py".format(f.split("/")[1]) for f in repo.changed if f.startswith("app/")}
        return type("Sel", (), {"whole_suite": None, "modules": modules, "tests": set()})()

    def always_run_modules(self, root):
        return set()


@pytest.mark.parametrize("main_file, carried", [("app/sales/offer.py", True), ("frontend/a.ts", True)])
def test_the_merge_plan_reads_each_side_with_the_lane_choice_and_the_map(check, monkeypatch, tmp_path, main_file,
                                                                         carried):
    work, first_tree = _merged_repo(tmp_path, main_file)
    hooks = check.hooks_module()
    hooks.update_state(str(work), lambda st: st.update({"checks": {"result": "pass", "tree": first_tree}}))
    monkeypatch.setattr(check, "ROOT", str(work))
    monkeypatch.setattr(check, "coverage_map_module", _FakeMap)
    plan = check.merge_carry_plan()
    assert plan["carry"] is carried, plan
    assert plan["tests"] == {"modules": set(), "tests": set()}, plan  # parts and sales: no test both reach
    if main_file.startswith("app/"):  # both changed app/: each lane an app/ change chooses runs again
        assert set(plan["lanes"]) == {"backend", "migrations", "api-types"} and plan["static"], plan
    else:  # main touched only the frontend: every lane is one side's alone, nothing runs
        assert plan["lanes"] == [] and plan["carried"] == ["api-types", "backend", "frontend", "migrations"], plan


def test_a_failing_merge_plan_is_a_normal_run(check, monkeypatch):
    def boom():
        raise RuntimeError("no map module")
    monkeypatch.setattr(check, "coverage_map_module", boom)
    plan = check.merge_carry_plan()
    assert plan == {"carry": False, "reason": "the merge plan failed: RuntimeError: no map module"}
