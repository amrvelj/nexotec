"""The shared list-query layer (KAN-461; FR-UI-01, ADR-058, ADR-060, U-02,
U-09, U-10 — Anto, 2026-10-26: every column on every grid is sortable and
filterable; indexes where measurement shows a need, never a gate on the
feature).

An entity declares one **column registry** — a tuple of `ColumnSpec`: the API
field, the SQL column, its value type, the operators that type allows, its
label key and whether the grid shows it by default. From that one
declaration:

- `?sort=field:dir[,field:dir]` sorts by any registry field
  (`parse_list_sort`), nulls last, the row id as the tiebreaker
  (`app.core.pagination.paginate_query_sorted`, unchanged);
- `?filter=field:operator[:value]` (repeatable; predicates are ANDed)
  filters by any registry field (`parse_filters`, `filter_clauses`);
- ADR-377 (3) (KAN-1204, UIR-01 PR 1): the one filter of a field may be a
  set of values (`in` — an enum's codes joined by commas, a text field's
  values as a JSON array, since a text value may hold a comma), both bounds of
  a number or a date (`between`, inclusive; a date also takes `atLeast` and
  `atMost`, inclusive days), and «Nur leere» (`isEmpty`, its own condition: no
  value, or an empty text). A bound drops a record without a value; `notEquals`
  and `isNot` keep it as before (ADR-102);
- `GET …/grid-schema` serves the registry (`grid_schema`), and the SPA
  derives its columns, their sortability and its filter fields from it —
  one source of truth (exit criterion 2).

Anything outside the registry is a 422 with `details.reason`
(`unknown_field`, `operator_not_allowed`, `filter_malformed`,
`invalid_filter_value`, `field_not_sortable`; `field_withheld` for a private figure
the request withholds, KAN-872), never a silent ignore.

**Scope is the caller's, and mandatory** (rule 7): `run_list_query` takes
the entity's scope predicates as a required, non-empty argument and this
module never names a tenant or a group column. The one list that spans
every Betrieb — read by Nexotec platform staff only — names that scope
instead of passing none: `platform_staff_scope(principal)` (KAN-1231), which
refuses a principal without `platform_admin`; never an ambient relaxation. Relative and absolute dates
resolve on the server in the session time zone (`app.core.relative_dates`).

**Cursor** (KAN-182 kept): `app.core.sorting` mints and decodes the keyset
cursor for every sorted list, this layer included (ADR-179's addendum,
KAN-713): a money or decimal value travels as its scaled integer, a calendar
date as midnight, a boolean is bound on decode — the preserved wire format —
and a cursor from another sort is still a 400 `cursor_invalid`. This module
converts nothing itself.

Cross-cutting: imports no bounded context.
"""

import dataclasses
import datetime as dt
import decimal
import enum as _enum
import json
import re
import uuid
from collections.abc import Callable, Sequence
from typing import Any, Literal

from sqlalchemy import Column, ColumnElement, Select, and_, false, func, literal, or_, select, true
from sqlalchemy.orm import Session

from app.core.auth import AccessRole, Principal
from app.core.errors import ForbiddenError, UnprocessableEntityError
from app.core.pagination import SortPageParams, count_capped, paginate_query_sorted
from app.core.private_figures import PrivateFigure
from app.core.relative_dates import start_of_current_period, start_of_day, start_of_day_days_ago, today_in_session_zone
from app.core.schemas import CamelModel
from app.core.sorting import SortField, build_page_for_sort, decode_cursor_for_sort, sort_field_nullable

ValueType = Literal["text", "enum", "number", "money", "date", "datetime", "boolean"]

# ADR-377 (3): «Nur leere» — a record without a value (a text: or an empty one).
IS_EMPTY = "isEmpty"
_TEXT_OPERATORS = ("contains", "equals", "notEquals", "in", IS_EMPTY)
_ENUM_OPERATORS = ("is", "isNot", "in", IS_EMPTY)
_NUMBER_OPERATORS = ("equals", "greaterThan", "lessThan", "atLeast", "atMost", "between", IS_EMPTY)
# U-09 (KAN-474): the relative conditions; KAN-461 (Anto, 2026-11-15): «am»,
# «vor», «nach» a calendar date beside them; ADR-377 (2): «mindestens» and
# «höchstens» a day, alone or both (`between`), each day included.
_DATE_OPERATORS = (
    "today", "thisWeek", "thisMonth", "thisYear", "inTheLastDays", "moreThanDaysAgo", "on", "before", "after",
    "atLeast", "atMost", "between", IS_EMPTY,
)

