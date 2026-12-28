"""The API shapes of what work needs (KAN-1389, AS6-01; build slice 6, section 3.1; ADR-517): the
three needs on a package, a kind of work and a job, the kind of work in Verwaltung → Werkstatt,
and a job's hours to plan."""

import datetime as dt
import enum
import uuid
from decimal import Decimal
from typing import Annotated

from pydantic import Field, StringConstraints, model_validator

from app.aftersales.models.work_needs import QUALIFICATIONS_MAX, WORK_KIND_NAME_LENGTH, JobNeedsSource
from app.core.i18n import SwissLanguage
from app.core.schemas import CamelModel
from app.core.validators import DecimalStr


class NeedsWrite(CamelModel):
    """The three needs (decision 11), each optional: the Betrieb's planner list entries by id."""

    technician_type_id: uuid.UUID | None = None
    qualification_ids: list[uuid.UUID] = Field(default_factory=list, max_length=QUALIFICATIONS_MAX)
    workplace_type_id: uuid.UUID | None = None
    # «Kein Arbeitsplatz nötig»: never beside a workplace type.
    no_workplace_needed: bool = False

    @model_validator(mode="after")
    def _one_workplace_need(self) -> "NeedsWrite":
        if self.workplace_type_id is not None and self.no_workplace_needed:
            raise ValueError("Name a workplace type or «no workplace needed», not both.")
        return self


class NamedEntryRead(CamelModel):
    """A planner list entry (or a kind of work) by id, with the name it was read under."""

    id: uuid.UUID
    name: str


class NeedsRead(CamelModel):
    technician_type: NamedEntryRead | None
    qualifications: list[NamedEntryRead]
    workplace_type: NamedEntryRead | None
    no_workplace_needed: bool


class JobNeedsState(str, enum.Enum):
    """What the planner says about a job's needs (section 3.1)."""

    # Nobody gave the job needs: «Anforderungen unbekannt» (ruling 31).
    UNKNOWN = "unknown"
    # Given, and none of them: «keine besonderen Anforderungen» (ruling 401).
    NONE = "none"
    # At least one need named.
    NAMED = "named"


class JobNeedsRead(NeedsRead):
    state: JobNeedsState
    # Where they came from: a package, a kind of work, the advisor; null while unknown.
    source: JobNeedsSource | None
    # The kind of work picked, by the name it was picked under (ruling 31).
    work_kind: NamedEntryRead | None


class HoursToPlanSource(str, enum.Enum):
    """Where a job's hours to plan come from (section 3.1)."""

    # Typed by the advisor (a wish «nach Aufwand», ruling 279).
    TYPED = "typed"
    # The job's labour time as sold.
    SOLD = "sold"
    # Neither: one step of the planner's grid, and the planner says so.
    GRID_STEP = "grid_step"


class HoursToPlanRead(CamelModel):
    # In hours; null only while none is typed or sold and the grid (O6) is not set at the location.
    hours: Decimal | None
    source: HoursToPlanSource | None


class JobWorkKindPick(CamelModel):
    """Ruling 31: the kind of work picked on the job; the job takes its needs as a copy."""

    work_kind_id: uuid.UUID


class JobHoursToPlanWrite(CamelModel):
    """The hours to plan typed on the job, in hours (two decimals); null clears them."""

    hours: DecimalStr | None = Field(default=None, gt=0, le=Decimal("999.99"), decimal_places=2)


class WorkKindWrite(CamelModel):
    """A new kind of work, or the whole kind on a change (PUT with If-Match)."""

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=WORK_KIND_NAME_LENGTH)]
    # Ruling 176: a name per language given; an empty one is dropped.
    name_translations: dict[SwissLanguage, Annotated[str, StringConstraints(max_length=WORK_KIND_NAME_LENGTH)]] | None = None
    needs: NeedsWrite = Field(default_factory=NeedsWrite)


class WorkKindRead(CamelModel):
    id: uuid.UUID
    name: str
    # Ruling 176: a name per language given; the screen shows the user's, else `name`.
    name_translations: dict[str, str]
    needs: NeedsRead
    version: int
    updated_at: dt.datetime


class WorkKindList(CamelModel):
    items: list[WorkKindRead]
