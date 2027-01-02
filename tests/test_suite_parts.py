"""KAN-1661 (ADR-537): the nightly Postgres suite runs in parts on several machines, and no test falls between them.

`scripts/suite_parts.py` cuts the suite, `tests/suite_parts_plugin.py` runs one part, and test.yml puts them
together. A cut is proved here on the suite this very run collected; that each part then ran what the cut
gave it is proved every night, from pytest's own reports (`suite_parts.py check`).
"""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys

import pytest
import yaml

from scripts import suite_parts

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _collected(request) -> list[str]:
    """The suite as this run collected it: in a night's part the whole one, before the other parts were left out."""
    part = request.config.pluginmanager.get_plugin("nexotec-suite-part")
    return part.suite if part else [item.nodeid for item in request.session.items]


def _ran(suite: list[str], times: dict[str, float], parts: int) -> list[dict]:
    part_of = suite_parts.cut(suite, times, parts)
    return [{"part": n, "of": parts, "seconds": 60.0, "suite": suite,
             "ran": {t: 1.0 for t in suite if part_of[suite_parts.module_of(t)] == n}} for n in range(1, parts + 1)]


def test_the_parts_are_together_exactly_the_collected_suite(request):
    suite = _collected(request)
    measured = suite_parts.read_times()
    stale = {module: seconds for i, (module, seconds) in enumerate(sorted(measured.items())) if i % 3}
    for times in (measured, stale | {"tests/test_gone.py": 9.0}, {}):
        for parts in range(1, 13):
            records = _ran(suite, times, parts)
            assert suite_parts.problems(records) == []
            assert sum(len(r["ran"]) for r in records) == len(set(suite))


def test_the_cut_follows_measured_time_and_not_names_or_order():
    suite = [f"tests/test_{name}.py::test_{i}" for name in "abcd" for i in range(10)]
    times = {"tests/test_a.py": 6.0, "tests/test_b.py": 2.0, "tests/test_c.py": 2.0, "tests/test_d.py": 2.0}
    part_of = suite_parts.cut(suite, times, 2)
    assert part_of["tests/test_a.py"] == 1  # as slow as the other three together
    assert {part_of[f"tests/test_{name}.py"] for name in "bcd"} == {2}
    assert suite_parts.cut(list(reversed(suite)), times, 2) == part_of  # every machine cuts the same


def test_a_module_without_a_time_weighs_the_average_and_a_gone_one_nothing():
    suite = [f"tests/test_{name}.py::test_x" for name in ("slow", "new", "fast")]
    part_of = suite_parts.cut(suite, {"tests/test_slow.py": 9.0, "tests/test_fast.py": 1.0, "tests/test_gone.py": 99.0}, 2)
    assert part_of == {"tests/test_slow.py": 1, "tests/test_new.py": 2, "tests/test_fast.py": 2}


def _small_suite(tmp_path: pathlib.Path) -> None:
    tests = tmp_path / "small"
    tests.mkdir()
    (tmp_path / "pytest.ini").write_text("[pytest]\n")
    (tests / "test_params.py").write_text(
        "import pytest\n\n@pytest.mark.parametrize('n', range(5))\ndef test_n(n):\n    assert n >= 0\n")
    (tests / "test_shared.py").write_text(
        "import pytest\n\n@pytest.fixture(scope='module')\ndef wide():\n    return 1\n\n"
        "def test_one(wide):\n    assert wide\n\ndef test_two(wide):\n    assert wide\n")
    (tests / "test_skipped.py").write_text("import pytest\n\n@pytest.mark.skip(reason='told so')\ndef test_s():\n    pass\n")


def _run_part(tmp_path: pathlib.Path, part: str) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k not in ("DMS_TEST_DATABASE_URL", "NEXOTEC_TEST_SELECTION", "PYTEST_ADDOPTS")}
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-n", "2", "-p", "tests.suite_parts_plugin", "-p", "no:cacheprovider", "--part", part],
        cwd=tmp_path, env={**env, "PYTHONPATH": str(ROOT)},
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False)


def test_two_real_parts_run_every_test_once_and_the_check_says_so(tmp_path):
    _small_suite(tmp_path)
    records = []
    for n in (1, 2):
        run = _run_part(tmp_path, f"{n}/2")
        assert run.returncode == 0, run.stdout
        records.append(tmp_path / f"part-{n}.json")
        (tmp_path / "suite-part.json").rename(records[-1])
    read = [json.loads(path.read_text()) for path in records]
    assert all(len(r["suite"]) == 8 and r["ran"] for r in read)
    assert sorted([*read[0]["ran"], *read[1]["ran"]]) == sorted(read[0]["suite"])  # a skipped test reports too
    check = subprocess.run([sys.executable, str(ROOT / "scripts" / "suite_parts.py"), "check", *map(str, records)],
                           env={**os.environ, "GITHUB_STEP_SUMMARY": str(tmp_path / "summary.md")},
                           stdout=subprocess.PIPE, text=True, check=False)
    assert check.returncode == 0, check.stdout
    assert "The 10 slowest of 8 tests" in (tmp_path / "summary.md").read_text()


