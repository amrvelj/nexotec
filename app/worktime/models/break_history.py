"""What a fixed break was on a past day, and who did not take one (FR-Z-09, FR-Z-10; KAN-1878).

`WorktimeBreakState`: one row per change of a `WorktimeBreak`, with the whole break and the day from which it
holds. What held on a day is the row with the highest version among those that hold from that day or an
earlier one, so a break changed or removed today leaves every day before as it was.

`WorktimeBreakMark`: «Pause nicht gemacht» of one person, day and break, or that word taken back. The last one
holds. Without any the break is taken.

Neither is ever changed or removed (Z-RULE-1, ADR-276).
"""

import datetime as dt
import uuid

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    String,
    Time,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.append_only import refuse_changes_on
from app.core.base import PrimaryKeyMixin
from app.core.types import GUID, UTCDateTime
from app.db import Base
from app.worktime.models.person import LABEL_LENGTH
from app.worktime.models.template import NAME_LENGTH
from app.worktime.models.tenancy import WorktimeTenantMixin

_BREAK = ["worktime_break.id", "worktime_break.tenant_id"]


class WorktimeBreakState(PrimaryKeyMixin, WorktimeTenantMixin, Base):
    __tablename__ = "worktime_break_state"
    __table_args__ = (
        ForeignKeyConstraint(["break_id", "tenant_id"], _BREAK, name="fk_worktime_break_state_break_tenant"),
        UniqueConstraint("break_id", "version", name="uq_worktime_break_state_break_id_version"),
        CheckConstraint("starts_at < ends_at", name="ck_worktime_break_state_interval"),
        CheckConstraint("weekdays BETWEEN 1 AND 127", name="ck_worktime_break_state_weekdays"),
    )

    break_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
    # That of the break after the write.
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    # The local day (Europe/Zurich) of the write, which it holds on already.
    valid_from: Mapped[dt.date] = mapped_column(Date, nullable=False)
    # From that day there is no such break; the rest is how it last stood.
    removed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    name: Mapped[str] = mapped_column(String(NAME_LENGTH), nullable=False)
    starts_at: Mapped[dt.time] = mapped_column(Time, nullable=False)
    ends_at: Mapped[dt.time] = mapped_column(Time, nullable=False)
    weekdays: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    # Without a label: no screen names the location of an earlier state.
    location_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the platform context (Location.id). No DB-level FK."
    )
    counts_as_working_time: Mapped[bool] = mapped_column(Boolean, nullable=False)


class WorktimeBreakMark(PrimaryKeyMixin, WorktimeTenantMixin, Base):
    __tablename__ = "worktime_break_mark"
    __table_args__ = (
        ForeignKeyConstraint(
            ["person_id", "tenant_id"],
            ["worktime_person.id", "worktime_person.tenant_id"],
            name="fk_worktime_break_mark_person_tenant",
        ),
        ForeignKeyConstraint(["break_id", "tenant_id"], _BREAK, name="fk_worktime_break_mark_break_tenant"),
        Index("ix_worktime_break_mark_person_day", "person_id", "day"),
    )

    person_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
    day: Mapped[dt.date] = mapped_column(Date, nullable=False)
    break_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
    # As it was called on that day.
    break_name: Mapped[str] = mapped_column(String(NAME_LENGTH), nullable=False)
    # False: «nicht gemacht». True: taken back, it was taken after all.
    taken: Mapped[bool] = mapped_column(Boolean, nullable=False)
    marked_by: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, comment="Owned by the platform context (User.id). No DB-level FK."
    )
    # As it stood then.
    marked_by_name: Mapped[str] = mapped_column(String(LABEL_LENGTH), nullable=False)
    marked_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)


# The migration `72e9c04fb1a6` installs the same triggers.
refuse_changes_on(WorktimeBreakState.__table__)  # type: ignore[arg-type]
refuse_changes_on(WorktimeBreakMark.__table__)  # type: ignore[arg-type]
