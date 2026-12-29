"""Contact request/response schemas.

Phase B contract change (Contact PRD v1.0). The flat `email`/`phone`
fields and `preferredContactMethod` are removed from every schema here:
ContactPhone/ContactEmail are the single source of truth for contact
details, and `preferredChannel` is the only contact-preference field
(decisions D-03, D-04). This is a deliberate breaking change to the API
contract, taken in one migration rather than phased, per Anto's ruling.

The knock-on effect is that ContactCreate now accepts nested `phones` and
`emails`. It has to: the "at least one contact point" invariant (FR-03) was
previously satisfied by the flat columns, and with those gone there would
otherwise be no way to create a contact that satisfies its own invariant
in a single request. Nested contacts are written in the same transaction as
the contact, so a create either fully succeeds or leaves nothing behind.
"""

import datetime as dt
import enum
import uuid
from decimal import Decimal
from typing import Any, Literal

from pydantic import EmailStr, Field, ValidationInfo, field_validator, model_validator
from pydantic.alias_generators import to_camel

from app.contact.models.contact import (
    AddressType,
    ConsentScope,
    ConsentSource,
    ContactLifecycleStatus,
    ContactRole,
    ContactSource,
    ContactType,
    EmailType,
    Gender,
    Language,
    LegalForm,
    PaymentTerms,
    PhoneType,
    PreferredChannel,
    Salutation,
)
from app.contact.models.vehicle_party import VehiclePartyRole
from app.core.audit_schemas import AuditEventPage
from app.core.schemas import CamelModel
from app.core.validators import (
    DecimalStr,
    E164Phone,
    HouseNumber,
    Iban,
    SwissUid,
    validate_postal_code_for_country,
)


def _require_scope_on_grant(granted: bool | None, scope: ConsentScope | None) -> None:
    """FR-23 §1 — a NEW consent grant must name what it covers. (A NULL
    scope only ever means `marketing` on a row that predates the field.)"""

    if granted is True and scope is None:
        raise ValueError(
            "A consent grant must name its scope: 'marketing', 'invoicing' or 'service' (FR-23 §1)."
        )


# KAN-789: a contact-channel PATCH field whose column is NOT NULL refuses an
# explicit null — a 422 whose `loc` names the field, never a 500 from the
# database. A field left out keeps its value (validators run only on values
# sent); a null on a nullable column (label, validTo, doNotUseReason,
# consentScope, consentSource, addressLine2) still clears it. Pinned against
# the models' columns by
# `tests/contact/test_kan789_channel_patch_refuses_null_on_required_fields.py`.
_CHANNEL_REQUIRED = ("is_primary", "do_not_use", "consent_granted")


def _not_null(value: Any) -> Any:
    if value is None:
        raise ValueError("cannot be null — leave the field out to keep its value.")
    return value


class CalendarPeriod(enum.StrEnum):
    """`GET /v1/contacts?updated_since_start_of=` — the current calendar day,
    week (from Monday), month or year in the session time zone, resolved by
    the server (U-09, KAN-474). A query vocabulary, never a column."""

    DAY = "day"
    WEEK = "week"
    MONTH = "month"
    YEAR = "year"

# FR-17 stored-field shared helpers (KAN-50). `website` is "scheme-
# normalised on save": a bare host gets `https://` prepended, an explicit
# non-http(s) scheme is rejected outright. `tags` are free per-group
# labels — trimmed, de-duplicated preserving first-seen order, blanks
# dropped; not a reference list and never tidied into one.
_MAX_TAGS = 50


def _normalise_website(value: str | None) -> str | None:
    if value is None:
        return None
    trimmed = value.strip()
    if not trimmed:
        return None
    if "://" in trimmed:
        if not trimmed.lower().startswith(("http://", "https://")):
            raise ValueError("website must be an http or https URL.")
        return trimmed
    return f"https://{trimmed}"


def _normalise_tags(value: list[str]) -> list[str]:
    seen: list[str] = []
    for raw in value:
        tag = raw.strip()
        if not tag:
            continue
        if len(tag) > 60:
            raise ValueError("A tag cannot be longer than 60 characters.")
        if tag not in seen:
            seen.append(tag)
    if len(seen) > _MAX_TAGS:
        raise ValueError(f"A contact cannot carry more than {_MAX_TAGS} tags.")
    return seen

# KAN-466: contact groups are codes of the platform reference list
# `contact_group` — trimmed, de-duplicated, blanks dropped here; whether the
# acting Betrieb may set a code is the service's question (it asks platform).
_MAX_CONTACT_GROUPS = 20


def _normalise_roles(value: list[ContactRole]) -> list[ContactRole]:
    """KAN-464: each role once (sorted). KAN-1280 (ADR-380 (4); Anto,
    2026-12-21, A): a contact may hold none — a private seller in a purchase
    is neither a customer nor a supplier."""

    return sorted(set(value), key=lambda role: role.value)


