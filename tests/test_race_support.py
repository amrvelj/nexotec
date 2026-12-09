"""KAN-988: a paused race-test thread never resumes on a timer without saying so.

Before, a paused thread's `release.wait(timeout=10)` ran out on a busy machine,
the thread committed silently, its lock was gone, and the test failed with «no
session ever waited on a lock» — the flake in
`test_an_offer_copy_in_flight_during_the_merge_is_moved_to_the_survivor`.
"""

import ast
import re
import threading
import time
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


# KAN-1091: the waits for a thread to *reach* its pause. `assert reached.wait(timeout=10)` failed
# the parts merge race under full-suite load for timing alone, and named no error when the thread
# had died on the way.


def test_a_thread_that_reaches_its_pause_late_is_waited_for():
    reached = threading.Event()
    thread = threading.Thread(target=lambda: (time.sleep(0.3), reached.set()), name="late")
    thread.start()
    race_support.wait_until_paused(reached, thread, [], "never reached")
    thread.join()


def test_a_thread_that_dies_before_its_pause_fails_at_once_with_its_error():
    errors: list[Exception] = []

    def _body():
        errors.append(RuntimeError("lock timeout in the consumer"))

    thread = threading.Thread(target=_body, name="first")
    thread.start()
    started = time.monotonic()
    with pytest.raises(AssertionError, match="ended first.*lock timeout in the consumer"):
        race_support.wait_until_paused(threading.Event(), thread, errors, "the first consumer never folded a row")
    assert time.monotonic() - started < 5, "a dead thread is reported at once, not after the safety net"


def test_a_thread_still_on_its_way_fails_only_after_the_shared_bound(monkeypatch):
    monkeypatch.setattr(race_support, "LOCK_WAIT_SECONDS", 0.2)
    release = threading.Event()
    thread = threading.Thread(target=release.wait, name="stuck")
    thread.start()
    try:
        with pytest.raises(AssertionError, match="still on its way after"):
            race_support.wait_until_paused(threading.Event(), thread, [], "never reached")
    finally:
        release.set()
        thread.join()


def test_no_asserted_wait_keeps_a_bound_shorter_than_the_shared_one():
    """`assert event.wait(10)` fails a race test on a loaded machine for timing alone. A thread's
    way to its pause is waited for with `wait_until_paused`; any other asserted wait is bounded
    by LOCK_WAIT_SECONDS."""

    found = []
    for name, tree in _modules():
        for node in ast.walk(tree):
            if not (
                isinstance(node, ast.Assert)
                and isinstance(node.test, ast.Call)
                and isinstance(node.test.func, ast.Attribute)
                and node.test.func.attr == "wait"
            ):
                continue
            bounds = [*node.test.args, *(k.value for k in node.test.keywords if k.arg == "timeout")]
            for bound in bounds:
                if (
                    isinstance(bound, ast.Constant)
                    and isinstance(bound.value, (int, float))
                    and bound.value < race_support.LOCK_WAIT_SECONDS
                ):
                    found.append(f"{name}:{node.lineno} {ast.unparse(node.test)}")
    assert found == [], "an asserted wait with its own short bound:\n" + "\n".join(found)


def test_no_join_waits_a_fixed_bound_shorter_than_the_shared_one():
    """KAN-1091 (review): `thread.join(timeout=20)` then `assert not thread.is_alive()` fails a
    loaded machine for timing alone, as the reach-the-pause wait did. A join waiting for a thread
    to finish is bounded by LOCK_WAIT_SECONDS; a probe of a second or less that the thread is
    still blocked (`join(timeout=1)` then `assert thread.is_alive()`) stays short on purpose."""

    found = []
    for name, tree in _modules():
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "join"):
                continue
            bounds = [*node.args[:1], *(k.value for k in node.keywords if k.arg == "timeout")]
            for bound in bounds:
                if (
                    isinstance(bound, ast.Constant)
                    and isinstance(bound.value, (int, float))
                    and not isinstance(bound.value, bool)
                    and 1 < bound.value < race_support.LOCK_WAIT_SECONDS
                ):
                    found.append(f"{name}:{node.lineno} {ast.unparse(node)}")
    assert found == [], "a join with its own short bound:\n" + "\n".join(found)
