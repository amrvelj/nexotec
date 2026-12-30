"""A person's absence (FR-Z-15, FR-Z-16, FR-Z-19; KAN-1873): one period of one category, a change of
it that waits for a decision, and what happened to it.

One row is one period: from the first to the last day, a part of one day, or with `weekdays` a weekly
series without its `excluded_days`. A series has no rows of its own per day: `app/core/person_day.py`
works its days out. The category names what it is; there is no field for why (Z-RULE-4).

`requested` becomes approved, refused or withdrawn; an approved one that is cancelled is withdrawn
too. Refused and withdrawn are final. The absence's `version` stands for its change and its history as
well: one If-Match, and the version its facts carry.

The names of who entered, asked or decided are kept as they stood then; the person's own label is a
copy the nightly job refreshes (`services/labels.py`).
"""

import datetime as dt
import enum
import uuid
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    ForeignKeyConstraint,
    Index,
    SmallInteger,
    String,
    Time,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.append_only import refuse_changes_on
from app.core.base import PrimaryKeyMixin, TimestampMixin, VersionedMixin
from app.core.enum_type import StoredEnum
from app.core.person_day import DayPart
from app.core.types import GUID, UTCDateTime
from app.db import Base
from app.worktime.models.person import LABEL_LENGTH
from app.worktime.models.tenancy import WorktimeTenantMixin

NOTE_LENGTH = 500
REFUSAL_REASON_LENGTH = 500
# From the first to the last day; a series runs at most so long too.
MAX_SPAN_DAYS = 731

_USER = "Owned by the platform context (User.id). No DB-level FK."


class AbsenceState(str, enum.Enum):
    REQUESTED = "requested"
    APPROVED = "approved"
    REFUSED = "refused"
    WITHDRAWN = "withdrawn"


class AbsenceOccasion(str, enum.Enum):
    """What happened to an absence, once each: its history, and the occasion its fact names."""

    REQUESTED = "requested"
    # By the person, of a category that needs no approval.
    REPORTED = "reported"
    # Approved as it was entered: by the superior or a manager, or by a manager nobody stands above.
    ENTERED = "entered"
    APPROVED = "approved"
    REFUSED = "refused"
    CHANGED = "changed"
    # A request taken back.
    WITHDRAWN = "withdrawn"
    # An approved absence called off.
    CANCELLED = "cancelled"
    CHANGE_REQUESTED = "change_requested"
    CHANGE_APPROVED = "change_approved"
    CHANGE_REFUSED = "change_refused"
    CHANGE_WITHDRAWN = "change_withdrawn"


def _period_checks(table: str) -> tuple[CheckConstraint, ...]:
    return (
        CheckConstraint(
            f"first_day <= last_day AND last_day - first_day <= {MAX_SPAN_DAYS}", name=f"ck_{table}_days"
        ),
        CheckConstraint("weekdays BETWEEN 1 AND 127", name=f"ck_{table}_weekdays"),
        CheckConstraint(
            "part = 'whole' OR weekdays IS NOT NULL OR first_day = last_day", name=f"ck_{table}_part_of_one_day"
        ),
        CheckConstraint(
            "(part = 'hours' AND starts_at IS NOT NULL AND ends_at IS NOT NULL AND starts_at < ends_at) OR "
            "(part <> 'hours' AND starts_at IS NULL AND ends_at IS NULL)",
            name=f"ck_{table}_hours",
        ),
        CheckConstraint("(state = 'refused') = (refusal_reason IS NOT NULL)", name=f"ck_{table}_refusal_reason"),
        CheckConstraint(
            "(decided_by IS NULL AND decided_by_name IS NULL AND decided_at IS NULL) OR "
            "(decided_by IS NOT NULL AND decided_by_name IS NOT NULL AND decided_at IS NOT NULL)",
            name=f"ck_{table}_decided",
        ),
    )