def _normalise_contact_groups(value: list[str]) -> list[str]:
    seen: list[str] = []
    for raw in value:
        code = raw.strip()
        if not code:
            continue
        if len(code) > 64:
            raise ValueError("A contact group code cannot be longer than 64 characters.")
        if code not in seen:
            seen.append(code)
    if len(seen) > _MAX_CONTACT_GROUPS:
        raise ValueError(f"A contact cannot carry more than {_MAX_CONTACT_GROUPS} contact groups.")
    return seen


# --- Contact channels (WP-3 PR-5, ADR-067): contact_phone/email/address
# are three child-record tables, each carrying the same six facts (type,
# label, isPrimary, validFrom/validTo, doNotUse[+reason], consent). Field
# names on ContactAddress* match the model's own address_* attribute names
# (-> addressStreet etc. in JSON) rather than the old bare street/houseNumber
# shape — this is PRD-Contacts' own §Contact Data table naming for a
# contact_address ROW, not the flat Contact-level fields the old shape
# mirrored.


class ContactPhoneCreate(CamelModel):
    phone_type: PhoneType
    label: str | None = Field(default=None, max_length=60)
    phone_e164: E164Phone
    is_primary: bool = False
    # FR-23 §1 — consent may be captured at contact creation (a signed
    # form at the counter). `consent_scope` is required when granting.
    consent_granted: bool = False
    consent_scope: ConsentScope | None = None
    consent_source: ConsentSource | None = None

    @model_validator(mode="after")
    def _consent_scope_on_grant(self) -> "ContactPhoneCreate":
        _require_scope_on_grant(self.consent_granted, self.consent_scope)
        return self


class ContactPhoneUpdate(CamelModel):
    phone_type: PhoneType | None = None
    label: str | None = Field(default=None, max_length=60)
    phone_e164: E164Phone | None = None
    is_primary: bool | None = None
    valid_to: dt.datetime | None = None
    do_not_use: bool | None = None
    do_not_use_reason: str | None = Field(default=None, max_length=500)
    consent_granted: bool | None = None
    consent_scope: ConsentScope | None = None
    consent_source: ConsentSource | None = None

    @model_validator(mode="after")
    def _consent_scope_on_grant(self) -> "ContactPhoneUpdate":
        _require_scope_on_grant(self.consent_granted, self.consent_scope)
        return self

    _required_not_null = field_validator("phone_type", "phone_e164", *_CHANNEL_REQUIRED)(_not_null)


class ContactPhoneRead(CamelModel):
    id: uuid.UUID
    contact_id: uuid.UUID
    phone_type: PhoneType
    label: str | None
    phone_e164: str
    is_primary: bool
    valid_from: dt.datetime
    valid_to: dt.datetime | None
    do_not_use: bool
    do_not_use_reason: str | None
    consent_granted: bool
    consent_scope: ConsentScope | None
    consent_source: ConsentSource | None
    consent_timestamp: dt.datetime | None
    created_at: dt.datetime
    updated_at: dt.datetime


class ContactPhonePage(CamelModel):
    items: list[ContactPhoneRead]


class ContactEmailCreate(CamelModel):
    email_type: EmailType
    label: str | None = Field(default=None, max_length=60)
    email_address: EmailStr
    is_primary: bool = False
    consent_granted: bool = False
    consent_scope: ConsentScope | None = None
    consent_source: ConsentSource | None = None

    @model_validator(mode="after")
    def _consent_scope_on_grant(self) -> "ContactEmailCreate":
        _require_scope_on_grant(self.consent_granted, self.consent_scope)
        return self


class ContactEmailUpdate(CamelModel):
    email_type: EmailType | None = None
    label: str | None = Field(default=None, max_length=60)
    email_address: EmailStr | None = None
    is_primary: bool | None = None
    valid_to: dt.datetime | None = None
    do_not_use: bool | None = None
    do_not_use_reason: str | None = Field(default=None, max_length=500)
    consent_granted: bool | None = None
    consent_scope: ConsentScope | None = None
    consent_source: ConsentSource | None = None

    @model_validator(mode="after")
    def _consent_scope_on_grant(self) -> "ContactEmailUpdate":
        _require_scope_on_grant(self.consent_granted, self.consent_scope)
        return self

    _required_not_null = field_validator("email_type", "email_address", *_CHANNEL_REQUIRED)(_not_null)


class ContactEmailRead(CamelModel):
    id: uuid.UUID
    contact_id: uuid.UUID
    email_type: EmailType
    label: str | None
    email_address: str
    is_primary: bool
    valid_from: dt.datetime
    valid_to: dt.datetime | None
    do_not_use: bool
    do_not_use_reason: str | None
    consent_granted: bool
    consent_scope: ConsentScope | None
    consent_source: ConsentSource | None
    consent_timestamp: dt.datetime | None
    created_at: dt.datetime
    updated_at: dt.datetime


class ContactEmailPage(CamelModel):
    items: list[ContactEmailRead]


