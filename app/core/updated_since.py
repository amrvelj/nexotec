"""`updatedSince` — the incremental-sync filter of a list endpoint (KAN-1054;
PRD-Stock FR-I-20, PRD-Sales FR-S-18).

One query parameter, declared once so every list that offers it parses,
documents and refuses it the same way:

- camelCase on the wire (`updatedSince`), an RFC 3339 instant **with** its
  offset (`2026-12-07T08:00:00Z`, `…+01:00`). A value without an offset is
  refused like an unparseable one (422, the standard validation body): an
  instant a sync resumes from must not depend on the server's time zone.
- It keeps the rows whose `updated_at` is **at or after** the instant, and
  combines with the list's other filters, its sort and its cursor; it adds no
  ordering of its own. A consumer that pages with `sort=updatedAt:asc` and
  resumes from the largest `updatedAt` it saw gets every change once or more
  (at-or-after, never after: two rows can share an instant).
- Optional. Leaving it out changes nothing (no new required field).

Cross-cutting: imports no bounded context.
"""

import datetime as dt
from typing import Annotated

from fastapi import Query
from pydantic import AwareDatetime
from sqlalchemy import ColumnElement
from sqlalchemy.orm import InstrumentedAttribute

UPDATED_SINCE_DESCRIPTION = (
    "KAN-1054: only rows whose `updatedAt` is at or after this instant — RFC 3339 with an offset, e.g. "
    "`2026-12-07T08:00:00Z`. For incremental sync: page with `sort=updatedAt:asc` and resume from the largest "
    "`updatedAt` seen (at or after, so a row on that instant comes again). A value without an offset, or one that "
    "does not parse, is 422. Combines with every other filter, the sort and the cursor."
)

UpdatedSince = Annotated[
    AwareDatetime | None,
    Query(alias="updatedSince", description=UPDATED_SINCE_DESCRIPTION),
]


def updated_since_clause(column: InstrumentedAttribute[dt.datetime], since: dt.datetime) -> ColumnElement[bool]:
    """The predicate: `column >= since`, the instant normalised to UTC (the
    columns store UTC; an aware value compares correctly either way, this keeps
    the bound parameter in the columns' own zone)."""

    return column >= since.astimezone(dt.UTC)
