"""KAN-1661 (ADR-537): runs one part of the suite, and writes what that part collected and ran.

Loaded only by the night (`pytest -n auto -p tests.suite_parts_plugin --part 3/8`, test.yml's
`postgres-part`). Which modules are this part's is `scripts/suite_parts.py`'s `cut`; the others are
deselected. `suite-part.json` holds the whole suite as collected before that, and every test that
reported, with its seconds: `suite_parts.py check` proves from all parts' records that no test fell between them.
"""

from __future__ import annotations

import json
import pathlib
import time

import pytest

from scripts import suite_parts

RECORD = "suite-part.json"
_COLLECTED = "nexotec_suite"


def parse_part(text: str) -> tuple[int, int]:
    number, sep, of = text.partition("/")
    if not (sep and number.isdigit() and of.isdigit() and 1 <= int(number) <= int(of)):
        raise pytest.UsageError(f"--part {text}: a part is I/N, as 3/8")
    return int(number), int(of)


def pytest_addoption(parser):
    parser.addoption("--part", metavar="I/N", help="run the I-th of N parts of the suite (KAN-1661)")


def pytest_configure(config):
    part = config.getoption("--part")
    if part:
        config.pluginmanager.register(SuitePart(config, *parse_part(part)), "nexotec-suite-part")


class SuitePart:
    def __init__(self, config, number: int, of: int) -> None:
        self.number, self.of = number, of
        self.suite: list[str] = []
        self.ran: dict[str, float] = {}
        self.started = time.monotonic()
        self.worker = hasattr(config, "workerinput")  # under xdist the workers collect, the controller reports

    @pytest.hookimpl(trylast=True)
    def pytest_collection_modifyitems(self, config, items):
        self.suite = [item.nodeid for item in items]
        part_of = suite_parts.cut(self.suite, suite_parts.read_times(), self.of)
        mine = [item for item in items if part_of[suite_parts.module_of(item.nodeid)] == self.number]
        if len(mine) != len(items):
            kept = {item.nodeid for item in mine}
            config.hook.pytest_deselected(items=[item for item in items if item.nodeid not in kept])
            items[:] = mine
        if self.worker:
            config.workeroutput[_COLLECTED] = self.suite

    @pytest.hookimpl(optionalhook=True)
    def pytest_testnodedown(self, node, error):
        # xdist stops the run when two workers collected different tests, so any worker's list is the list.
        self.suite = self.suite or getattr(node, "workeroutput", {}).get(_COLLECTED, [])

    def pytest_runtest_logreport(self, report):
        self.ran[report.nodeid] = self.ran.get(report.nodeid, 0.0) + report.duration

    def pytest_sessionfinish(self, session):
        if self.worker:
            return
        record = {"part": self.number, "of": self.of, "seconds": round(time.monotonic() - self.started, 1),
                  "suite": self.suite, "ran": {nodeid: round(s, 3) for nodeid, s in sorted(self.ran.items())}}
        (pathlib.Path(session.config.invocation_params.dir) / RECORD).write_text(json.dumps(record), encoding="utf-8")