class ContactAddressCreate(CamelModel):
    address_type: AddressType
    label: str | None = Field(default=None, max_length=60)
    address_street: str = Field(max_length=200)
    # FR-17, 2026-08-21 — c/o, department, building, PO box. Exempt from the
    # all-or-nothing address rule below: optional even when every other
    # sub-field is supplied.
    address_line2: str | None = Field(default=None, max_length=200)
    address_house_number: HouseNumber = Field(max_length=20)
    address_postal_code: str = Field(max_length=12)
    address_locality: str = Field(max_length=100)
    # ISO 3166-1 alpha-2. Membership against the `country` reference list is
    # enforced in the service layer (KAN-32) — a schema cannot reach the DB,
    # and `max_length=2` is a width check, not validation.
    address_country: str = Field(default="CH")
    is_primary: bool = False
    consent_granted: bool = False
    consent_scope: ConsentScope | None = None
    consent_source: ConsentSource | None = None

    @model_validator(mode="after")
    def _validate_postal_code(self) -> "ContactAddressCreate":
        validate_postal_code_for_country(self.address_postal_code, self.address_country)
        return self

    @model_validator(mode="after")
    def _consent_scope_on_grant(self) -> "ContactAddressCreate":
        _require_scope_on_grant(self.consent_granted, self.consent_scope)
        return self


class ContactAddressUpdate(CamelModel):
    address_type: AddressType | None = None
    label: str | None = Field(default=None, max_length=60)
    address_street: str | None = Field(default=None, max_length=200)
    address_line2: str | None = Field(default=None, max_length=200)
    address_house_number: HouseNumber | None = None
    address_postal_code: str | None = Field(default=None, max_length=12)
    address_locality: str | None = Field(default=None, max_length=100)
    # ISO 3166-1 alpha-2 — see ContactAddressCreate.address_country (KAN-32).
    address_country: str | None = Field(default=None)
    is_primary: bool | None = None
    valid_to: dt.datetime | None = None
    do_not_use: bool | None = None
    do_not_use_reason: str | None = Field(default=None, max_length=500)
    consent_granted: bool | None = None
    consent_scope: ConsentScope | None = None
    consent_source: ConsentSource | None = None

    @model_validator(mode="after")
    def _consent_scope_on_grant(self) -> "ContactAddressUpdate":
        _require_scope_on_grant(self.consent_granted, self.consent_scope)
        return self

    _required_not_null = field_validator("address_type", "address_street", "address_house_number", "address_postal_code", "address_locality", "address_country", *_CHANNEL_REQUIRED)(_not_null)


class ContactAddressRead(CamelModel):
    id: uuid.UUID
    contact_id: uuid.UUID
    address_type: AddressType
    label: str | None
    address_street: str
    address_line2: str | None
    address_house_number: str
    address_postal_code: str
    address_locality: str
    # Derived from the Swiss postal code server-side, same as Contact's own
    # legacy address_canton — NULL for foreign addresses.
    address_canton: str | None
    address_country: str
    is_primary: bool
    valid_from: dt.datetime
    valid_to: dt.datetime | None
    do_not_use: bool
    do_not_use_reason: str | None
    consent_granted: bool
    consent_scope: ConsentScope | None
    consent_source: ConsentSource | None
    consent_timestamp: dt.datetime | None
    created_at: dt.datetime
    updated_at: dt.datetime


class ContactAddressPage(CamelModel):
    items: list[ContactAddressRead]


