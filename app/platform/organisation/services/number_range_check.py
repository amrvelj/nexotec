"""KAN-1335 (rule 10): the nightly check that every numbered record's number
is one its Betrieb's range knows — built here, so no other context reads
platform's `number_range`, and run by the `reconciliation.py` of the context
that owns the record.

A range knows a number when

- the range has handed out a number at all, and
- the number follows the range's pattern and its counter is not ahead of the
  range's current value (a yearly range: this year's; an earlier year's
  number is known, a later year's is not), or
- the number follows a pattern the range had before — its seed, or one the
  audit log records before or after a change (a platform admin may change a
  frozen range, A-RULE-3) — and not the present one.

So a record numbered from elsewhere is reported, whether the range stands
untouched, as contracts' and stock numbers' did until KAN-1335, or behind it.
The other way round — the range ahead of its records — is not a finding here:
a deleted record's number stays used.

The rows are judged in Python, streamed in batches; the few the first look
reports are judged again against the ranges read after them, so a record
written while the check runs is not a finding.
"""

import re
import uuid
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import ColumnElement, select
from sqlalchemy.orm import DeclarativeBase, InstrumentedAttribute, Session

from app.core.audit_model import AuditEvent
from app.core.reconciliation import RowsCheck
from app.platform.organisation.models.number_range import NumberRange, NumberRangeDocumentType
from app.platform.organisation.services.number_range import ENTITY_TYPE, SEEDS, ParsedPattern, parse_pattern

_BATCH = 5_000


@dataclass(frozen=True)
class _Known:
    """What one Betrieb's range has handed out."""

    pattern: ParsedPattern
    matcher: re.Pattern[str]
    earlier: tuple[re.Pattern[str], ...]
    yearly_reset: bool
    last_value: int
    last_year: int | None

    def knows(self, number: str) -> bool:
        match = self.matcher.fullmatch(number)
        if match is None:
            return any(earlier.fullmatch(number) for earlier in self.earlier)
        if self.yearly_reset and self.pattern.has_year and self.last_year is not None:
            year = int(match["year"])
            if year != self.last_year:
                return year < self.last_year
        return int(match["counter"]) <= self.last_value


def _known_ranges(
    db: Session, document_type: NumberRangeDocumentType, *, dealership_ids: Iterable[uuid.UUID] | None = None
) -> dict[uuid.UUID, _Known]:
    """Per Betrieb whose range has handed out a number. Columns, never the
    mapped row: a second read must see what was committed since the first."""

    query = select(
        NumberRange.id,
        NumberRange.tenant_id,
        NumberRange.pattern,
        NumberRange.yearly_reset,
        NumberRange.last_value,
        NumberRange.last_year,
    ).where(NumberRange.document_type == document_type, NumberRange.last_value.is_not(None))
    if dealership_ids is not None:
        query = query.where(NumberRange.tenant_id.in_(list(dealership_ids)))
    rows = db.execute(query).all()

    patterns: dict[uuid.UUID, set[str]] = defaultdict(lambda: {SEEDS[document_type].pattern})
    history = select(AuditEvent.entity_id, AuditEvent.before, AuditEvent.after).where(
        AuditEvent.entity_type == ENTITY_TYPE, AuditEvent.entity_id.in_([row.id for row in rows])
    )
    for range_id, before, after in db.execute(history):
        patterns[range_id] |= {state["pattern"] for state in (before, after) if state and state.get("pattern")}

    known: dict[uuid.UUID, _Known] = {}
    for row in rows:
        parsed = parse_pattern(row.pattern)
        known[row.tenant_id] = _Known(
            pattern=parsed,
            matcher=parsed.matcher(),
            earlier=tuple(parse_pattern(p).matcher() for p in sorted(patterns[row.id] - {row.pattern})),
            yearly_reset=row.yearly_reset,
            last_value=row.last_value,
            last_year=row.last_year,
        )
    return known


def number_known_to_range_check(
    *,
    label: str,
    source_model: type[DeclarativeBase],
    source_row_id_column: InstrumentedAttribute[Any],
    tenant_column: InstrumentedAttribute[Any],
    number_column: InstrumentedAttribute[Any],
    document_type: NumberRangeDocumentType,
    source_where: Callable[[], ColumnElement[bool]] | None = None,
) -> RowsCheck:
    """Each source row whose `number_column` is not a number the Betrieb's
    range of `document_type` has handed out."""

    def find(db: Session) -> Sequence[uuid.UUID]:
        query = select(source_row_id_column, tenant_column, number_column)
        if source_where is not None:
            query = query.where(source_where())

        def unknown(known: dict[uuid.UUID, _Known], rows: Iterable[Any]) -> list[Any]:
            return [row for row in rows if row[1] not in known or not known[row[1]].knows(row[2])]

        reported = unknown(
            _known_ranges(db, document_type), db.execute(query.execution_options(yield_per=_BATCH))
        )
        if not reported:
            return []
        fresh = _known_ranges(db, document_type, dealership_ids={row[1] for row in reported})
        return [row[0] for row in unknown(fresh, reported)]

    return RowsCheck(label=label, source_model=source_model, find=find)