OPERATORS_BY_TYPE: dict[str, tuple[str, ...]] = {
    "text": _TEXT_OPERATORS,
    "enum": _ENUM_OPERATORS,
    "number": _NUMBER_OPERATORS,
    "money": _NUMBER_OPERATORS,
    "date": _DATE_OPERATORS,
    "datetime": _DATE_OPERATORS,
    "boolean": ("is", IS_EMPTY),
}

# The conditions ADR-377 added that a derived column's `filter_builder` is
# never asked for: the layer composes them from the builder's own conditions
# (a text set is `equals` ORed; a date's inclusive bounds are `after` the day
# before and `before` the day after), so every builder written before them
# answers them exactly. «Nur leere» cannot be composed: a derived column
# offers it only by naming it in `operators` and answering it itself.
_COMPOSED = {
    ("text", "in"),
    ("date", "atLeast"), ("date", "atMost"), ("date", "between"),
    ("datetime", "atLeast"), ("datetime", "atMost"), ("datetime", "between"),
}
MAX_SET_VALUES = 50
# A set's «(leer)»: the empty member of `in` — an empty text in a text's JSON array, an empty code
# in an enum's list — keeps the records without a value beside the values ticked (ADR-397).
EMPTY_SET_VALUE = ""

# Applied, not yet served (KAN-1204; ADR-397): a text's set. The kit's one filter editor can offer
# it only with the values to tick, which the list must hand it and no endpoint gives yet; the SPA's
# `grid-filters-are-applied.test.ts` holds every served condition to one a screen can offer. A
# request that names it is applied all the same. A date's bounds and «Nur leere» are served since
# UIR-01 PR 3e: the kit's editor offers them (a list still on the Filter Builder shows one from a
# link or a view, removable, until it moves in UIR-02…04).
NOT_YET_SERVED: frozenset[tuple[str, str]] = frozenset({("text", "in")})

# The conditions that carry no value of their own.
_VALUELESS = frozenset({"today", "thisWeek", "thisMonth", "thisYear", IS_EMPTY})
_PERIOD_OF = {"today": "day", "thisWeek": "week", "thisMonth": "month", "thisYear": "year"}

# The bounds every N-days condition takes (the contact list's own, KAN-474).
MAX_FILTER_DAYS = 36500
MAX_TEXT_FILTER_LENGTH = 200
# The calendar days a date filter takes: a veteran car's first registration
# (KAN-535 accepts pre-1981 cars) is well inside; the bounds keep the day
# arithmetic and the UTC bind clear of year 1 and year 9999, which overflow.
MIN_FILTER_YEAR = 1800
MAX_FILTER_YEAR = 2999
_NUMBER = re.compile(r"^-?\d{1,12}(\.\d{1,4})?$")
_MONEY = re.compile(r"^-?\d{1,10}(\.\d{1,2})?$")
_DAYS = re.compile(r"^\d{1,5}$")
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


