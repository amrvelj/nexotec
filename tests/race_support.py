"""Pausing a thread mid-transaction in a Postgres race test (KAN-988).

A race test pauses one thread while it holds a lock (`reached` / `release`),
starts a second that must wait on that lock, and proves the wait with
`_wait_until_a_backend_waits_on_a_lock` (pg_locks) before releasing the first.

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
