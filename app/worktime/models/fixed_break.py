"""The Betrieb's fixed breaks (Znüni, midday; FR-Z-08): a time of day on some weekdays, at one
location or, with no location, at all of them. A break that does not count as working time is
taken off a person's hours.

The row is the break as it stands now. A removed one keeps its row (`removed_at`): days it held on, and who
did not take it, still name it. What it was before: `break_history.py`."""

import datetime as dt
import uuid

from sqlalchemy import Boolean, CheckConstraint, SmallInteger, String, Time, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import PrimaryKeyMixin, TimestampMixin, VersionedMixin
from app.core.types import GUID, UTCDateTime
from app.db import Base
from app.worktime.models.person import LABEL_LENGTH
from app.worktime.models.template import NAME_LENGTH
from app.worktime.models.tenancy import WorktimeTenantMixin


class WorktimeBreak(PrimaryKeyMixin, WorktimeTenantMixin, VersionedMixin, TimestampMixin, Base):
    __tablename__ = "worktime_break"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_worktime_break_id_tenant_id"),
        CheckConstraint("starts_at < ends_at", name="ck_worktime_break_interval"),
        CheckConstraint("weekdays BETWEEN 1 AND 127", name="ck_worktime_break_weekdays"),
        CheckConstraint(
            "(location_id IS NULL AND location_label IS NULL AND location_label_refreshed_at IS NULL) OR "
            "(location_id IS NOT NULL AND location_label IS NOT NULL AND location_label_refreshed_at IS NOT NULL)",
            name="ck_worktime_break_location",
        ),
    )

    name: Mapped[str] = mapped_column(String(NAME_LENGTH), nullable=False)
    starts_at: Mapped[dt.time] = mapped_column(Time, nullable=False)
    ends_at: Mapped[dt.time] = mapped_column(Time, nullable=False)
    # One bit per ISO weekday: Monday 1, Tuesday 2, … Sunday 64.
    weekdays: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    location_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the platform context (Location.id). No DB-level FK."
    )
    location_label: Mapped[str | None] = mapped_column(String(LABEL_LENGTH), nullable=True)
    location_label_refreshed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    counts_as_working_time: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # No list shows it any more, and no day from its removal on has it.
    removed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
