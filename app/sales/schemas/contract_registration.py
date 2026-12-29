"""The registration («Einlösung») of a sold car, as the contract page reads and writes it
(KAN-1378, HO-04)."""

import datetime as dt
import uuid

from pydantic import Field, field_validator, model_validator

from app.core.schemas import CamelModel
from app.sales.models.contract_registration import (
    INSURER_MAX_LENGTH,
    REMARK_MAX_LENGTH,
    RegistrationMode,
    RegistrationPlateKind,
    RegistrationPointCode,
    RegistrationPointState,
)
from app.sales.schemas.contract import PlateMoveAnswer
from app.sales.services.contract_registration_view import RegistrationPaper


class ContractRegistrationPointRead(CamelModel):
    """One point of the list. `version` is the point's own, sent back as `If-Match`; 0 while nobody
    saved it. `closedAt` and by whom (the name as it stood) are set while it is done or «entfällt»."""

    code: RegistrationPointCode
    state: RegistrationPointState
    # The buyer's «Kontrollschilder»: may stay open without counting as open.
    optional: bool = False
    # The proof's date, the MFK, «eingelöst am» or «mitgegeben am», by the point.
    date: dt.date | None = None
    insurer: str | None = None
    plate_kind: RegistrationPlateKind | None = None
    # «Fahrzeugausweis des bisherigen Fahrzeugs erhalten», with the buyer's own plate.
    previous_document_received: bool = False
    # KAN-1379: the plate the car leaves with («ZH 123456») and its canton, on «Kontrollschilder».
    plate: str | None = None
    canton: str | None = None
    # «abgelaufen»: an insurance proof 30 days or more past its date.
    expired: bool = False
    closed_at: dt.datetime | None = None
    closed_by_label: str | None = None
    version: int = 0


class ContractPlateRead(CamelModel):
    """The plate this contract gave its car, and its first day there. Which plate a car has now is the
    vehicles' register's to say: somebody may have ended it there since."""

    plate: str
    canton: str
    valid_from: dt.date


class ContractRegistrationRead(CamelModel):
    """`version` is the registration's own (who registers, the keeper, the remark), sent back as
    `If-Match`; 0 while nobody saved one. Each point has its own beside it."""

    contract_id: uuid.UUID
    mode: RegistrationMode
    # «Halter, falls abweichend»; null: the buyer is the keeper.
    keeper_contact_id: uuid.UUID | None = None
    keeper_label: str | None = None
    remark: str | None = None
    # False while the sold car has no vehicle record: its points cannot be saved yet.
    vehicle_known: bool
    # Which paper «Fahrzeugpapier zur Einlösung» is; null while the car's condition is unknown.
    paper: RegistrationPaper | None = None
    points: list[ContractRegistrationPointRead]
    # Null while the plate waits for its day, or there is none.
    assigned_plate: ContractPlateRead | None = None
    # «Papiere offen», the Sales list's mark.
    open: bool
    version: int = 0
    updated_at: dt.datetime | None = None


def _blank_is_none(value: str | None) -> str | None:
    return (value or "").strip() or None


class ContractRegistrationUpdate(CamelModel):
    """Who registers, the keeper and the remark: only what is sent changes. `keeperContactId` null
    makes the buyer the keeper again; `remark` null or blank clears it."""

    mode: RegistrationMode | None = None
    keeper_contact_id: uuid.UUID | None = None
    remark: str | None = Field(default=None, max_length=REMARK_MAX_LENGTH)

    _remark = field_validator("remark")(_blank_is_none)

    @model_validator(mode="after")
    def _a_mode_is_a_choice(self) -> "ContractRegistrationUpdate":
        if "mode" in self.model_fields_set and self.mode is None:
            raise ValueError("mode is one of garage, buyer and none; it cannot be cleared")
        return self


class ContractRegistrationPointUpdate(CamelModel):
    """One point, replaced whole; an empty body is an open point without a date. A field the point
    does not have is refused.

    `plate` with its `canton`, on «Kontrollschilder»: null clears it, and a body without the field leaves
    the plate as it is. `moveFrom` answers 409 `plate_current_on_other_vehicle`: exactly the listed
    assignments at their versions, on «Kontrollschilder» and on «eingelöst am»."""

    state: RegistrationPointState = RegistrationPointState.OPEN
    date: dt.date | None = None
    insurer: str | None = Field(default=None, max_length=INSURER_MAX_LENGTH)
    plate_kind: RegistrationPlateKind | None = None
    previous_document_received: bool = False
    plate: str | None = Field(default=None, min_length=1, max_length=16)
    canton: str | None = Field(default=None, min_length=2, max_length=2)
    move_from: list[PlateMoveAnswer] = Field(default_factory=list, max_length=2)

    _insurer = field_validator("insurer")(_blank_is_none)

    @model_validator(mode="after")
    def _plate_and_canton_together(self) -> "ContractRegistrationPointUpdate":
        if (self.plate is None) != (self.canton is None):
            raise ValueError("plate and canton are given together, or neither")
        return self