@dataclasses.dataclass(frozen=True)
class ColumnSpec:
    """One grid column of an entity: what the API calls it, the mapped
    column it reads, sorts and filters on, its value type, and how the grid
    names and shows it.

    - `enum`: the Python enum of an `enum` column (its `.value`s are the
      stored codes the filter takes and the schema lists).
    - `enum_label_prefix`: the i18n key prefix of an enum's option labels
      (`<prefix>.<code>`).
    - `operators`: a narrower set than the type allows — only with a reason
      in `operators_reason` (the PRD's justification, FR-UI-01).
    - `sortable=False` needs `not_sortable_reason` (FR-UI-01).
    - A derived column (no column of its own, e.g. a bucket computed on
      read) sorts by `sort_column` (inverted with `sort_inverted`) and
      filters through `filter_builder(operator, value)`.
    """

    api_name: str
    column: Any
    value_type: ValueType
    label_key: str
    default_visible: bool = False
    enum: type[_enum.Enum] | None = None
    enum_label_prefix: str | None = None
    operators: tuple[str, ...] | None = None
    operators_reason: str | None = None
    sortable: bool = True
    not_sortable_reason: str | None = None
    sort_column: Any = None
    sort_inverted: bool = False
    filter_builder: Callable[[str, Any], ColumnElement[bool]] | None = None
    # KAN-872 PR-3 (ADR-370): the column is a private figure — the response field's own mark. While
    # the request withholds it, the column neither sorts nor filters (422 `field_withheld`): a sort
    # or a bracketing filter, and the cursor that carries the sorted value, would give back the
    # figure the row sends as null.
    figure: PrivateFigure | None = None

    def __post_init__(self) -> None:
        if self.value_type == "enum" and (self.enum is None or self.enum_label_prefix is None):
            raise ValueError(f"{self.api_name}: an enum column names its enum and its label prefix")
        if not self.sortable and not self.not_sortable_reason:
            raise ValueError(f"{self.api_name}: a column that is not sortable says why (FR-UI-01)")
        allowed = OPERATORS_BY_TYPE[self.value_type]
        if self.operators is not None:
            if not self.operators_reason:
                raise ValueError(f"{self.api_name}: a narrowed operator set says why")
            if not set(self.operators) <= set(allowed):
                raise ValueError(f"{self.api_name}: operators outside its type's set")
        if self.column is None and (self.sort_column is None or self.filter_builder is None):
            raise ValueError(f"{self.api_name}: a derived column names its sort column and filter")

    @property
    def allowed_operators(self) -> tuple[str, ...]:
        if self.operators is not None:
            return self.operators
        return tuple(op for op in OPERATORS_BY_TYPE[self.value_type] if op != IS_EMPTY or self._can_be_empty())

    def _can_be_empty(self) -> bool:
        """«Nur leere» is offered where a record can lack the value: on a mapped
        column that is nullable (a text's empty one counts too). Never on a NOT NULL
        column, which always holds a value (Anto, 2026-12-21, «A»; ADR-397), nor on a
        derived column (its builder does not answer it unless `operators` names it)
        nor on a worked-out expression — such a column offers it by naming it in
        `operators`, its builder or expression answering it (KAN-1287)."""

        if self.filter_builder is not None or self.column is None:
            return False
        columns = getattr(getattr(self.column, "property", None), "columns", None)
        if not (columns and len(columns) == 1 and isinstance(columns[0], Column)):
            # A worked-out expression (a CASE, a coalesce, an IS NULL): whether it can be empty is
            # not known here, and offering a condition that always finds nothing misleads.
            return False
        return bool(columns[0].nullable)

    @property
    def enum_codes(self) -> tuple[str, ...]:
        assert self.enum is not None
        return tuple(str(member.value) for member in self.enum)


Registry = tuple[ColumnSpec, ...]


def by_name(registry: Registry) -> dict[str, ColumnSpec]:
    names = [spec.api_name for spec in registry]
    if len(names) != len(set(names)):
        raise ValueError("a registry names each field once")
    return {spec.api_name: spec for spec in registry}


# --- The served schema ---------------------------------------------------------


class GridFieldOption(CamelModel):
    value: str
    label_key: str


class GridField(CamelModel):
    field: str
    type: ValueType
    operators: list[str]
    sortable: bool
    label_key: str
    default_visible: bool
    # KAN-872 PR-4: the column's figure is withheld from this session («ohne Preise») — the grid
    # leaves the column out instead of drawing empty cells. The server's word, so no screen keeps a
    # list of price columns of its own.
    withheld: bool
    options: list[GridFieldOption] | None = None


class GridSchemaRead(CamelModel):
    """KAN-461: an entity's column registry as the grid derives it — every
    field, its type, the operators it takes, whether it sorts, its label key
    and (an enum) its options."""

    fields: list[GridField]


def _withheld(spec: ColumnSpec) -> bool:
    return spec.figure is not None and spec.figure.hidden()


