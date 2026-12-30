"""location_opening_hours + location_closure (KAN-204; Dealer Administration
PRD › Locations, D-A-27): when a site is open, and when it is closed beyond
the cantonal holidays.

**Opening hours are stored per department, always** (A-20 → D-A-27): one row
per (location, department, weekday) the site is open, Sales, Service and
Parts alike. The "same for all departments" mode of the screen — the default
— writes identical rows for the three, so the schema never changes when a
four-person garage grows into separate counters. A weekday without a row is
closed. Each day has one interval and an optional second one (the lunch
break). Times are local wall-clock times at the site (Europe/Zurich), never
instants.

**Closures** are the dealer's own days beyond the cantonal holidays, which
come from the location's `holiday_calendar` and are not typed here (KAN-1882).
Two kinds: an extra free day (paid; a whole day, a morning or an afternoon,
and «every year» if wished) and Betriebsferien (whole days people take from
their own holidays). `services/closure_days.py` reads which days they are.

Both are platform-owned children of `location`, so the FKs are real.
"""

import datetime as dt
import enum
import uuid

from sqlalchemy import Boolean, CheckConstraint, Date, ForeignKey, SmallInteger, String, Time, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import PrimaryKeyMixin, TimestampMixin, VersionedMixin
from app.core.enum_type import StoredEnum
from app.core.types import GUID
from app.db import Base


class LocationDepartment(str, enum.Enum):
    SALES = "sales"
    SERVICE = "service"
    PARTS = "parts"


class LocationOpeningHours(PrimaryKeyMixin, Base):
    """One open weekday of one department. Replaced as a set with the
    location's version (the hours PUT), so the rows carry no version of their
    own."""

    __tablename__ = "location_opening_hours"
    __table_args__ = (
        UniqueConstraint(
            "location_id", "department", "weekday", name="uq_location_opening_hours_location_department_weekday"
        ),
        CheckConstraint("weekday BETWEEN 1 AND 7", name="ck_location_opening_hours_weekday"),
        CheckConstraint("opens_at < closes_at", name="ck_location_opening_hours_interval"),
        CheckConstraint(
            "(second_opens_at IS NULL AND second_closes_at IS NULL) OR "
            "(second_opens_at IS NOT NULL AND second_closes_at IS NOT NULL "
            "AND closes_at < second_opens_at AND second_opens_at < second_closes_at)",
            name="ck_location_opening_hours_second_interval",
        ),
    )

    location_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("location.id"), nullable=False, index=True)
    department: Mapped[LocationDepartment] = mapped_column(StoredEnum(LocationDepartment, length=16), nullable=False)
    # ISO 8601: 1 = Monday … 7 = Sunday.
    weekday: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    opens_at: Mapped[dt.time] = mapped_column(Time, nullable=False)
    closes_at: Mapped[dt.time] = mapped_column(Time, nullable=False)
    second_opens_at: Mapped[dt.time | None] = mapped_column(Time, nullable=True)
    second_closes_at: Mapped[dt.time | None] = mapped_column(Time, nullable=True)


class ClosureKind(str, enum.Enum):
    EXTRA_FREE_DAY = "extra_free_day"
    COMPANY_HOLIDAYS = "company_holidays"


class ClosureDayPart(str, enum.Enum):
    WHOLE = "whole"
    MORNING = "morning"
    AFTERNOON = "afternoon"


class LocationClosure(PrimaryKeyMixin, VersionedMixin, TimestampMixin, Base):
    """A closure period of one site, both days inclusive. `services/closure_days.py::shape_error` says
    the same as the last two checks, for the refusal."""

    __tablename__ = "location_closure"
    __table_args__ = (
        CheckConstraint("starts_on <= ends_on", name="ck_location_closure_period"),
        CheckConstraint(
            "kind <> 'company_holidays' OR (day_part = 'whole' AND NOT every_year)",
            name="ck_location_closure_company_holidays",
        ),
        CheckConstraint(
            "(day_part = 'whole' AND NOT every_year) OR starts_on = ends_on", name="ck_location_closure_single_day"
        ),
    )

    location_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("location.id"), nullable=False, index=True)
    starts_on: Mapped[dt.date] = mapped_column(Date, nullable=False)
    ends_on: Mapped[dt.date] = mapped_column(Date, nullable=False)
    reason: Mapped[str] = mapped_column(String(200), nullable=False)
    kind: Mapped[ClosureKind] = mapped_column(
        StoredEnum(ClosureKind, length=32), nullable=False, default=ClosureKind.COMPANY_HOLIDAYS
    )
    day_part: Mapped[ClosureDayPart] = mapped_column(
        StoredEnum(ClosureDayPart, length=16), nullable=False, default=ClosureDayPart.WHOLE
    )
    # From the year entered on; 29 February in leap years only.
    every_year: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
