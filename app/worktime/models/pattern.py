"""A person's working pattern, valid from a day until the next one starts (FR-Z-12). The one in
force on a day is the latest whose `valid_from` is not after it; earlier ones are kept. A pattern
without any day is a person who does not work; no pattern in force means the hours are unknown.

`stamps` («Stempelt Kommen und Gehen») is dated with the pattern, so changing it never changes a
day past. The days are a copy: `template_name` says which template they came from and
`template_adapted` that they were changed since; the template itself may go."""

import datetime as dt
import uuid

from sqlalchemy import Boolean, CheckConstraint, Date, ForeignKeyConstraint, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import PrimaryKeyMixin, TimestampMixin
from app.core.types import GUID
from app.db import Base
from app.worktime.models.day_hours import DayHoursMixin, day_hours_checks
from app.worktime.models.template import NAME_LENGTH
from app.worktime.models.tenancy import WorktimeTenantMixin


class WorktimePattern(PrimaryKeyMixin, WorktimeTenantMixin, TimestampMixin, Base):
    __tablename__ = "worktime_pattern"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_worktime_pattern_id_tenant_id"),
        UniqueConstraint("person_id", "valid_from", name="uq_worktime_pattern_person_valid_from"),
        ForeignKeyConstraint(
            ["person_id", "tenant_id"],
            ["worktime_person.id", "worktime_person.tenant_id"],
            name="fk_worktime_pattern_person_tenant",
        ),
        CheckConstraint(
            "template_adapted = false OR template_name IS NOT NULL", name="ck_worktime_pattern_adapted_has_template"
        ),
    )

    person_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
    valid_from: Mapped[dt.date] = mapped_column(Date, nullable=False)
    stamps: Mapped[bool] = mapped_column(Boolean, nullable=False)
    # Week 1 is the Monday week holding `valid_from`; without a second week only week 1 has days.
    two_weeks: Mapped[bool] = mapped_column(Boolean, nullable=False)
    template_name: Mapped[str | None] = mapped_column(String(NAME_LENGTH), nullable=True)
    template_adapted: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )


class WorktimePatternDay(PrimaryKeyMixin, WorktimeTenantMixin, DayHoursMixin, Base):
    __tablename__ = "worktime_pattern_day"
    __table_args__ = (
        UniqueConstraint("pattern_id", "week", "weekday", name="uq_worktime_pattern_day_pattern_week_weekday"),
        ForeignKeyConstraint(
            ["pattern_id", "tenant_id"],
            ["worktime_pattern.id", "worktime_pattern.tenant_id"],
            name="fk_worktime_pattern_day_pattern_tenant",
        ),
        *day_hours_checks("worktime_pattern_day"),
    )

    pattern_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
