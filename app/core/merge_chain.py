"""The end of a merge chain, read under its lock (KAN-1001, ADR-296).

A consumer of a merge fact (`contact.merged`: X merged into Y) moves its
context's records from the duplicate to the record the chain ends at now —
delivery is unordered, so Y may itself have been merged since. Reading that
end once is not enough when two deliveries run at once:

1. X→Y's consumer reads the end of the chain: Y, live.
2. Y→Z is merged, and its consumer runs to the end: nothing of X's is on Y
   yet, so it moves nothing of X's.
3. X→Y's consumer moves X's records to Y — a merged record no later fact moves.

`locked_end_of_chain` closes that window. The caller first holds the
duplicate's lock (its consumer's own lock, the one its writers take too),
then this takes the lock of the end it read and reads the end **again**; it
stops once the end read under the lock is the one whose lock it holds. A later
merge's consumer takes that record's lock as its duplicate's before it reads
anything, so it waits for this one and then moves what this one moved.

Locks are taken down the chain only (duplicate, survivor, the survivor's
survivor …) and merges never form a circle, so two consumers following one
chain cannot wait on each other. A chain whose end cannot be read (it left
the group, it does not end) is the caller's fallback, as before.

Generic on purpose (`app/core` imports no context): the caller hands in how
its context locks a record and how the owner resolves the chain's end.

A caller whose writers take several of its locks in a fixed order (Parts: the
supplier contacts, sorted — an article save naming both contacts takes them so)
cannot hold the duplicate's lock and then ask for the end's: that end may sort
first. Such a caller takes both locks in its own order in `lock` and hands in
`release`, which gives back what `lock` took when the end has moved; the walk
then never asks for a lock while holding one that sorts after it (KAN-1035;
`app/parts/consumers.py`).
"""

import uuid
from collections.abc import Callable


def locked_end_of_chain(
    start_id: uuid.UUID,
    *,
    resolve_end: Callable[[uuid.UUID], uuid.UUID],
    lock: Callable[[uuid.UUID], None],
    release: Callable[[uuid.UUID], None] | None = None,
) -> uuid.UUID:
    """The record `start_id`'s merge chain ends at, with `lock` held on it.

    `resolve_end(start_id)` must read the owner's committed state afresh on
    each call (a READ COMMITTED statement) and return `start_id` itself, or
    the caller's fallback, when the chain's end cannot be read. `lock` must be
    re-entrant within the caller's transaction (an advisory xact lock is).

    `release(end_id)`, when given, is called with an end that moved while it
    was being locked, before the next end is locked: it gives back what
    `lock(end_id)` took. Without it every lock taken is kept, down the chain."""

    end_id = resolve_end(start_id)
    while True:
        lock(end_id)
        again = resolve_end(start_id)
        if again == end_id:
            return end_id
        if release is not None:
            release(end_id)
        end_id = again
