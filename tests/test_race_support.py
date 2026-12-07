"""KAN-988: a paused race-test thread never resumes on a timer without saying so.

Before, a paused thread's `release.wait(timeout=10)` ran out on a busy machine,
the thread committed silently, its lock was gone, and the test failed with «no
session ever waited on a lock» — the flake in
`test_an_offer_copy_in_flight_during_the_merge_is_moved_to_the_survivor`.
"""

import ast
import re
import threading
from pathlib import Path

import pytest

from tests import race_support


def test_a_released_pause_returns():
    release = threading.Event()
    release.set()
    race_support.hold_until_released(release)


def test_a_pause_that_runs_out_fails_loudly_instead_of_resuming(monkeypatch):
    monkeypatch.setattr(race_support, "PAUSE_SECONDS", 0.01)
    with pytest.raises(AssertionError, match="was not released"):
        race_support.hold_until_released(threading.Event())


def test_the_pause_outlasts_the_lock_wait_poll():
    """The main thread may poll pg_locks for the full LOCK_WAIT_SECONDS
    before it releases; the paused thread must still be holding then."""

    assert race_support.PAUSE_SECONDS > 2 * race_support.LOCK_WAIT_SECONDS


# KAN-1003: the sites KAN-988 left out. A guard over every test module, so a
# new race test cannot bring the timing window back.

_TESTS = Path(__file__).parent

# A discarded `.wait(<timeout>)` that cannot resume silently, with the reason.
_DISCARDED_WAIT_THAT_RAISES = {
    # subprocess.Popen.wait raises TimeoutExpired instead of returning.
    ("core/test_kan829_no_query_in_logs_or_traces.py", "server.wait(timeout=30)"),
}


def _modules():
    for path in sorted(_TESTS.rglob("*.py")):
        yield path.relative_to(_TESTS).as_posix(), ast.parse(path.read_text(encoding="utf-8"))


def test_no_paused_thread_resumes_on_a_timer_without_saying_so():
    """`event.wait(10)` whose answer is thrown away carries on after the
    timeout as if released — the race ends without the test noticing.
    `threading.Event().wait(0.5)` is a sleep pretending to synchronise. Use
    `hold_until_released`, or assert the wait's answer."""

    found = []
    for name, tree in _modules():
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Expr)
                and isinstance(node.value, ast.Call)
                and isinstance(node.value.func, ast.Attribute)
                and node.value.func.attr == "wait"
                and (node.value.args or node.value.keywords)
                and (name, ast.unparse(node.value)) not in _DISCARDED_WAIT_THAT_RAISES
            ):
                found.append(f"{name}:{node.lineno} {ast.unparse(node.value)}")
    assert found == [], "a timed wait whose answer is discarded:\n" + "\n".join(found)


def test_no_local_lock_poll_keeps_a_shorter_bound_than_the_shared_one():
    """A local copy of the pg_locks poll bounded by a literal (10 s) fails a
    contended test on a busy machine for timing alone; its bound is
    LOCK_WAIT_SECONDS, or it calls `wait_until_a_backend_waits_on_a_lock`."""

    found = []
    for name, tree in _modules():
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef) or not re.search(r"(^|_)locks?($|_)", node.name):
                continue
            args = node.args
            for default in [*args.defaults, *(d for d in args.kw_defaults if d is not None)]:
                if (
                    isinstance(default, ast.Constant)
                    and isinstance(default.value, (int, float))
                    and not isinstance(default.value, bool)
                    and default.value < race_support.LOCK_WAIT_SECONDS
                ):
                    found.append(f"{name}:{node.lineno} {node.name} bounded at {default.value} s")
    assert found == [], "a lock poll with its own short bound:\n" + "\n".join(found)
