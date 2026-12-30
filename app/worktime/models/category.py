"""The Betrieb's absence categories («Absenzarten», FR-Z-15; KAN-1873) and the marker of the starting
set they begin with (ADR-222's rule).

Four switches say what an absence of the category does. `visible_to_all` is the one about privacy:
without it, only the person, the person's superior, the manager and who plans the person read the
name. `seed_code` stays when a sample becomes the Betrieb's own entry: it says what the entry began as.
"""

import datetime as dt
import enum
import uuid
from typing import Any

from sqlalchemy import JSON, Boolean, CheckConstraint, Index, SmallInteger, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, validates

from app.core.base import PrimaryKeyMixin, TimestampMixin, VersionedMixin, utcnow
from app.core.enum_type import StoredEnum
from app.core.text_collation import IDENTIFIER_TEXT
from app.core.text_fold import fold_name
from app.core.types import GUID, UTCDateTime
from app.db import Base
from app.worktime.models.tenancy import WorktimeTenantMixin

CATEGORY_NAME_LENGTH = 80
SEED_CODE_LENGTH = 40


class AbsenceColour(str, enum.Enum):
    """A name, not a value: each screen has its own shade for it."""

    GREEN = "green"
    RED = "red"
    BLUE = "blue"
    CYAN = "cyan"
    GREY = "grey"
    YELLOW = "yellow"
    VIOLET = "violet"


class WorktimeAbsenceCategory(PrimaryKeyMixin, WorktimeTenantMixin, VersionedMixin, TimestampMixin, Base):
    __tablename__ = "worktime_absence_category"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_worktime_absence_category_id_tenant_id"),
        Index("uq_worktime_absence_category_tenant_name", "tenant_id", "name_key", unique=True),
        Index(
            "uq_worktime_absence_category_tenant_seed_code",
            "tenant_id",
            "seed_code",
            unique=True,
            postgresql_where=text("seed_code IS NOT NULL"),
            sqlite_where=text("seed_code IS NOT NULL"),
        ),
        CheckConstraint(
            "is_sample = false OR seed_code IS NOT NULL", name="ck_worktime_absence_category_sample_has_seed"
        ),
    )

    name: Mapped[str] = mapped_column(String(CATEGORY_NAME_LENGTH), nullable=False)
    # Folding can lengthen a name (`models/template.py`).
    name_key: Mapped[str] = mapped_column(String(3 * CATEGORY_NAME_LENGTH), nullable=False, info=IDENTIFIER_TEXT)
    # {"fr": …, "it": …}: only the languages translated (ruling 176).
    name_translations: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    colour: Mapped[AbsenceColour] = mapped_column(StoredEnum(AbsenceColour, length=16), nullable=False)
    counts_as_working_time: Mapped[bool] = mapped_column(Boolean, nullable=False)
    takes_holiday_days: Mapped[bool] = mapped_column(Boolean, nullable=False)
    needs_approval: Mapped[bool] = mapped_column(Boolean, nullable=False)
    visible_to_all: Mapped[bool] = mapped_column(Boolean, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    is_sample: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    seed_code: Mapped[str | None] = mapped_column(String(SEED_CODE_LENGTH), nullable=True, info=IDENTIFIER_TEXT)
    sort_order: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0, server_default=text("0"))

    @validates("name")
    def _keep_the_key(self, _attribute: str, value: str) -> str:
        self.name_key = fold_name(value)
        return value


class WorktimeStartingSet(PrimaryKeyMixin, Base):
    """Says that the Betrieb got its starting set: one row per Betrieb, ever, so a sample it deleted
    never returns."""

    __tablename__ = "worktime_starting_set"
    __table_args__ = (UniqueConstraint("tenant_id", name="uq_worktime_starting_set_tenant_id"),)

    # Unique, so not the mixin's plain index.
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, comment="Owned by the platform context (Dealership.id). No DB-level FK."
    )
    edition: Mapped[str] = mapped_column(String(16), nullable=False, info=IDENTIFIER_TEXT)
    copied_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
