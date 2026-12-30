"""The planner-resources API shapes (KAN-808, S7)."""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AfterValidator, ConfigDict, Field

from app.core.i18n import SwissLanguage
from app.core.schemas import CamelModel
from app.core.validators import DecimalStr
from app.core.workshop_departments import WorkshopDepartment
from app.planning.models.lists import NAME_LENGTH
from app.planning.models.resource import ResourceKind


def _a_name(value: str) -> str:
    cleaned = " ".join(value.split())
    if not cleaned:
        raise ValueError("a name is not blank.")
    return cleaned


Name = Annotated[str, Field(min_length=1, max_length=NAME_LENGTH), AfterValidator(_a_name)]
# Only the languages translated (ruling 176); an empty text drops the language.
NameTranslations = dict[SwissLanguage, Annotated[str, Field(max_length=NAME_LENGTH)]]
SortOrder = Annotated[int, Field(ge=0, le=9999)]
Rank = Annotated[int, Field(ge=1, le=99)]
# Counted time = clocked time × factor (above 0, at most 9.99, two decimals).
CountedTimeFactor = Annotated[DecimalStr, Field(gt=0, le=Decimal("9.99"), max_digits=3, decimal_places=2)]
# One or several of the three workshop departments (ruling 293; ADR-518), each once.
Departments = Annotated[list[WorkshopDepartment], Field(min_length=1, max_length=len(WorkshopDepartment))]


# --- the lists --------------------------------------------------------------------------------


class _EntryRead(CamelModel):
    id: uuid.UUID
    name: str
    name_translations: dict[str, str]
    sort_order: int
    version: int
    created_at: dt.datetime


class WorkplaceTypeRead(_EntryRead):
    # A copy of Nexotec's starting set the manager has not changed or confirmed yet (ADR-222).
    is_sample: bool
    seed_code: str | None


class TechnicianTypeRead(WorkplaceTypeRead):
    rank: int | None
    # None: counted time is clocked time.
    counted_time_factor: Decimal | None
    # «Nur zusammen mit einer ausgebildeten Person» (ruling 286; ADR-518).
    only_with_trained_person: bool


class QualificationRead(_EntryRead):
    # Stored only: nothing enforces it yet (Anto, 2026-11-25).
    is_mandatory: bool


class WorkplaceTypeList(CamelModel):
    items: list[WorkplaceTypeRead]


class TechnicianTypeList(CamelModel):
    items: list[TechnicianTypeRead]


class QualificationList(CamelModel):
    items: list[QualificationRead]


class SampleToConfirm(CamelModel):
    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    # The version the screen showed: each row's own If-Match (KAN-1639).
    version: int


class SampleConfirmationsCreate(CamelModel):
    """«Alle bestätigen» (KAN-1639): the samples of one list the screen shows, each with its version."""

    model_config = ConfigDict(extra="forbid")

    entries: list[SampleToConfirm] = Field(min_length=1, max_length=200)


class SampleConfirmationRefusal(CamelModel):
    id: uuid.UUID
    # `not_found`: gone meanwhile; `stale_version`: somebody changed it since the screen read it.
    reason: Literal["not_found", "stale_version"]
    current_version: int | None


class WorkplaceTypeConfirmations(CamelModel):
    confirmed: list[WorkplaceTypeRead]
    refused: list[SampleConfirmationRefusal]


class TechnicianTypeConfirmations(CamelModel):
    confirmed: list[TechnicianTypeRead]
    refused: list[SampleConfirmationRefusal]


class _EntryCreate(CamelModel):
    # An unknown field is a schema 422, never silently dropped (KAN-808 review).
    model_config = ConfigDict(extra="forbid")

    name: Name
    name_translations: NameTranslations | None = None
    sort_order: SortOrder = 0


class _EntryUpdate(CamelModel):
    model_config = ConfigDict(extra="forbid")

    name: Name | None = None
    # null clears every translation.
    name_translations: NameTranslations | None = None
    sort_order: SortOrder | None = None


class WorkplaceTypeCreate(_EntryCreate):
    pass


class WorkplaceTypeUpdate(_EntryUpdate):
    pass