class ContactCreate(CamelModel):
    """contact_type is immutable after creation (not settable via
    ContactUpdate below) — gates which of the individual-only
    (first_name/last_name/birth_date/nationality) vs business-only
    (company_name/legal_form/tax_id) fields apply, enforced by
    _validate_contact_type_fields.

    `contact_number` is absent by design: it is allocated by the server
    (D-02) and is immutable, so a client can neither choose nor change it.
    """

    contact_type: ContactType = ContactType.INDIVIDUAL
    # Mandatory (D-01). The frontend pre-fills it from the acting user's UI
    # language, but the server does not infer it — an advisor serving an
    # Italian-speaking contact in a German UI must be able to say so, and a
    # silent default would quietly print contracts in the wrong language.
    language: Language
    salutation: Salutation | None = None
    first_name: str | None = Field(default=None, max_length=100, min_length=1)
    last_name: str | None = Field(default=None, max_length=100, min_length=1)
    birth_date: dt.date | None = None
    # ISO 3166-1 alpha-2, individual-only. Chosen from the `country`
    # reference list; membership is enforced in the service layer (KAN-32),
    # since a schema cannot reach the DB.
    nationality: str | None = Field(default=None)
    company_name: str | None = Field(default=None, max_length=200, min_length=1)
    legal_form: LegalForm | None = None
    tax_id: SwissUid | None = Field(
        default=None, description="Write-only; never returned by read endpoints."
    )
    preferred_channel: PreferredChannel | None = None
    phones: list[ContactPhoneCreate] = Field(default_factory=list)
    emails: list[ContactEmailCreate] = Field(default_factory=list)
    addresses: list[ContactAddressCreate] = Field(default_factory=list)
    lifecycle_status: ContactLifecycleStatus = ContactLifecycleStatus.PROSPECT
    source: ContactSource | None = None
    source_ref: str | None = Field(default=None, max_length=255)
    marketing_consent: bool = False
    # KAN-1683: «Keine Werbung», for a person who objects at the counter (the
    # create form is the edit form, KAN-951); the day and who are the server's.
    no_advertising: bool = False

    # --- FR-17 / FR-18 stored fields (KAN-50) ---
    title: str | None = Field(default=None, max_length=50)  # individual-only, free text
    gender: Gender = Gender.UNSPECIFIED  # individual-only, segmentation-only, never inferred
    website: str | None = Field(default=None, max_length=500)
    newsletter: bool = False
    payment_terms: PaymentTerms | None = None
    # Advisory only in v1 — surfaced, never enforced (FR-18 region 4).
    credit_limit: DecimalStr | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    iban: Iban | None = None  # mod-97 validated; a payout destination, never a payment instrument
    vat_registered: bool = False
    # KAN-295 — someone has checked vat_registered (its false is also the default).
    vat_status_confirmed: bool = False
    # Defaults to the acting user on create (D-24) when omitted — resolved
    # in the service, where the acting user is known. An explicit null is «no
    # advisor» (D-24: clearable; KAN-1046). KAN-1058: the description carries
    # both readings into the OpenAPI contract, where an API client reads them.
    advisor_id: uuid.UUID | None = Field(
        default=None,
        description=(
            "Omitted: the acting user becomes the advisor (D-24) when the contact holds the customer "
            "role and that user may advise in the acting business; otherwise none. null: the contact "
            "has no advisor."
        ),
    )
    contact_since: dt.date | None = None
    next_follow_up: dt.date | None = None
    tags: list[str] = Field(default_factory=list)
    contact_groups: list[str] = Field(default_factory=list)
    # KAN-464: the roles the new contact holds; KAN-1280: none is allowed.
    # Left out, it is a customer, as every create before roles was (no
    # writer changes).
    roles: list[ContactRole] = Field(default_factory=lambda: [ContactRole.CUSTOMER])
    notes: str | None = None

    @field_validator("website")
    @classmethod
    def _website_scheme(cls, value: str | None) -> str | None:
        return _normalise_website(value)

    @field_validator("tags")
    @classmethod
    def _clean_tags(cls, value: list[str]) -> list[str]:
        return _normalise_tags(value)

    @field_validator("roles")
    @classmethod
    def _clean_roles(cls, value: list[ContactRole]) -> list[ContactRole]:
        return _normalise_roles(value)

    @field_validator("contact_groups")
    @classmethod
    def _clean_contact_groups(cls, value: list[str]) -> list[str]:
        return _normalise_contact_groups(value)

    @model_validator(mode="after")
    def _require_a_contact_point(self) -> "ContactCreate":
        if not self.phones and not self.emails:
            raise ValueError("At least one phone number or email address is required.")
        return self

    @model_validator(mode="after")
    def _reject_duplicate_contacts(self) -> "ContactCreate":
        numbers = [p.phone_e164 for p in self.phones]
        if len(numbers) != len(set(numbers)):
            raise ValueError("The same phone number was supplied more than once.")
        addresses = [e.email_address.lower() for e in self.emails]
        if len(addresses) != len(set(addresses)):
            raise ValueError("The same email address was supplied more than once.")
        return self

    @model_validator(mode="after")
    def _at_most_one_primary(self) -> "ContactCreate":
        # Per type-group (ADR-067, FR-07) — two contacts of DIFFERENT types
        # may each be primary at once (a primary mobile AND a primary work
        # phone, a primary domicile AND a primary billing address), only two
        # of the SAME type competing is rejected. This is the shape the whole
        # service layer already implements (_default_primary_flags,
        # _fixup_single_primary, create_contact_phone).
        phones_by_type: dict[PhoneType, int] = {}
        for phone in self.phones:
            if phone.is_primary:
                phones_by_type[phone.phone_type] = phones_by_type.get(phone.phone_type, 0) + 1
        if any(count > 1 for count in phones_by_type.values()):
            raise ValueError("Only one phone number per type can be marked as primary.")
        emails_by_type: dict[EmailType, int] = {}
        for email in self.emails:
            if email.is_primary:
                emails_by_type[email.email_type] = emails_by_type.get(email.email_type, 0) + 1
        if any(count > 1 for count in emails_by_type.values()):
            raise ValueError("Only one email address per type can be marked as primary.")
        addresses_by_type: dict[AddressType, int] = {}
        for address in self.addresses:
            if address.is_primary:
                addresses_by_type[address.address_type] = addresses_by_type.get(address.address_type, 0) + 1
        if any(count > 1 for count in addresses_by_type.values()):
            raise ValueError("Only one address per type can be marked as primary.")
        return self

    @model_validator(mode="after")
    def _validate_contact_type_fields(self) -> "ContactCreate":
        if self.contact_type == ContactType.INDIVIDUAL:
            if not self.first_name or not self.last_name:
                raise ValueError("first_name and last_name are required for an individual contact.")
            if self.company_name or self.legal_form or self.tax_id:
                raise ValueError("company_name, legal_form, and tax_id are business-only fields.")
        else:
            if not self.company_name:
                raise ValueError("company_name is required for a business contact.")
            if self.first_name or self.last_name or self.birth_date or self.nationality:
                raise ValueError("first_name, last_name, birth_date, and nationality are individual-only fields.")
            if self.title or self.gender != Gender.UNSPECIFIED:
                raise ValueError("title and gender are individual-only fields.")
        return self

    @model_validator(mode="after")
    def _reject_merged_at_creation(self) -> "ContactCreate":
        if self.lifecycle_status == ContactLifecycleStatus.MERGED:
            raise ValueError("A new contact cannot be created with lifecycle_status 'merged'.")
        return self


