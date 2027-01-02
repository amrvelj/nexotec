#!/usr/bin/env python3
"""KAN-1661 (ADR-537): the nightly Postgres suite in parts, each on a machine of its own.

    suite_parts.py check <suite-part.json...>         the parts together ran exactly the suite, or exit 1
    suite_parts.py times <suite-part.json> <out.json>  the measured times the cut goes by

One 4-core machine needed 34 to about 90 minutes for the suite, by the night, and the job is cancelled
at 60. So `test.yml`'s `postgres-part` runs it in N parts (`pytest -p tests.suite_parts_plugin
--part 3/8`). `cut` deals whole test modules out by their measured time: the slowest first, each to the
part with the least to do. It reads only what every part of a night shares - the collected suite and the
times checked in at that commit - so every part works out the same cut by itself.

That no test falls between the parts is proved each night from what pytest itself reports, not from the
cut: every part writes the whole suite it collected and the tests it ran, and `check` - before the
coverage map is built - refuses a missing part, parts that saw different suites, a test that ran twice
and one that ran in no part.

The times (`.github/suite-times.json`, seconds per test, by module) only decide how even the parts are: a
module without one weighs the average, one that is gone is ignored. Take them from a run of one machine
(`--part 1/1`): the machines of one night differ in speed by up to a factor of two.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
from collections.abc import Iterable, Mapping
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[1]
TIMES_FILE = ROOT / ".github" / "suite-times.json"
# A part above this share of the job's limit is reported: then there are too few parts (never raise the limit).
LIMIT_MINUTES = 60
SETUP_MINUTES = 4  # of a part's job, before pytest starts
WARN_SHARE = 0.6
SLOWEST = 10


def module_of(nodeid: str) -> str:
    return nodeid.split("::", 1)[0]


def read_times(path: pathlib.Path = TIMES_FILE) -> dict[str, float]:
    """Seconds per test by module; none when there is no file, and the cut then goes by the number of tests."""
    if not path.exists():
        return {}
    return {str(module): float(seconds) for module, seconds in json.loads(path.read_text(encoding="utf-8")).items()}


def cut(suite: Iterable[str], times: Mapping[str, float], parts: int) -> dict[str, int]:
    """The part (1 to `parts`) of every module of `suite` (the collected tests' ids)."""
    tests: dict[str, int] = {}
    for nodeid in suite:
        tests[module_of(nodeid)] = tests.get(module_of(nodeid), 0) + 1
    known = [times[module] for module in tests if module in times]
    average = sum(known) / len(known) if known else 1.0
    weight = {module: count * times.get(module, average) for module, count in tests.items()}
    load = [0.0] * parts
    part_of: dict[str, int] = {}
    for module in sorted(tests, key=lambda m: (-weight[m], m)):
        lightest = min(range(parts), key=lambda i: (load[i], i))
        load[lightest] += weight[module]
        part_of[module] = lightest + 1
    return part_of


def problems(records: list[dict[str, Any]]) -> list[str]:
    """Why these parts are not the whole suite, each test once; [] when they are."""
    if not records:
        return ["no part left a record"]
    found: list[str] = []
    of = {int(r["of"]) for r in records}
    numbers = sorted(int(r["part"]) for r in records)
    if len(of) != 1:
        found.append(f"the parts do not agree how many they are: {sorted(of)}")
    elif numbers != list(range(1, of.pop() + 1)):
        found.append(f"the parts are {numbers}, not each of 1 to {records[0]['of']} once")
    suite = set(records[0]["suite"])
    if not suite:
        found.append(f"part {records[0]['part']} collected no test")
    for record in records[1:]:
        different = sorted(suite ^ set(record["suite"]))
        if different:
            found.append(f"parts {records[0]['part']} and {record['part']} collected different suites: {_some(different)}")
    ran: dict[str, int] = {}
    for record in records:
        twice = sorted(nodeid for nodeid in record["ran"] if nodeid in ran)
        if twice:
            found.append(f"ran in part {record['part']} and in an earlier one: {_some(twice)}")
        ran.update({nodeid: int(record["part"]) for nodeid in record["ran"]})
    missing = sorted(suite - ran.keys())
    if missing:
        found.append(f"ran in no part: {_some(missing)}")
    unknown = sorted(ran.keys() - suite)
    if unknown:
        found.append(f"ran without being collected: {_some(unknown)}")
    return found


def _some(nodeids: list[str]) -> str:
    return f"{len(nodeids)} test(s), " + ", ".join(nodeids[:5]) + (" ..." if len(nodeids) > 5 else "")


def report(records: list[dict[str, Any]]) -> str:
    """The night in numbers, as Markdown: each part's tests and minutes, and the slowest tests."""
    lines = ["| Part | Tests | Minutes of pytest |", "|---|---|---|"]
    for r in sorted(records, key=lambda r: int(r["part"])):
        lines.append(f"| {r['part']} of {r['of']} | {len(r['ran'])} | {r['seconds'] / 60:.1f} |")
    every = {nodeid: seconds for r in records for nodeid, seconds in r["ran"].items()}
    lines += ["", f"The {SLOWEST} slowest of {len(every)} tests:", "", "| Test | Seconds |", "|---|---|"]
    for nodeid in sorted(every, key=lambda n: (-every[n], n))[:SLOWEST]:
        lines.append(f"| `{nodeid}` | {every[nodeid]:.1f} |")
    return "\n".join(lines) + "\n"


def times_of(record: dict[str, Any]) -> dict[str, float]:
    """Seconds per test by module, from one machine's run."""
    total: dict[str, float] = {}
    count: dict[str, int] = {}
    for nodeid, seconds in record["ran"].items():
        module = module_of(nodeid)
        total[module] = total.get(module, 0.0) + seconds
        count[module] = count.get(module, 0) + 1
    return {module: round(total[module] / count[module], 3) for module in sorted(total)}


def _read(path: str) -> dict[str, Any]:
    record: dict[str, Any] = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    return record


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="suite_parts.py")
    sub = parser.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("records", nargs="+")
    t = sub.add_parser("times")
    t.add_argument("record")
    t.add_argument("out")
    args = parser.parse_args(argv)
    if args.cmd == "times":
        times = times_of(_read(args.record))
        pathlib.Path(args.out).write_text(json.dumps(times, indent=0) + "\n", encoding="utf-8")
        print(f"{len(times)} modules")
        return 0
    records = [_read(path) for path in args.records]
    found = problems(records)
    for problem in found:
        print("::error::The parts are not the whole suite: " + problem)
    if found:
        return 1
    text = report(records)
    print(text)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(text)
    for r in records:
        minutes = r["seconds"] / 60 + SETUP_MINUTES
        if minutes > WARN_SHARE * LIMIT_MINUTES:
            print(f"::warning::Part {r['part']} took about {minutes:.0f} minutes with its set-up, more than {WARN_SHARE:.0%} of the "
                  f"job's {LIMIT_MINUTES}: give `postgres-part` more parts, or measure .github/suite-times.json again "
                  "(KAN-1661).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
