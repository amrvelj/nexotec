import datetime as dt
import re
import uuid
from decimal import Decimal
from typing import Annotated

from pydantic import AfterValidator, EmailStr, Field, model_validator

from app.core.i18n import SwissLanguage
from app.core.schemas import CamelModel
from app.core.validators import (
    CantonCode,
    DecimalStr,
    E164Phone,
    SwissUid,
    SwissVatNumber,
    validate_postal_code_for_country,
)
from app.platform.organisation.models.dealership import LEGAL_IDENTITY_FIELDS, DealershipStatus, FranchiseType
from app.platform.reference.schemas.patch import refuse_null_on_not_null_fields

_WEBSITE_RE = re.compile(r"^(https?://)?[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+(:[0-9]{1,5})?(/[^\s]*)?$")


def _validate_website(value: str) -> str:
    """KAN-206: the Betrieb's website as it prints in the document footer —
    a host name with at least one dot, optionally with http(s):// and a
    path; no spaces. Stored as written (trimmed)."""

    value = value.strip()
    if not _WEBSITE_RE.fullmatch(value):
        raise ValueError("website must be a web address such as www.garage-muster.ch.")
    return value


Website = Annotated[str, AfterValidator(_validate_website)]


class DealershipAddress(CamelModel):
    """The registered seat (D-A-25). The postal code is validated for the
    country — four digits for CH, a plausible code of up to 12 characters
    elsewhere (the same rule the contact address applies, D-11). No minimum
    lengths: the model is also the read shape, and a row the old API
    accepted must still read."""

    street: str = Field(max_length=200)
    house_number: str = Field(max_length=20)
    postal_code: str = Field(max_length=12)
    locality: str = Field(max_length=100)
    canton: CantonCode
    country: str = Field(default="CH", max_length=2)

    @model_validator(mode="after")
    def _postal_code_fits_country(self) -> "DealershipAddress":
        self.country = self.country.upper()
        self.postal_code = validate_postal_code_for_country(self.postal_code, self.country)
        return self


class DealershipOverrideAddress(CamelModel):
    """A correspondence or billing override (D-A-25). Unlike the seat it may
    lie abroad, so the canton is required for a Swiss address and must be
    absent for any other country."""

    street: str = Field(max_length=200)
    house_number: str = Field(max_length=20)
    postal_code: str = Field(max_length=12)
    locality: str = Field(max_length=100)
    canton: CantonCode | None = None
    country: str = Field(default="CH", max_length=2)

    @model_validator(mode="after")
    def _canton_and_postal_code_fit_country(self) -> "DealershipOverrideAddress":
        self.country = self.country.upper()
        if self.country == "CH" and self.canton is None:
            raise ValueError("canton is required for a Swiss address.")
        if self.country != "CH" and self.canton is not None:
            raise ValueError("canton applies to Swiss addresses only — leave it out for another country.")
        self.postal_code = validate_postal_code_for_country(self.postal_code, self.country)
        return self


class DealershipCollectiveVehicleLicence(CamelModel):
    """One Händlerschild / Kollektiv-Fahrzeugausweis (D-A-27, KAN-203): the
    Z-plate number as the canton prints it, the issuing canton and the expiry
    of the Fahrzeugausweis. A list of these is `collectiveVehicleLicences`."""

    plate_number: str = Field(max_length=12, min_length=1)
    canton: CantonCode
    expires_on: dt.date | None = None

    @model_validator(mode="after")
    def _plate_is_upper(self) -> "DealershipCollectiveVehicleLicence":
        self.plate_number = " ".join(self.plate_number.upper().split())
        return self


class DealershipCreate(CamelModel):
    """dealer_group_id is optional: omitting it creates a new group of one
    for this dealership (the common case — onboarding a standalone dealer).
    Pass an existing group's id to add a second dealership to it instead.

    KAN-197 (D-A-22, D-A-25 — a breaking contract change, decided up front):
    `uid` replaces the write-only `taxId`; `dealerLicenseNumber` and
    `licenseState` are gone; `dbaName` is `tradeName`; `vatNumber`,
    `vatLiable`, `correspondenceAddress` and `billingAddress` are new.
    """

    dealer_group_id: uuid.UUID | None = None
    legal_name: str = Field(max_length=200, min_length=1)
    trade_name: str | None = Field(default=None, max_length=200)
    franchise_type: FranchiseType
    oem_affiliations: list[str] | None = None
    address: DealershipAddress
    correspondence_address: DealershipOverrideAddress | None = None
    billing_address: DealershipOverrideAddress | None = None
    phone: E164Phone
    uid: SwissUid = Field(description="Swiss UID, CHE-123.456.789; public, unique per dealership.")
    vat_number: SwissVatNumber | None = Field(default=None, description="CHE-123.456.789 MWST (or TVA / IVA)")
    vat_liable: bool = False