def grid_schema(registry: Registry) -> GridSchemaRead:
    return GridSchemaRead(
        fields=[
            GridField(
                field=spec.api_name,
                type=spec.value_type,
                # KAN-872 PR-3: a column whose figure this request withholds offers neither (the
                # list refuses both, `_refuse_withheld`), so the grid never offers what it refuses.
                operators=(
                    []
                    if _withheld(spec)
                    else [op for op in spec.allowed_operators if (spec.value_type, op) not in NOT_YET_SERVED]
                ),
                sortable=spec.sortable and not _withheld(spec),
                label_key=spec.label_key,
                default_visible=spec.default_visible,
                withheld=_withheld(spec),
                options=(
                    [GridFieldOption(value=code, label_key=f"{spec.enum_label_prefix}.{code}") for code in spec.enum_codes]
                    if spec.value_type == "enum"
                    else None
                ),
            )
            for spec in registry
        ]
    )


# --- Filters -------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class Filter:
    spec: ColumnSpec
    operator: str
    value: Any


def _refuse(reason: str, message: str, **details: Any) -> UnprocessableEntityError:
    return UnprocessableEntityError(message, details={"reason": reason, "param": "filter", **details})


def _parse_decimal(raw: str, pattern: re.Pattern[str], field: str) -> decimal.Decimal:
    if not pattern.fullmatch(raw):
        raise _refuse("invalid_filter_value", f"'{raw}' is not a number for '{field}'.", field=field, value=raw)
    return decimal.Decimal(raw)


def _parse_value(spec: ColumnSpec, operator: str, raw: str | None) -> Any:
    field = spec.api_name
    if operator in _VALUELESS:
        if raw not in (None, ""):
            raise _refuse("invalid_filter_value", f"'{operator}' takes no value.", field=field)
        return None
    if raw is None or raw == "":
        raise _refuse("invalid_filter_value", f"'{field}:{operator}' needs a value.", field=field)
    kind = spec.value_type
    if kind == "text":
        if operator == "in":
            return _set_with_empty(spec, _parse_text_set(raw, field))
        if len(raw) > MAX_TEXT_FILTER_LENGTH:
            raise _refuse("invalid_filter_value", f"The value for '{field}' is too long.", field=field)
        return raw
    if kind == "enum":
        codes = raw.split(",") if operator == "in" else [raw]
        if len(codes) > MAX_SET_VALUES:
            raise _refuse("invalid_filter_value", f"At most {MAX_SET_VALUES} values for '{field}'.", field=field)
        if operator == "in":
            codes = _set_with_empty(spec, codes)
        unknown = [code for code in codes if code != EMPTY_SET_VALUE and code not in spec.enum_codes]
        if unknown or not codes:
            raise _refuse(
                "invalid_filter_value", f"Unknown value for '{field}'.", field=field, value=raw,
                allowed=list(spec.enum_codes),
            )
        return codes if operator == "in" else codes[0]
    if kind in ("number", "money"):
        pattern = _MONEY if kind == "money" else _NUMBER
        if operator == "between":
            parts = raw.split(",")
            if len(parts) != 2:
                raise _refuse("invalid_filter_value", f"'between' takes two values for '{field}'.", field=field)
            low, high = (_parse_decimal(part, pattern, field) for part in parts)
            if low > high:
                raise _refuse("invalid_filter_value", f"'between' needs the lower bound first for '{field}'.", field=field)
            return (low, high)
        return _parse_decimal(raw, pattern, field)
    if kind in ("date", "datetime"):
        if operator in ("inTheLastDays", "moreThanDaysAgo"):
            if not _DAYS.fullmatch(raw) or int(raw) > MAX_FILTER_DAYS:
                raise _refuse("invalid_filter_value", f"A day count 0…{MAX_FILTER_DAYS} for '{field}'.", field=field)
            return int(raw)
        if operator == "between":
            parts = raw.split(",")
            if len(parts) != 2:
                raise _refuse("invalid_filter_value", f"'between' takes two dates for '{field}'.", field=field)
            first, last = (_parse_day(part, field) for part in parts)
            if first > last:
                raise _refuse("invalid_filter_value", f"'between' needs the earlier day first for '{field}'.", field=field)
            return (first, last)
        return _parse_day(raw, field)
    if kind == "boolean":
        if raw not in ("true", "false"):
            raise _refuse("invalid_filter_value", f"'true' or 'false' for '{field}'.", field=field, value=raw)
        return raw == "true"
    raise AssertionError(kind)


