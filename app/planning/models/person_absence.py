"""Planning's copy of the people's absences, owned by worktime (ADR-522 (4); KAN-1874).

One row per absence, whether or not its person is a planner person yet, as the facts `worktime.absence.*` state it.
A refused or withdrawn one stays as a row: an older fact that arrives later must not bring it back.
`source_version` is the owner's version, and an older one changes nothing.

Two labels: `category_label` for who may see what the absence is, and `everyone_label` for all others, null when
they may only be told «Abwesend» (Z-D-11). The period has the shape of `app/core/person_day.Period`. The person's
name is not copied: the planner shows the resource's. No actor columns: only the consumer writes here.
"""

import datetime as dt
import enum
import uuid
from typing import Any

from sqlalchemy import JSON, CheckConstraint, Date, Index, Integer, SmallInteger, Time, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import PrimaryKeyMixin, utcnow
from app.core.enum_type import StoredEnum
from app.core.person_day import DayPart
from app.core.types import GUID, UTCDateTime
from app.db import Base
from app.planning.models.tenancy import PlanningTenantMixin


class CopiedAbsenceState(enum.StrEnum):
    """As the owner states it. Only an approved one takes the person's time; a requested one is a hint."""

    REQUESTED = "requested"
    APPROVED = "approved"
    REFUSED = "refused"
    WITHDRAWN = "withdrawn"


class PersonAbsence(PrimaryKeyMixin, PlanningTenantMixin, Base):
    __tablename__ = "planning_absence"
    __table_args__ = (
        UniqueConstraint("tenant_id", "absence_id", name="uq_planning_absence_tenant_absence"),
        Index("ix_planning_absence_tenant_user_last_day", "tenant_id", "user_id", "last_day"),
        CheckConstraint("first_day <= last_day", name="ck_planning_absence_days"),
        CheckConstraint("weekdays BETWEEN 1 AND 127", name="ck_planning_absence_weekdays"),
        CheckConstraint(
            "(part = 'hours' AND starts_at IS NOT NULL AND ends_at IS NOT NULL AND starts_at < ends_at) OR "
            "(part <> 'hours' AND starts_at IS NULL AND ends_at IS NULL)",
            name="ck_planning_absence_hours",
        ),
    )

    absence_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, comment="Owned by the worktime context (WorktimeAbsence.id). No DB-level FK."
    )
    source_version: Mapped[int] = mapped_column(Integer, nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, comment="Owned by the platform context (User.id). No DB-level FK."
    )
    state: Mapped[CopiedAbsenceState] = mapped_column(StoredEnum(CopiedAbsenceState, length=16), nullable=False)
    # `name`, `nameTranslations`, `colour`, as stated.
    category_label: Mapped[dict[str, Any]] = mapped_column(JSON(), nullable=False)
    everyone_label: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    first_day: Mapped[dt.date] = mapped_column(Date, nullable=False)
    last_day: Mapped[dt.date] = mapped_column(Date, nullable=False)
    # A series: one bit per ISO weekday, Monday 1 … Sunday 64. None: every day.
    weekdays: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    # ISO dates in order.
    excluded_days: Mapped[list[str]] = mapped_column(JSON(), nullable=False)
    part: Mapped[DayPart] = mapped_column(StoredEnum(DayPart, length=16), nullable=False)
    starts_at: Mapped[dt.time | None] = mapped_column(Time, nullable=True)
    ends_at: Mapped[dt.time | None] = mapped_column(Time, nullable=True)
    applied_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
