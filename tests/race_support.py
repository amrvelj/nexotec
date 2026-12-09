"""Pausing a thread mid-transaction in a Postgres race test (KAN-988).

A race test pauses one thread while it holds a lock (`reached` / `release`),
starts a second that must wait on that lock, and proves the wait with
`wait_until_a_backend_waits_on_a_lock` (pg_locks) before releasing the first.

The pause used to be `release.wait(timeout=10)`: on a busy machine the main
thread's work between `reached` and the lock-wait poll (a merge, a consumer
starting, the poll itself) could take longer than that, the paused thread then
carried on and committed **silently**, its lock was gone, and the test failed
with «no session ever waited on a lock» — a timing window, not a finding.

Now the pause outlasts every bound the main thread works within, and when it
does run out it fails loudly in the paused thread (collected by `_run`), so a
test fails for a reason. Both bounds are safety nets that end a broken test,
never timing assumptions: a passing test is released or sees its waiter at
once, whatever they say.
"""

from __future__ import annotations

import threading
import time

from sqlalchemy import text
from sqlalchemy.engine import Engine

# How long the main thread polls pg_locks for a waiting session.
LOCK_WAIT_SECONDS = 60.0
# How long a paused thread holds before it gives up — longer than the poll
# plus the work the main thread does before it releases.
PAUSE_SECONDS = 180.0


def hold_until_released(release: threading.Event) -> None:
    """Block the paused thread until the test releases it; never resume on a
    timer, which would end the race the test is about without saying so."""

    if not release.wait(timeout=PAUSE_SECONDS):
        raise AssertionError(
            f"the paused thread was not released within {PAUSE_SECONDS:.0f} s — the test never got to its release"
        )


def wait_until_a_backend_waits_on_a_lock(
    engine: Engine, message: str = "no session ever waited on a lock — the race was not exercised"
) -> None:
    """Return once a session of this test database is blocked on a lock
    (pg_locks, not granted), so a race test proves the contended path instead
    of hoping a sleep was long enough (KAN-1003). Polls for up to
    LOCK_WAIT_SECONDS; a passing test sees its waiter at once."""

    deadline = time.monotonic() + LOCK_WAIT_SECONDS
    with engine.connect() as conn:
        while time.monotonic() < deadline:
            if conn.execute(text(
                # This database only: worktrees share the cluster, and a row-lock
                # wait (a transactionid lock) has no database of its own in pg_locks.
                "SELECT count(*) FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid "
                "WHERE NOT l.granted AND a.datname = current_database()"
            )).scalar():
                return
            conn.rollback()
            time.sleep(0.02)
    raise AssertionError(message)


def wait_until_paused(
    reached: threading.Event, thread: threading.Thread, errors: list[Exception], message: str
) -> None:
    """Return once the thread under test has reached its pause (KAN-1091).

    The sites used to assert `reached.wait(timeout=10)`: on a loaded machine (the full suite
    beside another) the thread could need longer than that to get there, and the test failed
    for timing alone; and a thread that had died on the way failed with the same words, its own
    error left unread in `errors`. Here a thread that ends without reaching fails at once with
    its error; one still on its way after LOCK_WAIT_SECONDS — a safety net, never a timing
    assumption — fails saying so."""

    deadline = time.monotonic() + LOCK_WAIT_SECONDS
    while not reached.wait(timeout=0.05):
        if not thread.is_alive():
            if reached.is_set():
                return
            raise AssertionError(f"{message}: the thread {thread.name!r} ended first, with {errors!r}")
        if time.monotonic() > deadline:
            raise AssertionError(
                f"{message}: the thread {thread.name!r} was still on its way after "
                f"{LOCK_WAIT_SECONDS:.0f} s ({errors!r})"
            )
