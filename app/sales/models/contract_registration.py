"""The registration («Einlösung») of a sold car (KAN-1378, HO-04; slice «from signed contract to
handover» H-6, H-7, H-9, H-10; ADR-408 (1)): two tables beside the signed contract.

`SalesContractRegistration` — who registers the car, «Halter, falls abweichend» and the remark; at
most one row per contract, none until something is saved (then «Garage löst ein» applies).

`SalesContractRegistrationPoint` — one row per point of the fixed list and contract, none until the
point is first saved (then it is open). Each point has its own `version` and `If-Match`, so two
people ticking two points never collide, and neither collides with the contract or the handover.

The two do not depend on each other: a point can be ticked before anything else is saved. Changing
who registers hides points and never deletes them (`services/contract_registration.py` decides
which are on the list).

These are Sales' notes on this sale, never facts of the car: the MFK day and the papers go to no
other context. The plate alone does (KAN-1379): «Kontrollschilder» holds what was typed and what the
contract last stated of it (`services/contract_plate.py`); which car carries it is Vehicle's fact.
"""

import datetime as dt
import enum
import uuid
from typing import Any

from sqlalchemy import JSON, Boolean, Date, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, VersionedMixin
from app.core.enum_type import StoredEnum
from app.core.types import GUID, UTCDateTime
from app.db import Base

REMARK_MAX_LENGTH = 500
INSURER_MAX_LENGTH = 120


class RegistrationMode(str, enum.Enum):
    """Who registers the car (H-6)."""

    GARAGE = "garage"  # «Garage löst ein», the preset
    BUYER = "buyer"  # «Kunde löst selbst ein»
    NONE = "none"  # «Ohne Einlösung»: export, a dealer, a car leaving on a trailer


class RegistrationPointCode(str, enum.Enum):
    """The fixed list (Anto, 22. and 23.12.2026): no points of a Betrieb's own."""

    INSURANCE = "insurance"
    PAPERS_IN = "papers_in"
    PLATES = "plates"
    MFK = "mfk"
    CODE_178 = "code_178"
    NEW_REGISTRATION_DOC = "new_registration_doc"
    BUYER_PAPERS_GIVEN = "buyer_papers_given"


class RegistrationPointState(str, enum.Enum):
    OPEN = "open"
    DONE = "done"
    NOT_APPLICABLE = "not_applicable"  # «entfällt»


class RegistrationPlateKind(str, enum.Enum):
    OWN = "own"
    NEW = "new"
    NONE = "none"


class SalesContractRegistration(PrimaryKeyMixin, TenantScopedMixin, VersionedMixin, TimestampMixin, Base):
    __tablename__ = "sales_contract_registration"
    __table_args__ = (UniqueConstraint("contract_id", name="uq_sales_contract_registration_contract"),)

    contract_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
    mode: Mapped[RegistrationMode] = mapped_column(
        StoredEnum(RegistrationMode, length=16), nullable=False, default=RegistrationMode.GARAGE
    )
    # «Halter, falls abweichend» (Anto, 23.12.2026): null means the buyer is the keeper.
    keeper_contact_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, index=True, comment="Owned by the contact context. No DB-level FK."
    )
    keeper_label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    keeper_label_refreshed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    remark: Mapped[str | None] = mapped_column(String(REMARK_MAX_LENGTH), nullable=True)


class SalesContractRegistrationPoint(PrimaryKeyMixin, TenantScopedMixin, VersionedMixin, TimestampMixin, Base):
    __tablename__ = "sales_contract_registration_point"
    __table_args__ = (UniqueConstraint("contract_id", "code", name="uq_sales_contract_registration_point_code"),)

    contract_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
    code: Mapped[RegistrationPointCode] = mapped_column(StoredEnum(RegistrationPointCode, length=32), nullable=False)
    state: Mapped[RegistrationPointState] = mapped_column(
        StoredEnum(RegistrationPointState, length=16), nullable=False, default=RegistrationPointState.OPEN
    )
    # The point's one day: the proof's date, the MFK, «eingelöst am», «mitgegeben am».
    point_date: Mapped[dt.date | None] = mapped_column(Date(), nullable=True)
    insurer: Mapped[str | None] = mapped_column(String(INSURER_MAX_LENGTH), nullable=True)
    plate_kind: Mapped[RegistrationPlateKind | None] = mapped_column(
        StoredEnum(RegistrationPlateKind, length=8), nullable=True
    )
    # «Fahrzeugausweis des bisherigen Fahrzeugs erhalten», with the buyer's own plate only.
    previous_document_received: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # KAN-1379, on «Kontrollschilder» only: the plate the car leaves with, in the register's one spelling
    # («ZH 123456», its canton in it), and the other cars' assignments the user agreed to move it from
    # (`[{plateId, version}]`), kept while the car's day is open.
    plate: Mapped[str | None] = mapped_column(String(16), nullable=True)
    plate_move_from: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    # What the contract stated last (`sales.contract.plate_recorded`): the plate, from which day, the
    # statement's number and when it was made. They follow from the list, so writing them does not move
    # the point's version.
    sent_plate: Mapped[str | None] = mapped_column(String(16), nullable=True)
    sent_plate_from: Mapped[dt.date | None] = mapped_column(Date(), nullable=True)
    plate_revision: Mapped[int] = mapped_column(Integer(), nullable=False, default=0, server_default="0")
    sent_plate_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # Who set it to done or «entfällt», by the name as it stood, and when; null while it is open.
    # The log keeps every earlier tick and take-back.
    closed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    closed_by: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the platform context (User). No DB-level FK."
    )
    closed_by_label: Mapped[str | None] = mapped_column(String(200), nullable=True)