class ContactCreditBlockRequest(CamelModel):
    """WP-8 PR-6 (ADR-065/S-D19)."""

    blocked: bool
    reason: str | None = None


class ContactBlockRequest(CamelModel):
    """KAN-810 (Anto, 2026-11-26): «Gesperrt». A reason is required to place
    the block (the service says so with a 409, like the credit block's);
    lifting it takes none."""

    blocked: bool
    reason: str | None = Field(default=None, max_length=500)


class ContactUpdate(CamelModel):
    """duplicate_of_contact_id is not settable here — only through
    POST /v1/contacts/{id}/merge, which sets it atomically with
    lifecycle_status and audit-logs both source IDs. contact_type and
    contact_number are not settable either (immutable after creation) —
    individual/business-only field mutual exclusivity is checked in the
    service layer against the existing row's contact_type, since it isn't
    known at the schema level for a partial PATCH body.

    Contact details are not editable here either: they are managed through
    the /contacts/{id}/phones, /contacts/{id}/emails and
    /contacts/{id}/addresses endpoints, which own the "exactly one primary
    per type" invariant (ADR-067, WP-3 PR-5 — extended from "per contact"
    to "per type" for phones/emails at the same time addresses joined them).
    """

    language: Language | None = None
    salutation: Salutation | None = None
    first_name: str | None = Field(default=None, max_length=100, min_length=1)
    last_name: str | None = Field(default=None, max_length=100, min_length=1)
    birth_date: dt.date | None = None
    # ISO 3166-1 alpha-2 — see ContactCreate.nationality (KAN-32).
    nationality: str | None = Field(default=None)
    company_name: str | None = Field(default=None, max_length=200, min_length=1)
    legal_form: LegalForm | None = None
    tax_id: SwissUid | None = Field(
        default=None, description="Write-only; never returned by read endpoints."
    )
    preferred_channel: PreferredChannel | None = None
    lifecycle_status: ContactLifecycleStatus | None = None
    source: ContactSource | None = None
    source_ref: str | None = Field(default=None, max_length=255)
    marketing_consent: bool | None = None
    # KAN-1683: «Keine Werbung». Only the mark: the day it was set and who
    # set it are the server's (services/no_advertising.py), never the client's.
    no_advertising: bool | None = None

    # --- FR-17 / FR-18 stored fields (KAN-50) ---
    # A key present with `null` clears the value (the service reads
    # model_dump(exclude_unset=True), so "absent" and "null" are distinct);
    # `advisor_id: null` is how the UI un-assigns an advisor (D-24), and
    # the create-time default is never re-applied here.
    title: str | None = Field(default=None, max_length=50)
    gender: Gender | None = None
    website: str | None = Field(default=None, max_length=500)
    newsletter: bool | None = None
    payment_terms: PaymentTerms | None = None
    credit_limit: DecimalStr | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    iban: Iban | None = None
    vat_registered: bool | None = None
    vat_status_confirmed: bool | None = None
    advisor_id: uuid.UUID | None = None
    contact_since: dt.date | None = None
    next_follow_up: dt.date | None = None
    tags: list[str] | None = None
    # KAN-466: the full set of the contact's contact groups (full replace,
    # like `tags`); `null` reads as `[]`. A group the acting Betrieb may not
    # set is read-only from there: adding one is 422
    # `contact_group_not_enabled`, leaving one out 422 `contact_group_read_only`.
    contact_groups: list[str] | None = None
    # KAN-464: the full set of the contact's roles (full replace, like
    # `tags`); KAN-1280: `[]` leaves the contact with none, `null` is
    # refused (it names no set). Taking the `contact` role
    # away closes its fields (Q1): see services/roles.py.
    roles: list[ContactRole] | None = None
    notes: str | None = None

    @field_validator("website")
    @classmethod
    def _website_scheme(cls, value: str | None) -> str | None:
        return _normalise_website(value)

    @field_validator("tags")
    @classmethod
    def _clean_tags(cls, value: list[str] | None) -> list[str]:
        # KAN-406 (Anto, option A): `tags: null` clears the tags, like `[]`.
        # A field validator runs only for a key the body sends, so `None`
        # here is an explicit null; an absent key still leaves them alone.
        return [] if value is None else _normalise_tags(value)

    @field_validator("contact_groups")
    @classmethod
    def _clean_contact_groups(cls, value: list[str] | None) -> list[str]:
        return [] if value is None else _normalise_contact_groups(value)

    @field_validator("roles")
    @classmethod
    def _clean_roles(cls, value: list[ContactRole] | None) -> list[ContactRole]:
        # An explicit null names no set of roles; `[]` is the empty one.
        if value is None:
            raise ValueError("roles cannot be null — send [] for a contact with no role.")
        return _normalise_roles(value)

    @field_validator(
        "language",
        "lifecycle_status",
        "marketing_consent",
        "no_advertising",
        "gender",
        "newsletter",
        "vat_registered",
        "vat_status_confirmed",
    )
    @classmethod
    def _not_null_column_not_cleared(cls, value: Any, info: ValidationInfo) -> Any:
        # KAN-394: these columns are NOT NULL on the model. A field
        # validator runs only for a key the body sends, so `None` here is an
        # explicit null — a malformed request (422 naming the field), not a
        # conflict the database would report after the write. Leaving the
        # key out keeps the value. `no_advertising` is no column of its own
        # (KAN-1683: the mark is its time), and a mark is set or it is not.
        if value is not None:
            return value
        if info.field_name == "gender":
            # gender defaults to `unspecified`; to "reset" it a caller sends
            # that value, never null.
            raise ValueError("gender cannot be cleared — set it to 'unspecified' instead.")
        raise ValueError(f"{to_camel(info.field_name or '')} cannot be cleared — send a value or leave the field out.")

    @model_validator(mode="after")
    def _reject_merged_via_patch(self) -> "ContactUpdate":
        if self.lifecycle_status == ContactLifecycleStatus.MERGED:
            raise ValueError("lifecycle_status 'merged' can only be set via POST /v1/contacts/{id}/merge.")
        return self



