"""What a response says, without the random ids and clock times every response carries (KAN-1836).

A test that proves a word never reaches a reader (`assert "401" not in response.text`) reads every
character of the body, the ids and timestamps too. One UUID holds a given three digits about one time
in 130; a body carrying several, and microsecond timestamps beside them, holds `401` or `403` often
enough that a test run of every scenario failed about once in twenty. Such an assertion then fails by
chance and says nothing about the code. Search `without_ids_and_times(response.text)`
instead: every UUID and every ISO date or date-time is replaced by a placeholder first, so what is
left is what the response says — and a leaked sentence (`HTTP 401`), a leaked price (`24.35`) is
still found.
"""

from __future__ import annotations

import re

_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
# A date, optionally with its time, seconds, fraction and offset: 2026-12-30, 2026-12-30T04:01:24.351234+00:00.
_DATE_TIME = re.compile(
    r"\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?"
)


def without_ids_and_times(text: str) -> str:
    """`text` with each UUID as `<id>` and each ISO date or date-time as `<time>`."""

    return _DATE_TIME.sub("<time>", _UUID.sub("<id>", text))
