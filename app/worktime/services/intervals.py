"""Time between instants (KAN-1876): what a day's presences cover, each minute once. Pure.

Instants, never wall-clock times: on 28 March 2027 01:00 to 04:00 lasts two hours, on 31 October four.
The hours of a pattern stay wall-clock hours (`app/core/person_day.py`). A span without length counts
nothing and stands in nobody's way.
"""

import datetime as dt
from collections.abc import Iterable

# Aware, the end not before the start.
Span = tuple[dt.datetime, dt.datetime]


def union(spans: Iterable[Span]) -> list[Span]:
    """In order, joined where they touch or overlap, in UTC: two instants of one zone are compared by the
    wall clock in Python."""

    joined: list[Span] = []
    for start, end in sorted((start.astimezone(dt.UTC), end.astimezone(dt.UTC)) for start, end in spans):
        if start >= end:
            continue
        if joined and start <= joined[-1][1]:
            joined[-1] = (joined[-1][0], max(joined[-1][1], end))
        else:
            joined.append((start, end))
    return joined


def intersect(spans: Iterable[Span], others: Iterable[Span]) -> list[Span]:
    """What lies in both."""

    theirs = union(others)
    found = [(max(start, first), min(end, last)) for start, end in union(spans) for first, last in theirs]
    return [(start, end) for start, end in found if start < end]


def subtract(spans: Iterable[Span], taken: Iterable[Span]) -> list[Span]:
    """What is left of `spans` without `taken`."""

    left = union(spans)
    for first, last in union(taken):
        left = [
            (start, end)
            for whole_start, whole_end in left
            for start, end in ((whole_start, min(whole_end, first)), (max(whole_start, last), whole_end))
            if start < end
        ]
    return left


def minutes(spans: Iterable[Span]) -> int:
    """Whole minutes; a minute covered twice counts once."""

    return sum(int((end - start).total_seconds()) for start, end in union(spans)) // 60