class ContactRead(CamelModel):
    id: uuid.UUID
    group_id: uuid.UUID
    contact_number: str
    contact_type: ContactType
    language: Language
    salutation: Salutation | None
    first_name: str | None
    last_name: str | None
    birth_date: dt.date | None
    nationality: str | None
    title: str | None
    gender: Gender
    company_name: str | None
    legal_form: LegalForm | None
    # tax_id deliberately absent — write-only, never returned.
    preferred_channel: PreferredChannel | None
    website: str | None
    newsletter: bool
    # Six read-model projections (ADR-067) — computed from contact_phone/
    # email/address child rows, never stored columns. The grid's flat
    # Mobile/Email/Work-phone columns read these, not a Contact field.
    phone_mobile: str | None = None
    phone_landline: str | None = None
    phone_work: str | None = None
    email: str | None = None
    email_secondary: str | None = None
    address: ContactAddressRead | None = None
    lifecycle_status: ContactLifecycleStatus
    source: ContactSource | None
    source_ref: str | None
    duplicate_of_contact_id: uuid.UUID | None
    marketing_consent: bool
    # KAN-1683 — «Keine Werbung»: refuses every marketing send. The label is
    # named on read (ADR-093): None for a sister Betrieb's user while the
    # group's read is off, the screen then says «unknown user».
    no_advertising: bool
    no_advertising_at: dt.datetime | None
    no_advertising_by_id: uuid.UUID | None
    no_advertising_by_label: str | None = None
    # WP-8 PR-6 (ADR-065/S-D19) — stops a contract, never an offer; see
    # app.contact.services.contact.set_credit_block.
    credit_block: bool
    credit_block_reason: str | None
    credit_blocked_at: dt.datetime | None
    # KAN-810 — «Gesperrt»: refuses a workshop order; see
    # app.contact.services.contact.set_block.
    blocked: bool
    blocked_reason: str | None
    blocked_at: dt.datetime | None

    # --- FR-17 / FR-18 stored fields (KAN-50) ---
    payment_terms: PaymentTerms | None
    credit_limit: Decimal | None
    iban: str | None
    vat_registered: bool
    vat_status_confirmed: bool
    # advisor: the P-2 three-column pattern — id + denormalised label +
    # refresh timestamp. `advisor_id` is a platform User id (no FK).
    advisor_id: uuid.UUID | None
    advisor_label: str | None
    advisor_label_refreshed_at: dt.datetime | None
    contact_since: dt.date | None
    next_follow_up: dt.date | None
    notes: str | None
    tags: list[str] = Field(default_factory=list)
    # KAN-466: codes of the platform list `contact_group`, sorted; labels come
    # from GET /v1/dealerships/{id}/contact-groups.
    contact_groups: list[str] = Field(default_factory=list)
    # KAN-464: the roles the contact holds today (`contact`, `supplier`),
    # sorted; the closed periods are in the History tab.
    roles: list[ContactRole] = Field(default_factory=list)
    # Provenance — the dealership that created the record (ADR-014: the
    # GROUP owns the contact). Never scopes a read.
    dealership_id: uuid.UUID | None

    version: int
    created_at: dt.datetime
    updated_at: dt.datetime
    created_by: uuid.UUID | None
    updated_by: uuid.UUID | None


