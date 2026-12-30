"""Planning's copy of a Betrieb's fixed breaks, owned by worktime (ADR-522 (4); KAN-1874).

One row per break, as `worktime.break.changed` states it. A removed break stays as a row with `removed`: an older
fact that arrives later must not bring it back. `source_version` is the owner's version, and an older one changes
nothing. The location's name is not copied: a break is looked up by the location of the planner's own resource and
never shown with it. No actor columns: only the consumer writes here.
"""

import datetime as dt
import uuid

from sqlalchemy import Boolean, CheckConstraint, Integer, SmallInteger, String, Time, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import PrimaryKeyMixin, utcnow
from app.core.types import GUID, UTCDateTime
from app.db import Base
from app.planning.models.resource import LABEL_LENGTH
from app.planning.models.tenancy import PlanningTenantMixin


class FixedBreak(PrimaryKeyMixin, PlanningTenantMixin, Base):
    __tablename__ = "planning_break"
    __table_args__ = (
        UniqueConstraint("tenant_id", "break_id", name="uq_planning_break_tenant_break"),
        CheckConstraint("starts_at < ends_at", name="ck_planning_break_interval"),
        CheckConstraint("weekdays BETWEEN 1 AND 127", name="ck_planning_break_weekdays"),
    )

    break_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, comment="Owned by the worktime context (WorktimeBreak.id). No DB-level FK."
    )
    source_version: Mapped[int] = mapped_column(Integer, nullable=False)
    removed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    name: Mapped[str] = mapped_column(String(LABEL_LENGTH), nullable=False)
    # Local wall-clock times (Europe/Zurich).
    starts_at: Mapped[dt.time] = mapped_column(Time, nullable=False)
    ends_at: Mapped[dt.time] = mapped_column(Time, nullable=False)
    # One bit per ISO weekday: Monday 1, Tuesday 2, … Sunday 64.
    weekdays: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    # None: every location.
    location_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the platform context (Location.id). No DB-level FK."
    )
    counts_as_working_time: Mapped[bool] = mapped_column(Boolean, nullable=False)
    applied_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
