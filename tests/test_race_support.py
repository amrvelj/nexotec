"""KAN-988: a paused race-test thread never resumes on a timer without saying so.

Before, a paused thread's `release.wait(timeout=10)` ran out on a busy machine,
the thread committed silently, its lock was gone, and the test failed with «no
session ever waited on a lock» — the flake in
`test_an_offer_copy_in_flight_during_the_merge_is_moved_to_the_survivor`.
"""

import threading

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