def _parse_day(raw: str, field: str) -> dt.date:
    try:
        if not _ISO_DATE.fullmatch(raw):
            raise ValueError(raw)
        day = dt.date.fromisoformat(raw)
        # A day the session zone's arithmetic and the UTC bind can take
        # (9999-12-31 + 1 day, or year 1 in UTC, overflow into a 500).
        if not MIN_FILTER_YEAR <= day.year <= MAX_FILTER_YEAR:
            raise ValueError(raw)
        return day
    except ValueError:
        raise _refuse("invalid_filter_value", f"A date YYYY-MM-DD for '{field}'.", field=field, value=raw) from None


def _parse_text_set(raw: str, field: str) -> list[str]:
    """A text set is a JSON array of strings: a value may hold a comma
    («Zürich, Altstetten»), so a comma cannot separate them."""

    try:
        values = json.loads(raw)
    except ValueError:
        values = None
    if (
        not isinstance(values, list)
        or not values
        or len(values) > MAX_SET_VALUES
        or not all(isinstance(v, str) and len(v) <= MAX_TEXT_FILTER_LENGTH for v in values)
    ):
        raise _refuse(
            "invalid_filter_value",
            f"'in' takes a JSON array of 1…{MAX_SET_VALUES} texts for '{field}'.", field=field, value=raw,
        )
    return values


def _set_with_empty(spec: ColumnSpec, values: list[str]) -> list[str]:
    """A set's «(leer)» is its empty member (`EMPTY_SET_VALUE`, ADR-397): the records without a value
    beside the values ticked. Taken once, and only where the field offers «Nur leere»."""

    field = spec.api_name
    empties = values.count(EMPTY_SET_VALUE)
    if empties > 1:
        raise _refuse("invalid_filter_value", f"A set names «(leer)» once for '{field}'.", field=field)
    if empties and IS_EMPTY not in spec.allowed_operators:
        raise _refuse("invalid_filter_value", f"'{field}' always holds a value: no «(leer)» in its set.", field=field)
    return values


def _refuse_withheld(spec: ColumnSpec) -> None:
    if _withheld(spec):
        raise _refuse(
            "field_withheld",
            f"'{spec.api_name}' is not shown to this reader, so it neither sorts nor filters.",
            field=spec.api_name,
        )


def parse_filters(raw_filters: Sequence[str] | None, registry: Registry) -> list[Filter]:
    """Each `field:operator[:value]` — split at the first two colons, so a
    text value may hold colons of its own."""

    specs = by_name(registry)
    parsed: list[Filter] = []
    for raw in raw_filters or ():
        parts = raw.split(":", 2)
        if len(parts) < 2 or not parts[0] or not parts[1]:
            raise _refuse("filter_malformed", f"Invalid filter '{raw}' — expected 'field:operator[:value]'.", value=raw)
        name, operator = parts[0], parts[1]
        value = parts[2] if len(parts) == 3 else None
        spec = specs.get(name)
        if spec is None:
            raise _refuse("unknown_field", f"Unknown filter field '{name}'.", field=name, allowed=sorted(specs))
        _refuse_withheld(spec)
        if operator not in spec.allowed_operators:
            raise _refuse(
                "operator_not_allowed", f"'{operator}' is not a condition of '{name}'.", field=name,
                operator=operator, allowed=list(spec.allowed_operators),
            )
        parsed.append(Filter(spec=spec, operator=operator, value=_parse_value(spec, operator, value)))
    return parsed


def _not_or_null(column: Any, clause: ColumnElement[bool]) -> ColumnElement[bool]:
    """«ist nicht» keeps the rows without a value (ADR-102): a car with no
    colour is not «red»."""

    return or_(column.is_(None), ~clause)