class WorktimeAbsence(PrimaryKeyMixin, WorktimeTenantMixin, VersionedMixin, TimestampMixin, Base):
    __tablename__ = "worktime_absence"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_worktime_absence_id_tenant_id"),
        ForeignKeyConstraint(
            ["category_id", "tenant_id"],
            ["worktime_absence_category.id", "worktime_absence_category.tenant_id"],
            name="fk_worktime_absence_category_tenant",
        ),
        Index("ix_worktime_absence_tenant_user_last_day", "tenant_id", "user_id", "last_day"),
        Index("ix_worktime_absence_tenant_state", "tenant_id", "state"),
        Index("ix_worktime_absence_category_id", "category_id"),
        # Entering the holidays of a closure again enters nobody twice.
        Index(
            "uq_worktime_absence_closure_user",
            "tenant_id",
            "source_closure_id",
            "user_id",
            unique=True,
            postgresql_where=text("source_closure_id IS NOT NULL AND state = 'approved'"),
            sqlite_where=text("source_closure_id IS NOT NULL AND state = 'approved'"),
        ),
        *_period_checks("worktime_absence"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, comment=_USER)
    user_label: Mapped[str] = mapped_column(String(LABEL_LENGTH), nullable=False)
    user_label_refreshed_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    category_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
    first_day: Mapped[dt.date] = mapped_column(Date, nullable=False)
    last_day: Mapped[dt.date] = mapped_column(Date, nullable=False)
    # A series: one bit per ISO weekday, Monday 1 … Sunday 64. None: every day.
    weekdays: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    # ISO dates in order, each a day the period would cover.
    excluded_days: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    # The Betriebsferien it was entered from (`services/closure_holidays.py`). The closure may have been
    # deleted since, and the holidays stand, so the reconciliation does not look for it.
    source_closure_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the platform context (LocationClosure.id). No DB-level FK."
    )
    part: Mapped[DayPart] = mapped_column(StoredEnum(DayPart, length=16), nullable=False)
    starts_at: Mapped[dt.time | None] = mapped_column(Time, nullable=True)
    ends_at: Mapped[dt.time | None] = mapped_column(Time, nullable=True)
    state: Mapped[AbsenceState] = mapped_column(StoredEnum(AbsenceState, length=16), nullable=False)
    note: Mapped[str | None] = mapped_column(String(NOTE_LENGTH), nullable=True)
    entered_by: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, comment=_USER)
    entered_by_name: Mapped[str] = mapped_column(String(LABEL_LENGTH), nullable=False)
    entered_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    # Who approved or refused it; who entered it for somebody approved it with that, and so did a manager
    # nobody stands above with their own. Empty while it waits, and when nobody had to: the person's own
    # of a category without approval.
    decided_by: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True, comment=_USER)
    decided_by_name: Mapped[str | None] = mapped_column(String(LABEL_LENGTH), nullable=True)
    decided_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    refusal_reason: Mapped[str | None] = mapped_column(String(REFUSAL_REASON_LENGTH), nullable=True)


class WorktimeAbsenceChange(PrimaryKeyMixin, WorktimeTenantMixin, TimestampMixin, Base):
    """What the person asks to become of an approved absence: another period, or that it falls away
    (`cancels`, then without a period). The absence stands as it is until the change is decided."""

    __tablename__ = "worktime_absence_change"
    __table_args__ = (
        ForeignKeyConstraint(
            ["absence_id", "tenant_id"],
            ["worktime_absence.id", "worktime_absence.tenant_id"],
            name="fk_worktime_absence_change_absence_tenant",
        ),
        Index("ix_worktime_absence_change_absence_id", "absence_id"),
        Index(
            "uq_worktime_absence_change_open",
            "absence_id",
            unique=True,
            postgresql_where=text("state = 'requested'"),
            sqlite_where=text("state = 'requested'"),
        ),
        CheckConstraint(
            "(cancels = true AND first_day IS NULL AND last_day IS NULL AND weekdays IS NULL "
            "AND excluded_days IS NULL AND part IS NULL AND starts_at IS NULL AND ends_at IS NULL) OR "
            "(cancels = false AND first_day IS NOT NULL AND last_day IS NOT NULL "
            "AND excluded_days IS NOT NULL AND part IS NOT NULL)",
            name="ck_worktime_absence_change_period",
        ),
        *_period_checks("worktime_absence_change"),
    )

    absence_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
    cancels: Mapped[bool] = mapped_column(Boolean, nullable=False)
    first_day: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    last_day: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    weekdays: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    excluded_days: Mapped[list[str] | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    part: Mapped[DayPart | None] = mapped_column(StoredEnum(DayPart, length=16), nullable=True)
    starts_at: Mapped[dt.time | None] = mapped_column(Time, nullable=True)
    ends_at: Mapped[dt.time | None] = mapped_column(Time, nullable=True)
    state: Mapped[AbsenceState] = mapped_column(StoredEnum(AbsenceState, length=16), nullable=False)
    asked_by: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, comment=_USER)
    asked_by_name: Mapped[str] = mapped_column(String(LABEL_LENGTH), nullable=False)
    asked_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    decided_by: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True, comment=_USER)
    decided_by_name: Mapped[str | None] = mapped_column(String(LABEL_LENGTH), nullable=True)
    decided_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    refusal_reason: Mapped[str | None] = mapped_column(String(REFUSAL_REASON_LENGTH), nullable=True)


class WorktimeAbsenceHistory(PrimaryKeyMixin, WorktimeTenantMixin, Base):
    """Who did what to an absence and when, never changed and never removed (Z-RULE-1). It names the
    category, which the audit log does not: only who may open the absence reads this."""

    __tablename__ = "worktime_absence_history"
    __table_args__ = (
        ForeignKeyConstraint(
            ["absence_id", "tenant_id"],
            ["worktime_absence.id", "worktime_absence.tenant_id"],
            name="fk_worktime_absence_history_absence_tenant",
        ),
        Index("ix_worktime_absence_history_absence_id", "absence_id"),
    )

    absence_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
    occasion: Mapped[AbsenceOccasion] = mapped_column(StoredEnum(AbsenceOccasion, length=32), nullable=False)
    happened_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    actor_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, comment=_USER)
    actor_name: Mapped[str] = mapped_column(String(LABEL_LENGTH), nullable=False)
    # The absence as it stood after it: category, period, state; and the reason of a refusal.
    details: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)


# The migration `e27b60c48d1f` installs the same trigger (ADR-276).
refuse_changes_on(WorktimeAbsenceHistory.__table__)  # type: ignore[arg-type]
