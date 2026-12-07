"""`updatedSince` — the incremental-sync filter of a list endpoint (KAN-1054;
PRD-Stock FR-I-20, PRD-Sales FR-S-18).

One query parameter, declared once so every list that offers it parses,
documents and refuses it the same way:

- camelCase on the wire (`updatedSince`), an RFC 3339 instant **with** its
  offset (`2026-12-07T08:00:00Z`, `…+01:00`). A value without an offset is
  refused like an unparseable one (422, the standard validation body): an
  instant a sync resumes from must not depend on the server's time zone.
- Only the RFC 3339 form is taken (`YYYY-MM-DDTHH:MM:SS[.fff]` and `Z` or
  `±HH:MM`): a Unix timestamp or a time without seconds, which pydantic would
  read, is refused before parsing, so the contract stays what it says.
- It keeps the rows whose `updated_at` is **at or after** the instant, and
  combines with the list's other filters, its sort and its cursor; it adds no
  ordering of its own. At or after, never after: two rows can share an instant.
- **What a sync can rely on:** `updated_at` is stamped by the application when
  the row is flushed, not when its transaction commits. A write that commits
  after a sync page was read, carrying an earlier stamp than rows that page
  returned, is not seen by a consumer that resumes from the largest
  `updatedAt` it saw. A consumer resumes from that value minus a safety margin
  longer than its writers' transactions (a few minutes) and drops duplicates by
  id (ADR-306).
- Optional. Leaving it out changes nothing (no new required field).

Cross-cutting: imports no bounded context.
"""

import datetime as dt
import re
from typing import Annotated

from fastapi import Query
from pydantic import AwareDatetime, BeforeValidator
from sqlalchemy import ColumnElement
from sqlalchemy.orm import InstrumentedAttribute

UPDATED_SINCE_DESCRIPTION = (
    "KAN-1054: only rows whose `updatedAt` is at or after this instant — RFC 3339 with seconds and an offset, "
    "e.g. `2026-12-07T08:00:00Z`; anything else (no offset, no seconds, a Unix timestamp) is 422. Combines with "
    "every other filter, the sort and the cursor. For incremental sync: page with `sort=updatedAt:asc`, resume "
    "from the largest `updatedAt` seen minus a few minutes (a stamp is taken before its transaction commits) and "
    "drop rows already seen by `id`."
)

# RFC 3339's date-time (section 5.6), with the `T` separator and a required offset.
_RFC3339 = re.compile(r"\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(\.\d+)?([Zz]|[+-]\d{2}:\d{2})")


def _rfc3339_only(value: object) -> object:
    if isinstance(value, str) and not _RFC3339.fullmatch(value):
        raise ValueError("updatedSince is an RFC 3339 date-time with seconds and an offset, e.g. 2026-12-07T08:00:00Z")
    return value


UpdatedSince = Annotated[
    Annotated[AwareDatetime, BeforeValidator(_rfc3339_only)] | None,
    Query(alias="updatedSince", description=UPDATED_SINCE_DESCRIPTION),
]


def updated_since_clause(column: InstrumentedAttribute[dt.datetime], since: dt.datetime) -> ColumnElement[bool]:
    """The predicate: `column >= since`, the instant normalised to UTC (the
    columns store UTC; an aware value compares correctly either way, this keeps
    the bound parameter in the columns' own zone)."""

    return column >= since.astimezone(dt.UTC)