class TechnicianTypeCreate(_EntryCreate):
    rank: Rank | None = None
    counted_time_factor: CountedTimeFactor | None = None
    only_with_trained_person: bool = False


class TechnicianTypeUpdate(_EntryUpdate):
    # null clears the rank or the factor.
    rank: Rank | None = None
    counted_time_factor: CountedTimeFactor | None = None
    # null leaves it as it is.
    only_with_trained_person: bool | None = None


class QualificationCreate(_EntryCreate):
    is_mandatory: bool = False


class QualificationUpdate(_EntryUpdate):
    is_mandatory: bool | None = None


# --- resources --------------------------------------------------------------------------------


class WorkingDay(CamelModel):
    """One working weekday (ISO: 1 = Monday … 7 = Sunday), local times to the
    minute, e.g. 07:30–12:00 and 13:00–17:00."""

    weekday: int
    starts_at: dt.time
    ends_at: dt.time
    second_starts_at: dt.time | None = None
    second_ends_at: dt.time | None = None


class ResourceRead(CamelModel):
    id: uuid.UUID
    kind: ResourceKind
    location_id: uuid.UUID
    location_label: str
    # A person's user and name; null for a workplace.
    user_id: uuid.UUID | None
    user_label: str | None
    # False: the user no longer works in the business (left, suspended or
    # no longer a member) — shown as deactivated. Null for a workplace.
    person_acts_here: bool | None
    # A workplace's name; null for a person.
    name: str | None
    workplace_type_id: uuid.UUID | None
    technician_type_id: uuid.UUID | None
    qualification_ids: list[uuid.UUID]
    # The days of the week running today, by planning's copy of the person's working pattern
    # (worktime owns it). Empty with `workingHoursValidFrom` set: the person does not work.
    working_hours: list[WorkingDay]
    # The first day of the pattern in force today; null: the hours are unknown.
    working_hours_valid_from: dt.date | None
    # The first day of the next pattern; null: none is entered.
    working_hours_next_from: dt.date | None
    # The workshop departments it belongs to, in the list's order; one at least (ruling 293).
    departments: list[WorkshopDepartment]
    # A workplace where a car only stands (ADR-518); null for a person.
    is_parking_place: bool | None
    # Whether the resource appears in the planner.
    is_active: bool
    sort_order: int
    version: int
    created_at: dt.datetime


class ResourceList(CamelModel):
    items: list[ResourceRead]


class PersonCreate(CamelModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal[ResourceKind.PERSON]
    user_id: uuid.UUID
    location_id: uuid.UUID
    technician_type_id: uuid.UUID | None = None
    qualification_ids: list[uuid.UUID] = Field(default_factory=list, max_length=100)
    sort_order: SortOrder = 0
    # Not sent: Werkstatt.
    departments: Departments | None = None


class WorkplaceCreate(CamelModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal[ResourceKind.WORKPLACE]
    name: Name
    location_id: uuid.UUID
    workplace_type_id: uuid.UUID | None = None
    sort_order: SortOrder = 0
    # Not sent: Werkstatt.
    departments: Departments | None = None
    is_parking_place: bool = False


ResourceCreate = Annotated[PersonCreate | WorkplaceCreate, Field(discriminator="kind")]


class ResourceUpdate(CamelModel):
    """Each field sent is changed; a field of the other kind is refused.
    `workplaceTypeId` and `technicianTypeId` clear with null; `departments`
    replaces the set, null leaves it. A field no
    resource has (`userId`, `kind`, …) is a schema 422, never silently dropped."""

    model_config = ConfigDict(extra="forbid")

    name: Name | None = None
    location_id: uuid.UUID | None = None
    workplace_type_id: uuid.UUID | None = None
    technician_type_id: uuid.UUID | None = None
    qualification_ids: list[uuid.UUID] | None = Field(default=None, max_length=100)
    is_active: bool | None = None
    sort_order: SortOrder | None = None
    departments: Departments | None = None
    # A workplace's; null leaves it.
    is_parking_place: bool | None = None


class PersonCandidateRead(CamelModel):
    user_id: uuid.UUID
    display_name: str


class PersonCandidateList(CamelModel):
    """Who may become a person resource: the users who work in the business
    (homed or an active member, active or invited) and are none yet."""

    items: list[PersonCandidateRead]