class ContactPage(CamelModel):
    items: list[ContactRead]
    next_cursor: str | None
    # U-07: exact below Settings.count_exact_threshold, "at least total"
    # above it (total_is_estimate=True) — never a full scan on a filtered
    # 100k-row table just to render a footer.
    total: int
    total_is_estimate: bool


class ContactAdvisorOption(CamelModel):
    """One option for the contact record's advisor picker (KAN-50 / D-24)
    — someone who may advise in the ACTING dealership: an active or invited
    user homed there or an active member of it (KAN-410). `label` is the
    same `First Last` denormalised into `Contact.advisor_label` on
    assignment.
    """

    id: uuid.UUID
    label: str


class ContactAdvisorOptionList(CamelModel):
    items: list[ContactAdvisorOption]


class ContactMergeRequest(CamelModel):
    duplicate_of_contact_id: uuid.UUID


class ContactExternalIdCreate(CamelModel):
    system_name: str = Field(max_length=100, min_length=1)
    external_id: str = Field(max_length=255, min_length=1)


class ContactExternalIdUpdate(CamelModel):
    system_name: str | None = Field(default=None, max_length=100, min_length=1)
    external_id: str | None = Field(default=None, max_length=255, min_length=1)

    @field_validator("system_name", "external_id")
    @classmethod
    def _not_null_column_not_cleared(cls, value: str | None, info: ValidationInfo) -> str:
        # KAN-483: both columns are NOT NULL. A field validator runs only for
        # a key the body sends, so `None` here is an explicit null — a
        # malformed request (422 naming the field), never the 409
        # external_id_taken the NOT NULL constraint used to be answered with.
        if value is None:
            raise ValueError(f"{to_camel(info.field_name or '')} cannot be cleared — send a value or leave the field out.")
        return value


class ContactExternalIdRead(CamelModel):
    id: uuid.UUID
    contact_id: uuid.UUID
    system_name: str
    external_id: str
    created_at: dt.datetime
    updated_at: dt.datetime


class ContactExternalIdPage(CamelModel):
    items: list[ContactExternalIdRead]


class ContactDuplicateCandidate(CamelModel):
    """Reshaped in Phase B (D-07). The previous shape required first_name and
    last_name, which meant a *business* contact among the candidates raised
    a serialisation error — i.e. duplicate detection crashed precisely when
    it found a company. Both name fields are now optional, company_name and
    contact_type are included so the UI can label the row, and the primary
    contact details come along so the advisor can recognise the person
    without opening the record.
    """

    id: uuid.UUID
    contact_number: str
    contact_type: ContactType
    first_name: str | None = None
    last_name: str | None = None
    company_name: str | None = None
    primary_phone: str | None = None
    primary_email: str | None = None
    lifecycle_status: ContactLifecycleStatus
    # "exact" when an email address or phone number matched outright,
    # "similar" for a name match. Drives the badge in the duplicate panel.
    match: str


class ContactDuplicateCandidateList(CamelModel):
    items: list[ContactDuplicateCandidate]


class ContactCandidate(CamelModel):
    """KAN-1516 (slice 10, O-5): a contact that fits a typed person, and on what it fits."""

    id: uuid.UUID
    contact_number: str
    contact_type: ContactType
    first_name: str | None = None
    last_name: str | None = None
    company_name: str | None = None
    primary_phone: str | None = None
    primary_email: str | None = None
    lifecycle_status: ContactLifecycleStatus
    # `email`, `phone`, `name`: what the typed person shares with this contact.
    matched_on: list[Literal["email", "phone", "name"]]


class ContactCandidateList(CamelModel):
    items: list[ContactCandidate]
    # The one exact hit, picked beforehand so the advisor confirms with one click; null when the
    # typed details fit nobody exactly or point at more than one contact (check 1136).
    picked_id: uuid.UUID | None = None


class ContactVehicleCreate(CamelModel):
    """role is not offered on update (see ContactVehicleUpdate) — an
    ownership/keeper/driver change hands is a new row with its own
    effective_from, per FR-10 and VehicleParty's own docstring.
    """

    vehicle_id: uuid.UUID
    role: VehiclePartyRole
    # Defaults to now server-side when omitted (D-12) — most creates are
    # "this relationship starts today", and forcing every caller to compute
    # that themselves is friction for no benefit.
    effective_from: dt.datetime | None = None
    effective_to: dt.datetime | None = None


