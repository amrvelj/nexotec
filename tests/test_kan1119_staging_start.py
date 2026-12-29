"""KAN-1119: staging's start-up scripts run in one interpreter (scripts/staging_start.py).

What the start command guaranteed before stays pinned here: the scripts in the same order
with the same arguments (and since KAN-1335 the number ranges' take-over before them), after `alembic upgrade heads` and before uvicorn, and a script that fails
never stops the next one or the start (each one's `|| true`)."""

from __future__ import annotations

import pathlib
import sys
from collections.abc import Sequence

import pytest
import yaml

from scripts import staging_start
from scripts.staging_start import Step

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _staging_start_command() -> str:
    blueprint = yaml.safe_load((ROOT / "render.yaml").read_text())
    (service,) = [s for s in blueprint["services"] if s["name"] == "dms-staging"]
    return service["startCommand"]


def test_the_start_command_migrates_then_runs_the_scripts_then_uvicorn():
    parts = [part.strip() for part in _staging_start_command().split("&&")]

    assert parts == [
        "alembic upgrade heads",
        "(python scripts/staging_start.py || true)",
        "uvicorn app.main:app --host 0.0.0.0 --port $PORT",
    ]


def test_the_runner_runs_the_scripts_in_their_order_with_their_arguments():
    assert staging_start.STEPS == (
        Step("continue_contract_and_stock_number_ranges.py", ("--commit",)),
        Step("seed_staging_demo.py"),
        Step("retire_staging_shared_demo_user.py", ("--commit",)),
        Step("seed_test_betrieb.py"),
        Step("backfill_open_deal_margins.py", ("--commit",)),
        Step("backfill_pending_contract_reservations.py", ("--commit",)),
        Step("backfill_group_vehicle.py", ("--commit",)),
        Step("check_stored_objects.py"),
    )
    for step in staging_start.STEPS:
        assert (ROOT / "scripts" / step.script).is_file(), step.script


def test_a_failing_script_never_stops_the_next_one_or_the_start(capsys):
    ran: list[tuple[str, tuple[str, ...]]] = []
    outcomes = {"a.py": 1, "b.py": "raise", "c.py": 0}

    def fake_run(path: pathlib.Path, args: Sequence[str]) -> int:
        ran.append((path.name, tuple(args)))
        outcome = outcomes[path.name]
        if outcome == "raise":
            return staging_start.run_script(pathlib.Path("/nonexistent/b.py"), args)
        return int(outcome)

    status = staging_start.main(
        steps=(Step("a.py"), Step("b.py", ("--x",)), Step("c.py")),
        scripts_dir=pathlib.Path("/scripts"),
        run=fake_run,
    )

    assert status == 0
    assert ran == [("a.py", ()), ("b.py", ("--x",)), ("c.py", ())]
    out = capsys.readouterr().out
    assert "a.py exited 1" in out and "b.py exited 1" in out and "c.py exited 0" in out


def _script(tmp_path: pathlib.Path, name: str, body: str) -> pathlib.Path:
    path = tmp_path / name
    path.write_text(body)
    return path


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ("print('ok')\n", 0),
        ("import sys\nsys.exit(3)\n", 3),
        ("import sys\nsys.exit()\n", 0),
        ("import sys\nsys.exit('refused')\n", 1),
        ("raise RuntimeError('boom')\n", 1),
        ("if __name__ != '__main__':\n    raise SystemExit(7)\n", 0),
    ],
)
def test_a_script_exits_as_it_would_from_the_command_line(tmp_path, body, status):
    assert staging_start.run_script(_script(tmp_path, "s.py", body), []) == status


def test_a_script_sees_its_arguments_and_its_siblings_and_leaves_argv_and_path_as_they_were(tmp_path):
    _script(tmp_path, "kan1119_sibling.py", "VALUE = 'sibling'\n")
    path = _script(
        tmp_path,
        "s.py",
        "import sys\nimport kan1119_sibling\n"
        "assert sys.argv[1:] == ['--commit'], sys.argv\n"
        "assert kan1119_sibling.VALUE == 'sibling'\n",
    )
    argv, sys_path = list(sys.argv), list(sys.path)
    try:
        assert staging_start.run_script(path, ["--commit"]) == 0
        assert sys.argv == argv
        assert sys.path == sys_path
    finally:
        sys.modules.pop("kan1119_sibling", None)


def test_the_runner_prints_what_a_crashing_script_raised(tmp_path, capsys):
    staging_start.run_script(_script(tmp_path, "s.py", "raise RuntimeError('kan1119 boom')\n"), [])

    assert "RuntimeError: kan1119 boom" in capsys.readouterr().err
