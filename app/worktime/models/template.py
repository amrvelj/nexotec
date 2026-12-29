"""The Betrieb's pattern templates («Arbeitszeitmodelle», FR-Z-13): a named week, or two, copied
into a person's pattern. At most one is the full week («Vollzeit») a person's percent is measured
against. A name stands once, letter case ignored: the index is on `name_key`, folded in Python,
because a database's own `lower()` depends on its ctype (`app/core/text_fold.py`)."""

import uuid

from sqlalchemy import Boolean, ForeignKeyConstraint, Index, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, validates

from app.core.base import PrimaryKeyMixin, TimestampMixin, VersionedMixin
from app.core.text_collation import IDENTIFIER_TEXT
from app.core.text_fold import fold_name
from app.core.types import GUID
from app.db import Base
from app.worktime.models.day_hours import DayHoursMixin, day_hours_checks
from app.worktime.models.tenancy import WorktimeTenantMixin

NAME_LENGTH = 100
# Folding can lengthen a name («ß» becomes «ss»; a few letters become three).
NAME_KEY_LENGTH = 3 * NAME_LENGTH


class WorktimeTemplate(PrimaryKeyMixin, WorktimeTenantMixin, VersionedMixin, TimestampMixin, Base):
    __tablename__ = "worktime_template"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_worktime_template_id_tenant_id"),
        Index("uq_worktime_template_tenant_name", "tenant_id", "name_key", unique=True),
        Index(
            "uq_worktime_template_tenant_full_time",
            "tenant_id",
            unique=True,
            postgresql_where=text("is_full_time"),
            sqlite_where=text("is_full_time"),
        ),
    )

    name: Mapped[str] = mapped_column(String(NAME_LENGTH), nullable=False)
    name_key: Mapped[str] = mapped_column(String(NAME_KEY_LENGTH), nullable=False, info=IDENTIFIER_TEXT)
    stamps: Mapped[bool] = mapped_column(Boolean, nullable=False)
    two_weeks: Mapped[bool] = mapped_column(Boolean, nullable=False)
    is_full_time: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))

    @validates("name")
    def _keep_the_key(self, _attribute: str, value: str) -> str:
        self.name_key = fold_name(value)
        return value


class WorktimeTemplateDay(PrimaryKeyMixin, WorktimeTenantMixin, DayHoursMixin, Base):
    __tablename__ = "worktime_template_day"
    __table_args__ = (
        UniqueConstraint("template_id", "week", "weekday", name="uq_worktime_template_day_template_week_weekday"),
        ForeignKeyConstraint(
            ["template_id", "tenant_id"],
            ["worktime_template.id", "worktime_template.tenant_id"],
            name="fk_worktime_template_day_template_tenant",
        ),
        *day_hours_checks("worktime_template_day"),
    )

    template_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