class ContactVehicleUpdate(CamelModel):
    effective_from: dt.datetime | None = None
    effective_to: dt.datetime | None = None


class VehiclePartySummary(CamelModel):
    """Just enough for the 360 view's Vehicles tab to render a row — not a
    full VehicleRead, which also carries the custody-visibility-redacted
    `status`/`currentCustodianPartnerId` fields that don't apply to "which
    contact is which party" and would require re-implementing that
    redaction rule here for no reason.

    KAN-31: make/model/modelYear are nullable, unlike the legacy Vehicle
    table this replaced — vehicle_mdm carries them only via an OPTIONAL
    catalogue_variant match (VehicleMdm.make/model/trim/model_year, the
    read-only properties that do this resolution). An unmatched vehicle_mdm
    row (catalogue_match_status=unverified) is the common case today, not
    an edge case — every fixture in the existing allocation test suite
    creates one. A full catalogue-aware summary (falling back through
    provider data, say) is not built (an unbuilt feature, not an ADR: the
    ADR-073 label once used for it was retired, KAN-88); this is the minimal,
    always-correct version. The frontend falls back to the vehicle number
    when these are null.
    """

    id: uuid.UUID
    # KAN-339: nullable — the label is the party row's own copy (KAN-84),
    # and a row whose vehicle_id names no vehicle_mdm record (a legacy
    # `vehicle` id, or a row written outside the production path) has no
    # copy until the vehicle exists. Such a row still renders, with these
    # null, and contact reconciliation reports it
    # ("vehicle_party.vehicle_id -> vehicle_mdm.id"); a 500 would blank the
    # whole Vehicles tab for one stale row. When present, vehicle_number is
    # the fallback label when make/model are null, same convention the
    # global vehicle search already uses (DmsShell.tsx).
    vin: str | None
    vehicle_number: str | None
    make: str | None
    model: str | None
    model_year: int | None
    trim: str | None


class OtherVehiclePartySummary(CamelModel):
    """KAN-49 / FR-19 — the other open party rows on the SAME vehicle, so a
    seller taking a leased company car in trade sees owner/keeper/driver as
    three different people, not just "this contact's car". Live-resolved
    (intra-context: VehicleParty.contact_id -> another Contact row), not
    the three-column denormalization pattern — that pattern is for
    CROSS-context references (rule #2/#3); this is contact -> contact.
    Closed rows are excluded — they are not parties now.
    """

    contact_id: uuid.UUID
    role: VehiclePartyRole
    display_name: str
    # KAN-644: a party whose start is still to come is upcoming, not current;
    # the tab says «ab <date>». Optional: an additive contract change.
    effective_from: dt.datetime | None = None


class VehicleStockLinkSummary(CamelModel):
    """FR-19's 2026-09-07 amendment — a vehicle currently in the group's
    own stock links to its stock item, beside the party roles. Just enough
    to link and label; never price/margin (ADR-029/049 stay private to the
    legal entity, and this read doesn't even fetch them)."""

    id: uuid.UUID
    stock_number: str


class ContactVehicleRead(CamelModel):
    id: uuid.UUID
    contact_id: uuid.UUID
    vehicle_id: uuid.UUID
    role: VehiclePartyRole
    effective_from: dt.datetime
    effective_to: dt.datetime | None
    # KAN-347 (ADR-064): the survivor a contact merge kept this row closed
    # for (KAN-177 — the survivor already held its vehicle, role and start);
    # null on every other row. Lets a reader tell a merge from an ended role.
    merged_into_contact_id: uuid.UUID | None = None
    # KAN-680 (Anto, 2026-11-13, option A): the record a vehicle merge kept
    # this row as history for (KAN-672), and that record's VIN, which the
    # Vehicles tab's page fills in its batch pass (null on a single-row read);
    # null on every other row. The tab marks the row and links the record.
    merged_into_vehicle_id: uuid.UUID | None = None
    merged_into_vehicle_vin: str | None = None
    vehicle: VehiclePartySummary
    # KAN-49 / FR-19 — populated in a batch pass by the route, not derivable
    # from the ORM row alone; see list_other_vehicle_parties_batch and
    # get_stock_items_for_vehicles. Empty list / null are the common case.
    other_parties: list[OtherVehiclePartySummary] = Field(default_factory=list)
    stock_item: VehicleStockLinkSummary | None = None
    created_at: dt.datetime
    updated_at: dt.datetime


class ContactVehiclePage(CamelModel):
    items: list[ContactVehicleRead]


class ContactHistoryPage(AuditEventPage):
    """KAN-371: the contact's audit events plus `labels`, id → display label
    for the ids they carry (a Betrieb, a user, another contact, a vehicle)
    and their actors, resolved on read. An id absent from `labels` names
    nothing this group can see."""

    labels: dict[str, str] = Field(default_factory=dict)