class DealershipUpdate(CamelModel):
    """All fields optional — PATCH semantics, partial update. `status`,
    `legal_name`, `uid`, `vat_number` and `vat_liable` changes are
    audit-logged by the service layer.
    """

    legal_name: str | None = Field(default=None, max_length=200, min_length=1)
    trade_name: str | None = Field(default=None, max_length=200)
    franchise_type: FranchiseType | None = None
    oem_affiliations: list[str] | None = None
    address: DealershipAddress | None = None
    correspondence_address: DealershipOverrideAddress | None = None
    billing_address: DealershipOverrideAddress | None = None
    phone: E164Phone | None = None
    # KAN-206 (Q4 C): the footer's contact column; null clears either.
    email: EmailStr | None = Field(default=None, max_length=254)
    website: Website | None = Field(default=None, max_length=200)
    uid: SwissUid | None = None
    vat_number: SwissVatNumber | None = None
    vat_liable: bool | None = None
    # KAN-712: platform staff's only — suspend a Betrieb or lift the
    # suspension. A manager naming it is 422 `status_not_patchable`;
    # activation and offboarding are procedures of their own.
    status: DealershipStatus | None = Field(
        default=None,
        description="Platform staff only: 'suspended' or back to 'active'. Activation and offboarding have their own "
        "procedures; a manager sending this field gets 422 status_not_patchable.",
    )
    # WP-7 PR-3 (ADR-057) — "dealer-configurable dealer_settings.vat_rate,"
    # the one VAT figure in the whole system.
    vat_rate: DecimalStr | None = None
    # WP-7 PR-7 (FR-I-14) — a notification-only consumer, never the grid's
    # own fixed ageingBucket colour cue. KAN-1628: null is the default
    # (30/60/90), [] no alerts; a day below 1 or named twice is 422.
    ageing_alert_thresholds: list[int] | None = Field(
        default=None,
        description="Days on the lot at which the managers are told a car stands long. null: the default "
        "30/60/90; []: no alerts. Each day is at least 1 and named once (422 ageing_alert_threshold_below_one, "
        "ageing_alert_threshold_repeated); stored ascending.",
    )
    # KAN-203 — legal identity (PRD "Dealership master data"). `legalForm` and
    # `associationMemberships` are codes of the platform-seeded reference
    # lists; the service checks membership.
    legal_form: str | None = Field(default=None, max_length=32)
    commercial_register_office: CantonCode | None = None
    hr_number: str | None = Field(default=None, max_length=30)
    astra_operator_number: str | None = Field(default=None, max_length=30)
    # KAN-841 (Anto, 2026-11-27, option A): the Betrieb's correspondence
    # language, set here only — documents, standard texts and the planner's
    # starting-set samples follow it. Not nullable: null is refused.
    default_correspondence_language: SwissLanguage | None = None
    collective_vehicle_licences: list[DealershipCollectiveVehicleLicence] | None = None
    association_memberships: list[str] | None = None
    # KAN-203 — the matrix row "Dealership legal identity": a change of legal
    # name, UID or VAT (number or liability) is saved only with
    # `confirmation: true` (Anto, 2026-10-24: a confirmation, no mandatory
    # note); `auditNote`, when given, is kept as the audit event's reason.
    # Neither is a stored field. KAN-914 (D-A-53): platform staff must give the
    # note for one of these, or the VAT rate, once the Betrieb is activated.
    confirmation: bool | None = None
    audit_note: str | None = Field(
        default=None,
        max_length=500,
        description="Why the legal identity or the VAT rate changes, kept in the audit log. Platform staff must "
        "send it once the business is activated (422 `staff_reason_required`).",
    )

    @model_validator(mode="after")
    def _not_null_fields_are_not_cleared(self) -> "DealershipUpdate":
        # KAN-312: null clears only the nullable columns. `uid` is nullable
        # in the table for the migration's sake only (KAN-197) — the API
        # never clears it.
        refuse_null_on_not_null_fields(
            self,
            nullable={
                "trade_name",
                "email",
                "website",
                "oem_affiliations",
                "correspondence_address",
                "billing_address",
                "vat_number",
                "vat_rate",
                "ageing_alert_thresholds",
                "legal_form",
                "commercial_register_office",
                "hr_number",
                "astra_operator_number",
                "collective_vehicle_licences",
                "association_memberships",
                "audit_note",
            },
        )
        if self.association_memberships is not None and len(set(self.association_memberships)) != len(
            self.association_memberships
        ):
            raise ValueError("associationMemberships lists the same association twice.")
        return self

    def touches_legal_identity(self) -> bool:
        return any(field in self.model_fields_set for field in LEGAL_IDENTITY_FIELDS)


class DealershipRead(CamelModel):
    id: uuid.UUID
    dealer_group_id: uuid.UUID
    legal_name: str
    trade_name: str | None
    franchise_type: FranchiseType
    oem_affiliations: list[str] | None
    address: DealershipAddress
    correspondence_address: DealershipOverrideAddress | None
    billing_address: DealershipOverrideAddress | None
    phone: str
    email: str | None
    website: str | None
    # None only on a row KAN-197's migration could not convert (reported).
    uid: str | None
    vat_number: str | None
    vat_liable: bool
    status: DealershipStatus
    vat_rate: Decimal | None
    ageing_alert_thresholds: list[int] | None
    legal_form: str | None
    commercial_register_office: str | None
    hr_number: str | None
    astra_operator_number: str | None
    collective_vehicle_licences: list[DealershipCollectiveVehicleLicence] | None
    association_memberships: list[str] | None
    default_correspondence_language: SwissLanguage
    version: int
    created_at: dt.datetime
    updated_at: dt.datetime
    created_by: uuid.UUID | None
    updated_by: uuid.UUID | None


class DealershipPage(CamelModel):
    items: list[DealershipRead]
    next_cursor: str | None


class DealerGroupRead(CamelModel):
    id: uuid.UUID
    name: str
    contact_name: str | None
    contact_email: str | None
    contact_phone: str | None
    group_read_enabled: bool
    version: int
    created_at: dt.datetime
    updated_at: dt.datetime
