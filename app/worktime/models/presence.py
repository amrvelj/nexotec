"""When a person was at work (FR-Z-01 to FR-Z-06; KAN-1876): one row from «Kommen» to «Gehen», and
every change of its times.

`day` is the local day (Europe/Zurich) the presence started on, and stays. At most one is open per
person and day, by the database itself. An open one of an earlier day is what «Gehen fehlt» means:
nothing runs at midnight and no state says it, so none can be forgotten.

`started_at` and `ended_at` stand on whole minutes, as the clock on the wall shows them; seconds are
cut off, never rounded. `start_recorded_at` and `end_recorded_at` are the instants somebody tapped, or
entered it by hand (`entered`). No place is kept: neither where the phone was nor its address.

Times written by hand, an end given to an open presence among them, always leave a
`WorktimePresenceCorrection`; the nightly reconciliation reports times that have none.
"""

import datetime as dt
import enum
import uuid

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.append_only import refuse_changes_on
from app.core.base import PrimaryKeyMixin, TimestampMixin, VersionedMixin
from app.core.enum_type import StoredEnum
from app.core.types import GUID, UTCDateTime
from app.db import Base
from app.worktime.models.person import LABEL_LENGTH
from app.worktime.models.tenancy import WorktimeTenantMixin

CORRECTION_REASON_LENGTH = 500


class PresenceSource(str, enum.Enum):
    """Where a start or an end came from. The device is what the client says: shown, never relied on."""

    DESKTOP = "desktop"
    PHONE = "phone"
    ENTERED = "entered"


class WorktimePresence(PrimaryKeyMixin, WorktimeTenantMixin, VersionedMixin, TimestampMixin, Base):
    __tablename__ = "worktime_presence"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_worktime_presence_id_tenant_id"),
        ForeignKeyConstraint(
            ["person_id", "tenant_id"],
            ["worktime_person.id", "worktime_person.tenant_id"],
            name="fk_worktime_presence_person_tenant",
        ),
        CheckConstraint("ended_at >= started_at", name="ck_worktime_presence_interval"),
        CheckConstraint(
            "(ended_at IS NULL AND end_source IS NULL AND end_recorded_at IS NULL) OR "
            "(ended_at IS NOT NULL AND end_source IS NOT NULL AND end_recorded_at IS NOT NULL)",
            name="ck_worktime_presence_end",
        ),
        Index("ix_worktime_presence_person_day", "person_id", "day"),
        Index(
            "uq_worktime_presence_open",
            "person_id",
            "day",
            unique=True,
            postgresql_where=text("ended_at IS NULL"),
            sqlite_where=text("ended_at IS NULL"),
        ),
    )

    person_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
    day: Mapped[dt.date] = mapped_column(Date, nullable=False)
    started_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    ended_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    start_source: Mapped[PresenceSource] = mapped_column(StoredEnum(PresenceSource, length=16), nullable=False)
    end_source: Mapped[PresenceSource | None] = mapped_column(StoredEnum(PresenceSource, length=16), nullable=True)
    start_recorded_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    end_recorded_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class WorktimePresenceCorrection(PrimaryKeyMixin, WorktimeTenantMixin, Base):
    """The times before and after, who and when, never changed and never removed (Z-RULE-1). Without old
    times the presence was added; without an old end it had none. Of a change by anybody but the person
    the reason is told."""

    __tablename__ = "worktime_presence_correction"
    __table_args__ = (
        ForeignKeyConstraint(
            ["presence_id", "tenant_id"],
            ["worktime_presence.id", "worktime_presence.tenant_id"],
            name="fk_worktime_presence_correction_presence_tenant",
        ),
        CheckConstraint(
            "old_started_at IS NOT NULL OR old_ended_at IS NULL", name="ck_worktime_presence_correction_old"
        ),
        CheckConstraint("new_ended_at >= new_started_at", name="ck_worktime_presence_correction_new"),
        CheckConstraint("by_the_person = true OR reason IS NOT NULL", name="ck_worktime_presence_correction_reason"),
        Index("ix_worktime_presence_correction_presence_id", "presence_id"),
    )

    presence_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
    old_started_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    old_ended_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    new_started_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    new_ended_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(CORRECTION_REASON_LENGTH), nullable=True)
    by_the_person: Mapped[bool] = mapped_column(Boolean, nullable=False)
    corrected_by: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, comment="Owned by the platform context (User.id). No DB-level FK."
    )
    # As it stood then.
    corrected_by_name: Mapped[str] = mapped_column(String(LABEL_LENGTH), nullable=False)
    corrected_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)


# Whose presence it is, its day and how it started stay for good, and so does where and when its end was
# recorded: a presence once ended is never open again. The migrations `c47d1e92ab05` and `5e8b20d7c4f3`
# install the same triggers (ADR-276).
refuse_changes_on(
    WorktimePresence.__table__,  # type: ignore[arg-type]
    updatable_columns=("started_at", "ended_at", "version", "updated_at", "updated_by"),
    write_once_columns=("end_source", "end_recorded_at"),
)
refuse_changes_on(WorktimePresenceCorrection.__table__)  # type: ignore[arg-type]