def _date_bounds(spec: ColumnSpec, start: dt.datetime | None, end: dt.datetime | None) -> ColumnElement[bool]:
    """[start, end) on the column — as calendar days for a date column."""

    column = spec.column
    clauses = []
    if start is not None:
        clauses.append(column >= (start.date() if spec.value_type == "date" else start))
    if end is not None:
        clauses.append(column < (end.date() if spec.value_type == "date" else end))
    return and_(true(), *clauses)


def _next_period_start(period: str, start: dt.datetime) -> dt.datetime:
    day = start.date()
    if period == "day":
        nxt = day + dt.timedelta(days=1)
    elif period == "week":
        nxt = day + dt.timedelta(days=7)
    elif period == "month":
        nxt = (day.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    else:
        nxt = day.replace(year=day.year + 1)
    return start_of_day(nxt)


def _composed_clause(spec: ColumnSpec, operator: str, value: Any) -> ColumnElement[bool]:
    """An ADR-377 condition built from a derived column's own conditions
    (`_COMPOSED`), so its builder answers it exactly."""

    build = spec.filter_builder
    assert build is not None
    if operator == "in":
        return or_(false(), *(build(IS_EMPTY, None) if v == EMPTY_SET_VALUE else build("equals", v) for v in value))
    first, last = value if operator == "between" else (
        (value, None) if operator == "atLeast" else (None, value)
    )
    clauses = []
    if first is not None:
        clauses.append(build("after", first - dt.timedelta(days=1)))
    if last is not None:
        clauses.append(build("before", last + dt.timedelta(days=1)))
    return and_(true(), *clauses)


def _is_empty(spec: ColumnSpec) -> ColumnElement[bool]:
    column = spec.column
    if spec.value_type == "text":
        return or_(column.is_(None), column == "")
    return column.is_(None)


def contains_pattern(needle: str) -> str:
    """The LIKE pattern of a text that contains `needle` as typed; the escape character is «/»."""

    return "%" + needle.replace("/", "//").replace("%", "/%").replace("_", "/_") + "%"


def filter_clause(item: Filter) -> ColumnElement[bool]:
    spec, operator, value = item.spec, item.operator, item.value
    if spec.filter_builder is not None:
        if (spec.value_type, operator) in _COMPOSED:
            return _composed_clause(spec, operator, value)
        return spec.filter_builder(operator, value)
    column = spec.column
    kind = spec.value_type
    if operator == IS_EMPTY:
        return _is_empty(spec)
    if operator == "in" and EMPTY_SET_VALUE in value:
        rest = [v for v in value if v != EMPTY_SET_VALUE]
        ticked = [filter_clause(Filter(spec, "in", rest))] if rest else []
        return or_(_is_empty(spec), *ticked)
    if kind == "text":
        if operator == "in":
            return func.lower(column).in_([v.lower() for v in value])
        if operator == "contains":
            # `lower() LIKE`: ILIKE folds the value and the pattern anew on every row, twice the time (KAN-1112).
            # Postgres folds both sides, as ILIKE did: Python's `lower()` writes «İ» and a last «Σ» another way.
            return func.lower(column).like(func.lower(literal(contains_pattern(value))), escape="/")
        same = func.lower(column) == value.lower()
        return same if operator == "equals" else _not_or_null(column, same)
    if kind == "enum":
        enum_cls = spec.enum
        assert enum_cls is not None
        if operator == "in":
            return column.in_([enum_cls(code) for code in value])
        same = column == enum_cls(value)
        return same if operator == "is" else _not_or_null(column, same)
    if kind in ("number", "money"):
        if operator == "between":
            low, high = value
            return and_(column >= low, column <= high)
        return {
            "equals": lambda: column == value,
            "greaterThan": lambda: column > value,
            "lessThan": lambda: column < value,
            "atLeast": lambda: column >= value,
            "atMost": lambda: column <= value,
        }[operator]()
    if kind == "boolean":
        return column.is_(value)
    # date / datetime — half-open day ranges in the session time zone.
    today, _zone = today_in_session_zone()
    tomorrow = start_of_day(today + dt.timedelta(days=1))
    if operator in _PERIOD_OF:
        period = _PERIOD_OF[operator]
        start = start_of_current_period(period)  # type: ignore[arg-type]
        return _date_bounds(spec, start, _next_period_start(period, start))
    if operator == "inTheLastDays":
        return _date_bounds(spec, start_of_day_days_ago(value), tomorrow)
    if operator == "moreThanDaysAgo":
        return _date_bounds(spec, None, start_of_day_days_ago(value))
    if operator in ("atLeast", "atMost", "between"):
        first, last = value if operator == "between" else (
            (value, None) if operator == "atLeast" else (None, value)
        )
        return _date_bounds(
            spec,
            start_of_day(first) if first is not None else None,
            start_of_day(last + dt.timedelta(days=1)) if last is not None else None,
        )
    day_start = start_of_day(value)
    next_day = start_of_day(value + dt.timedelta(days=1))
    if operator == "on":
        return _date_bounds(spec, day_start, next_day)
    if operator == "before":
        return _date_bounds(spec, None, day_start)
    return _date_bounds(spec, next_day, None)  # after


def filter_clauses(filters: Sequence[Filter]) -> list[ColumnElement[bool]]:
    return [filter_clause(item) for item in filters]


# --- Sort and cursor -------------------------------------------------------------


def _sort_column(spec: ColumnSpec) -> Any:
    return spec.sort_column if spec.sort_column is not None else spec.column


def parse_list_sort(sort: str | None, registry: Registry, *, default: Sequence[tuple[str, str]]) -> list[SortField]:
    """`field:dir[,field:dir]` over the registry; `default` (field, dir)
    pairs when the request names none. Unknown or repeated fields, a bad
    direction or a field that does not sort are 422s (U-02)."""

    specs = by_name(registry)
    pairs: list[tuple[str, str]] = []
    if sort:
        for raw_part in sort.split(","):
            part = raw_part.strip()
            if not part:
                continue
            name, sep, direction = part.partition(":")
            if not sep:
                raise UnprocessableEntityError(
                    f"Invalid sort spec '{part}' — expected 'field:asc' or 'field:desc'.",
                    details={"reason": "sort_malformed", "sort": part},
                )
            pairs.append((name, direction))
    pairs = pairs or list(default)
    fields: list[SortField] = []
    seen: set[str] = set()
    for name, direction in pairs:
        spec = specs.get(name)
        if spec is None:
            raise UnprocessableEntityError(
                f"Unknown sort field '{name}'.", details={"reason": "unknown_field", "field": name, "allowed": sorted(specs)}
            )
        _refuse_withheld(spec)
        if not spec.sortable:
            raise UnprocessableEntityError(
                f"'{name}' does not sort: {spec.not_sortable_reason}",
                details={"reason": "field_not_sortable", "field": name},
            )
        if direction not in ("asc", "desc"):
            raise UnprocessableEntityError(
                f"Invalid sort direction '{direction}' for field '{name}' — must be 'asc' or 'desc'.",
                details={"reason": "sort_malformed", "field": name, "direction": direction},
            )
        if name in seen:
            raise UnprocessableEntityError(
                f"Sort field '{name}' was specified more than once.", details={"reason": "sort_malformed", "field": name}
            )
        seen.add(name)
        column = _sort_column(spec)
        if spec.sort_inverted:
            direction = "desc" if direction == "asc" else "asc"
        fields.append(SortField(api_name=name, column=column, direction=direction, nullable=sort_field_nullable(column)))
    return fields


# --- One call ----------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class ListQuery:
    filters: list[Filter]
    sort_fields: list[SortField]
    limit: int
    cursor: str | None


def parse_list_query(
    registry: Registry,
    *,
    filters: Sequence[str] | None,
    sort: str | None,
    default_sort: Sequence[tuple[str, str]],
    limit: int,
    cursor: str | None,
    extra_filters: Sequence[Filter] = (),
) -> ListQuery:
    """Every 4xx a list request can earn, before any query runs."""

    return ListQuery(
        filters=[*extra_filters, *parse_filters(filters, registry)],
        sort_fields=parse_list_sort(sort, registry, default=default_sort),
        limit=limit,
        cursor=cursor,
    )


_STAFF_SCOPE_TOKEN = object()


@dataclasses.dataclass(frozen=True)
class PlatformStaffScope:
    """KAN-1231: the scope of a list that spans every Betrieb, read by Nexotec
    platform staff only (the platform-wide support-session log, FR-A-15). It
    adds no predicate, so it is never made from a request's data: only
    `platform_staff_scope` makes one, from a principal holding `platform_admin`.
    A tenant-scoped list passes its predicates, as before."""

    staff_user_id: uuid.UUID
    _token: object = dataclasses.field(repr=False, compare=False)

    def __post_init__(self) -> None:
        if self._token is not _STAFF_SCOPE_TOKEN:
            raise ValueError("a platform staff scope is made by platform_staff_scope(principal)")


def platform_staff_scope(principal: Principal) -> PlatformStaffScope:
    """Every Betrieb's rows, for a principal holding `platform_admin`; anyone
    else is refused (403) — the route's own gate stays the first one."""

    if AccessRole.PLATFORM_ADMIN not in principal.roles:
        raise ForbiddenError("Only platform staff read a list across every business.")
    return PlatformStaffScope(staff_user_id=principal.user_id, _token=_STAFF_SCOPE_TOKEN)


# `run_list_query(keys=…)`: so few matches are read by their ids.
FEW_MATCHES = 200


def _count_and_few(
    db: Session, keys: Select[tuple[uuid.UUID]], *, threshold: int
) -> tuple[int, bool, list[uuid.UUID] | None]:
    """`count_capped`'s answer for `keys`, and the ids themselves when there are few and none is left out:
    one statement, so the records are looked for once. Past the threshold the ids are some of the matches,
    in no order, and no page may be cut from them."""

    capped = keys.limit(threshold + 1).subquery()
    rows = db.execute(select(capped.c[0], func.count().over()).limit(FEW_MATCHES + 1)).all()
    n = rows[0][1] if rows else 0
    if n > threshold:
        return threshold, True, None
    return n, False, [key for key, _n in rows] if n <= FEW_MATCHES else None


def run_list_query(
    db: Session,
    stmt: Select,
    *,
    model: type,
    scope: Sequence[ColumnElement[bool]] | PlatformStaffScope,
    query: ListQuery,
    count_threshold: int,
    keys: Select[tuple[uuid.UUID]] | None = None,
) -> tuple[list[Any], str | None, int, bool]:
    """The page, the next cursor, the capped count and whether it is an
    estimate. `scope` is the entity's own tenant (or group) predicates — a
    required, non-empty argument: no list runs unscoped — or, for a list
    that spans every Betrieb, the named `PlatformStaffScope` (KAN-1231).

    `keys` (KAN-1112) is for a list whose columns all stand on one table that
    is not `model`'s: the ids of `stmt`'s records, read there alone, scoped by
    the caller. The records are counted on it, without `stmt`'s join; and when
    there are at most `FEW_MATCHES`, those are the page's only candidates, so
    the table is read through once, not a second time in the sort's order."""

    if isinstance(scope, PlatformStaffScope):
        predicates: Sequence[ColumnElement[bool]] = ()
    elif not scope:
        raise ValueError("a list query runs inside its scope (rule 7)")
    else:
        predicates = scope
    clauses = filter_clauses(query.filters)
    stmt = stmt.where(*predicates, *clauses)
    if keys is None:
        total, is_estimate = count_capped(db, stmt, threshold=count_threshold)
    else:
        total, is_estimate, few = _count_and_few(db, keys.where(*clauses), threshold=count_threshold)
        if few is not None:
            stmt = stmt.where(model.id.in_(few))  # type: ignore[attr-defined]
    params = SortPageParams(
        limit=query.limit, cursor=decode_cursor_for_sort(query.cursor, query.sort_fields), sort_fields=query.sort_fields
    )
    rows = list(db.scalars(paginate_query_sorted(stmt, model=model, params=params)).all())
    page, next_cursor = build_page_for_sort(rows, params)
    return page, next_cursor, total, is_estimate