@pytest.mark.parametrize("part", ["3", "0/2", "3/2", "a/b"])
def test_a_part_that_is_not_one_stops_the_run(tmp_path, part):
    _small_suite(tmp_path)
    run = _run_part(tmp_path, part)
    assert run.returncode == 4 and "a part is I/N" in run.stdout


def test_the_check_names_what_is_wrong_with_the_parts():
    suite = ["tests/test_a.py::test_1", "tests/test_b.py::test_1"]

    def part(n: int, ran: list[str], of: int = 2, collected: list[str] = suite) -> dict:
        return {"part": n, "of": of, "seconds": 1.0, "suite": collected, "ran": dict.fromkeys(ran, 1.0)}

    whole = [part(1, suite[:1]), part(2, suite[1:])]
    assert suite_parts.problems(whole) == []
    for records, words in [
        ([], "no part left a record"),
        ([part(1, [], collected=[]), part(2, [], collected=[])], "part 1 collected no test"),
        (whole[:1], "not each of 1 to 2 once"),
        ([whole[0], whole[0]], "not each of 1 to 2 once"),
        ([part(1, suite[:1]), part(2, suite[1:], of=3)], "do not agree how many"),
        ([part(1, suite[:1]), part(2, suite)], "ran in part 2 and in an earlier one: 1 test(s), tests/test_a.py::test_1"),
        ([part(1, suite[:1]), part(2, [])], "ran in no part: 1 test(s), tests/test_b.py::test_1"),
        ([part(1, suite[:1]), part(2, suite[1:], collected=suite[1:])], "collected different suites"),
        ([part(1, suite[:1]), part(2, [suite[1], "tests/test_c.py::test_1"])], "ran without being collected"),
    ]:
        assert any(words in problem for problem in suite_parts.problems(records)), (words, suite_parts.problems(records))


def test_a_part_near_its_limit_is_reported_and_the_limit_is_the_jobs(tmp_path, capsys):
    record = tmp_path / "r.json"
    record.write_text(json.dumps({"part": 1, "of": 1, "seconds": 33 * 60, "suite": ["t.py::a"], "ran": {"t.py::a": 1.0}}))
    assert suite_parts.main(["check", str(record)]) == 0
    assert "::warning::Part 1 took about 37 minutes" in capsys.readouterr().out
    assert _jobs()["postgres-part"]["timeout-minutes"] == suite_parts.LIMIT_MINUTES


def test_the_times_are_one_machines_seconds_per_test(tmp_path):
    record, out = tmp_path / "r.json", tmp_path / "times.json"
    record.write_text(json.dumps({"part": 1, "of": 1, "seconds": 9, "suite": [], "ran": {
        "tests/test_a.py::test_1": 1.0, "tests/test_a.py::test_2": 2.0, "tests/test_b.py::test_1": 0.5}}))
    assert suite_parts.main(["times", str(record), str(out)]) == 0
    assert json.loads(out.read_text()) == {"tests/test_a.py": 1.5, "tests/test_b.py": 0.5}


def test_the_checked_in_times_know_most_of_the_suite():
    """A cut by times nobody measured again is a cut by the number of tests: then measure once more."""
    modules = {p.relative_to(ROOT).as_posix() for p in (ROOT / "tests").rglob("test_*.py")}
    known = modules & suite_parts.read_times().keys()
    assert len(known) > 0.6 * len(modules), "measure .github/suite-times.json again (scripts/suite_parts.py times)"


def _jobs() -> dict:
    return yaml.safe_load((ROOT / ".github" / "workflows" / "test.yml").read_text(encoding="utf-8"))["jobs"]


@pytest.mark.parametrize("job, runs", [
    ("postgres-part", "pytest -n auto"),
    ("frontend-vitest", "npx vitest run --shard="),
])
def test_the_night_runs_every_part_once(job, runs):
    job = _jobs()[job]
    parts = job["strategy"]["matrix"]["part"]
    assert parts == list(range(1, len(parts) + 1)) and len(parts) > 1
    assert job["strategy"]["fail-fast"] is False  # a red part does not stop the others: the night names every failure
    [step] = [s for s in job["steps"] if s.get("run", "").startswith(runs)]
    assert step["env"]["PART"] == "${{ matrix.part }}/${{ strategy.job-total }}"  # never a number of its own
    assert '"$PART"' in step["run"]


def test_the_map_is_made_only_when_every_part_is_green_and_complete():
    job = _jobs()["postgres"]
    assert job["needs"] == ["freshness", "postgres-part"]
    # No status function in it: GitHub then adds success(), and a red or cancelled part leaves this job out.
    assert job["if"] == "${{ needs.freshness.outputs.skip != 'true' }}"
    runs = [s["run"] for s in job["steps"] if "run" in s]
    check = next(i for i, run in enumerate(runs) if "suite_parts.py check parts/*/suite-part.json" in run)
    build = next(i for i, run in enumerate(runs) if "coverage_map.py build" in run)
    assert check < build
    assert not any("continue-on-error" in s for s in job["steps"])
