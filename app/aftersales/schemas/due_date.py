"""The due date's and the kinds' API shapes (KAN-1529, AS11-01; build slice 11, section 3.1)."""

import datetime as dt
import uuid

from pydantic import Field, field_validator

from app.aftersales.models.due_date import (
    MAX_DUE_MILEAGE,
    MAX_KIND_KILOMETRES,
    MAX_KIND_MONTHS,
    DueDateDismissal,
    DueDateState,
    DueKind,
)
from app.core.schemas import CamelModel


class DueKindCreate(CamelModel):
    """A kind of the garage's own: the name as typed, a name per language (de, fr, it, en), months
    and kilometres. Either interval may be empty."""

    name: str
    name_translations: dict[str, str] | None = None
    months: int | None = Field(default=None, ge=1, le=MAX_KIND_MONTHS)
    kilometres: int | None = Field(default=None, ge=1, le=MAX_KIND_KILOMETRES)
    is_active: bool = True


class DueKindUpdate(CamelModel):
    """The fields sent change (If-Match); `isActive: false` switches the kind off. A kind is never
    deleted."""

    name: str | None = None
    name_translations: dict[str, str] | None = None
    months: int | None = Field(default=None, ge=1, le=MAX_KIND_MONTHS)
    kilometres: int | None = Field(default=None, ge=1, le=MAX_KIND_KILOMETRES)
    is_active: bool | None = None

    @field_validator("name", "is_active")
    @classmethod
    def _not_null(cls, value):
        """Left out, a field stays as it is; sent as `null` it is refused (422), never read as
        «false» or an empty name (KAN-1529 review)."""

        if value is None:
            raise ValueError("may be left out, but not sent as null")
        return value


class DueKindRead(CamelModel):
    id: uuid.UUID
    name: str
    # A name per language given; the screen shows the user's, else `name`.
    name_translations: dict[str, str]
    months: int | None
    kilometres: int | None
    is_active: bool
    version: int
    updated_at: dt.datetime


class DueKindList(CamelModel):
    # The fixed kinds every Betrieb has; their names are the UI's words.
    fixed_kinds: list[DueKind]
    items: list[DueKindRead]


class DueDateCreate(CamelModel):
    """A due date added by hand. With neither `dueOn` nor `dueMileage`, the kind proposes them (its
    months from today, its kilometres from the car's last mileage here)."""

    vehicle_id: uuid.UUID
    kind: DueKind
    own_kind_id: uuid.UUID | None = None
    due_on: dt.date | None = None
    due_mileage: int | None = Field(default=None, ge=1, le=MAX_DUE_MILEAGE)
    note: str | None = None


class DueDateUpdate(CamelModel):
    """The fields sent change (If-Match); `null` empties one. Date and mileage may not both end up empty."""

    due_on: dt.date | None = None
    due_mileage: int | None = Field(default=None, ge=1, le=MAX_DUE_MILEAGE)
    note: str | None = None


class DueDateKindRead(CamelModel):
    """The garage's own kind a due date has, as it is now (switched off included)."""

    id: uuid.UUID
    name: str
    name_translations: dict[str, str]
    is_active: bool


class DueDateRead(CamelModel):
    id: uuid.UUID
    vehicle_id: uuid.UUID
    vehicle_label: str
    kind: DueKind
    own_kind: DueDateKindRead | None
    declined_job_id: uuid.UUID | None
    due_on: dt.date | None
    due_mileage: int | None
    note: str | None
    state: DueDateState
    dismissal_reason: DueDateDismissal | None
    closed_at: dt.datetime | None
    version: int
    created_at: dt.datetime
    updated_at: dt.datetime


class DueDateList(CamelModel):
    items: list[DueDateRead]
