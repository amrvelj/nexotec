"""The Contacts grid's column registry (KAN-461 PR-2; ADR-060, FR-UI-01, U-10,
ADR-179): every persisted `contact` field a column, each sortable and
filterable through `app.core.list_query`, or on `CONTACT_EXCLUDED_COLUMNS` with
the reason it is not one; beside them the worked-out columns the grid shows —
the six ADR-067 projections and the domicile address (never stored), the
name and «Kontakt» cells, the roles, contact groups and tags.
`tests/contact/test_kan461_contact_grid.py` holds the lists to the model: a
new column fails until someone decides.

A field's API name is the grid's column id (the ids users' saved layouts and
views already carry), so `advisor` is the advisor's name and `contactTitle`
the title. Two fields filter outside the `filter` parameter, because their
values are not a fixed code set the schema can serve: the advisor (a person,
or «Nicht zugewiesen» — FR-A-37's queue: `advisorUserId`, `advisorUserIdNot`,
`unassigned`, `assigned`) and the contact groups (the platform list's codes:
`contactGroup`, `contactGroupNot`). They sort like every column; their
operator set is empty, with that reason.

The default-visible set is Anto's of 22.12.2026 (KAN-1206, answer 2 «A»): number, name, roles,
«Sperre» (both blocks in one), phone, e-mail and place; the SPA shows type, language, status,
advisor, tags and «Geändert» by themselves as the width allows (ADR-377 (6))."""

import enum
from typing import Any

from sqlalchemy import ColumnElement, and_, false, func, not_, or_, select

from app.contact.models.contact import (
    Contact,
    ContactLifecycleStatus,
    ContactRole,
    ContactSource,
    ContactTag,
    ContactType,
    Gender,
    Language,
    LegalForm,
    PaymentTerms,
    PreferredChannel,
    Salutation,
)
from app.contact.services.roles import CUSTOMER_LIFECYCLE_STATUSES, holds_no_role, holds_role
from app.core.constants import CANTON_CODES
from app.core.list_query import ColumnSpec, Filter, GridSchemaRead, Registry, grid_schema

_L = "contactsList.columns."
_E = "contactEnums."

# The 26 cantons as the grid's options: the domicile address's canton is
# derived from the postal code (D-13), one of these or none. The SPA labels
# them, and the four languages, from its shared lists (`CANTON_OPTIONS`; the
# endonyms of KAN-343), not from the served label keys.
Canton = enum.Enum("Canton", {code: code for code in sorted(CANTON_CODES)}, type=str)  # type: ignore[misc]


def _grid(name: str) -> Any:
    """A worked-out column of `Contact` (`models/contact.py`, `grid_*`)."""

    return getattr(Contact, name)


def _lifecycle_clause(code: str) -> ColumnElement[bool]:
    status = ContactLifecycleStatus(code)
    same = Contact.lifecycle_status == status
    # Prospect / active / inactive are the customer role's (KAN-464 Q1): a
    # contact without the role has no such status.
    return and_(same, holds_role(ContactRole.CUSTOMER)) if status in CUSTOMER_LIFECYCLE_STATUSES else same


def _lifecycle_filter(operator: str, value: Any) -> ColumnElement[bool]:
    if operator == "in":
        return or_(false(), *(_lifecycle_clause(code) for code in value))
    clause = _lifecycle_clause(value)
    # «ist nicht» keeps a contact without the customer role (ADR-102).
    return clause if operator == "is" else not_(clause)


# KAN-1280 (Anto, 2026-12-21, A): the «Rollen» filter's values — each role,
# and «Ohne Rolle» for a contact that holds none. A filter value only: no
# contact stores `none`, the roles stay `ContactRole`.
# A test holds it to every `ContactRole`.
class ContactRoleFilter(str, enum.Enum):
    CUSTOMER = ContactRole.CUSTOMER.value
    SUPPLIER = ContactRole.SUPPLIER.value
    NONE = "none"


def _role_clause(code: str) -> ColumnElement[bool]:
    return holds_no_role() if code == ContactRoleFilter.NONE.value else holds_role(ContactRole(code))


def _roles_filter(operator: str, value: Any) -> ColumnElement[bool]:
    if operator == "in":
        return or_(false(), *(_role_clause(code) for code in value))
    clause = _role_clause(value)
    return clause if operator == "is" else not_(clause)


def _tags_filter(operator: str, value: Any) -> ColumnElement[bool]:
    """Text conditions over the tags: a contact matches when one of its tags
    does; «ist nicht gleich» keeps the contacts with no such tag, none at all
    included (ADR-102)."""

    if operator == "contains":
        match = ContactTag.tag.icontains(value, autoescape=True)
    else:
        match = func.lower(ContactTag.tag) == value.lower()
    carries = select(ContactTag.id).where(ContactTag.contact_id == Contact.id, match).exists()
    return not_(carries) if operator == "notEquals" else carries


_NOT_FILTERED_HERE = (
    "its values are not a fixed code set the schema can serve; the grid filters it through its own select "
    "and parameters (services/contact_grid.py)"
)


def _text(api_name: str, column: Any, label: str, **kwargs: Any) -> ColumnSpec:
    return ColumnSpec(api_name, column, "text", _L + label, **kwargs)


def _enum(api_name: str, column: Any, label: str, enum_cls: type[enum.Enum], prefix: str, **kwargs: Any) -> ColumnSpec:
    return ColumnSpec(api_name, column, "enum", _L + label, enum=enum_cls, enum_label_prefix=_E + prefix, **kwargs)


CONTACT_COLUMNS: Registry = (
    # Anto's default set (KAN-1206, 22.12.2026, answer 2 «A»), in his order.
    _text("contactNumber", Contact.contact_number, "contactNumber", default_visible=True),
    _text("name", _grid("grid_name"), "name", default_visible=True, sort_column=_grid("grid_name_sort")),
    _enum(
        "roles", None, "roles", ContactRoleFilter, "role", default_visible=True,
        sort_column=_grid("grid_roles_sort"), filter_builder=_roles_filter,
    ),
    # «Sperre»: «Gesperrt» or the credit block, one column for both (Anto, answer 2 «A»); it sorts
    # a blocked contact after an unblocked one, ascending.
    ColumnSpec("blocks", _grid("grid_blocks"), "boolean", _L + "blocks", default_visible=True),
    _text("phone", _grid("grid_phone"), "phone", default_visible=True),
    _text("email", _grid("grid_email"), "email", default_visible=True),
    _text("addressLocality", _grid("grid_address_locality"), "addressLocality", default_visible=True),
    # Shown by the SPA as the width allows (`meta.auto`), else one click away.
    _enum("contactType", Contact.contact_type, "type", ContactType, "contactType"),
    _enum("language", Contact.language, "language", Language, "language"),
    _enum(
        "lifecycleStatus", Contact.lifecycle_status, "status", ContactLifecycleStatus, "lifecycleStatus",
        filter_builder=_lifecycle_filter,
    ),
    _text(
        "advisor", Contact.advisor_label, "advisor",
        operators=(), operators_reason="a person or «Nicht zugewiesen»: " + _NOT_FILTERED_HERE,
    ),
    _text("tags", None, "tags", sort_column=_grid("grid_tags_sort"), filter_builder=_tags_filter),
    # Every other field, one click away.
    _text("contact", _grid("grid_reach"), "contact"),
    _text(
        "contactGroups", None, "contactGroups", sort_column=_grid("grid_contact_groups_sort"),
        operators=(), operators_reason="the platform list's codes: " + _NOT_FILTERED_HERE,
        filter_builder=lambda _operator, _value: false(),
    ),
    _enum("salutation", Contact.salutation, "salutation", Salutation, "salutation"),
    _text("contactTitle", Contact.title, "contactTitle"),
    _text("firstName", Contact.first_name, "firstName"),
    _text("lastName", Contact.last_name, "lastName"),
    _enum("gender", Contact.gender, "gender", Gender, "gender"),
    _text("companyName", Contact.company_name, "companyName"),
    _enum("legalForm", Contact.legal_form, "legalForm", LegalForm, "legalForm"),
    _text("website", Contact.website, "website"),
    ColumnSpec("birthDate", Contact.birth_date, "date", _L + "birthDate"),
    _text("nationality", Contact.nationality, "nationality"),
    _text("phoneMobile", _grid("grid_phone_mobile"), "phoneMobile"),
    _text("phoneLandline", _grid("grid_phone_landline"), "phoneLandline"),
    _text("phoneWork", _grid("grid_phone_work"), "phoneWork"),
    _text("emailSecondary", _grid("grid_email_secondary"), "emailSecondary"),
    _text("addressStreet", _grid("grid_address_street"), "addressStreet"),
    _text("addressHouseNumber", _grid("grid_address_house_number"), "addressHouseNumber"),
    _text("addressLine2", _grid("grid_address_line2"), "addressLine2"),
    _text("addressPostalCode", _grid("grid_address_postal_code"), "addressPostalCode"),
    _enum("addressCanton", _grid("grid_address_canton"), "canton", Canton, "canton"),
    _text("addressCountry", _grid("grid_address_country"), "country"),
    _enum("preferredChannel", Contact.preferred_channel, "preferredChannel", PreferredChannel, "preferredChannel"),
    _enum("source", Contact.source, "source", ContactSource, "source"),
    _text("sourceRef", Contact.source_ref, "sourceRef"),
    _text("notes", Contact.notes, "notes"),
    ColumnSpec("marketingConsent", Contact.marketing_consent, "boolean", _L + "marketingConsent"),
    ColumnSpec("noAdvertising", Contact.grid_no_advertising, "boolean", _L + "noAdvertising"),  # type: ignore[attr-defined]
    ColumnSpec("noAdvertisingAt", Contact.no_advertising_at, "datetime", _L + "noAdvertisingAt"),
    ColumnSpec("newsletter", Contact.newsletter, "boolean", _L + "newsletter"),
    _enum("paymentTerms", Contact.payment_terms, "paymentTerms", PaymentTerms, "paymentTerms"),
    ColumnSpec("creditLimit", Contact.credit_limit, "money", _L + "creditLimit"),
    _text("iban", Contact.iban, "iban"),
    ColumnSpec("vatRegistered", Contact.vat_registered, "boolean", _L + "vatRegistered"),
    ColumnSpec("vatStatusConfirmed", Contact.vat_status_confirmed, "boolean", _L + "vatStatusConfirmed"),
    ColumnSpec("creditBlock", Contact.credit_block, "boolean", _L + "creditBlock"),
    _text("creditBlockReason", Contact.credit_block_reason, "creditBlockReason"),
    ColumnSpec("creditBlockedAt", Contact.credit_blocked_at, "datetime", _L + "creditBlockedAt"),
    ColumnSpec("blocked", Contact.blocked, "boolean", _L + "blocked"),
    _text("blockedReason", Contact.blocked_reason, "blockedReason"),
    ColumnSpec("blockedAt", Contact.blocked_at, "datetime", _L + "blockedAt"),
    ColumnSpec("contactSince", Contact.contact_since, "date", _L + "contactSince"),
    ColumnSpec("nextFollowUp", Contact.next_follow_up, "date", _L + "nextFollowUp"),
    ColumnSpec("createdAt", Contact.created_at, "datetime", _L + "created"),
    # The default sort; shown by the SPA as the width allows.
    ColumnSpec("updatedAt", Contact.updated_at, "datetime", _L + "changed"),
)

# Each persisted `contact` column that is not a grid column, and why (ADR-060:
# these are ids, bookkeeping, a scope, a secret or a frozen copy — no
# business fact of their own on a grid).
CONTACT_EXCLUDED_COLUMNS: dict[str, str] = {
    "id": "the row's identity; the grid opens the contact by it",
    "group_id": "the list's scope (rule 7, ADR-014), the same for every row",
    "version": "If-Match bookkeeping, no business fact",
    "created_by": "a user id with no label column; the History tab names it",
    "updated_by": "a user id with no label column; the History tab names it",
    "dealership_id": "the creating business's id, provenance only (ADR-014), with no label column",
    "tax_id": "encrypted, write-only, never returned (EncryptedString); a whole UID is found by the search box (KAN-819)",
    "tax_id_search_key": "the UID's keyed blind index (ADR-218), no value of its own",
    "no_advertising_by_id": "a user id with no label column; the contact's page and its History tab name it",
    "duplicate_of_contact_id": "a merged record's survivor id; the merged record names its survivor on its own screen",
    "advisor_id": "the advisor's user id; shown by `advisor`, filtered by the advisor select",
    "advisor_label_refreshed_at": "label-refresh bookkeeping (the three-column pattern)",
    "address_street": "the frozen pre-ADR-067 mirror; the address columns read the domicile address (ADR-067)",
    "address_house_number": "the frozen pre-ADR-067 mirror; the address columns read the domicile address (ADR-067)",
    "address_postal_code": "the frozen pre-ADR-067 mirror; the address columns read the domicile address (ADR-067)",
    "address_locality": "the frozen pre-ADR-067 mirror; the address columns read the domicile address (ADR-067)",
    "address_canton": "the frozen pre-ADR-067 mirror; the address columns read the domicile address (ADR-067)",
    "address_country": "the frozen pre-ADR-067 mirror; the address columns read the domicile address (ADR-067)",
}

DEFAULT_CONTACT_SORT: tuple[tuple[str, str], ...] = (("updatedAt", "desc"),)


def names_merged(filters: list[Filter]) -> bool:
    """Whether a `lifecycleStatus` predicate asks for merged contacts — the
    list hides them otherwise (a merged record is a tombstone)."""

    merged = ContactLifecycleStatus.MERGED.value
    for item in filters:
        if item.spec.api_name != "lifecycleStatus":
            continue
        if (item.operator == "is" and item.value == merged) or (item.operator == "in" and merged in item.value):
            return True
    return False


def contact_grid_schema() -> GridSchemaRead:
    """The served schema of the Contacts grid, as `contact.public` hands it to
    the type generator (scripts/generate_openapi_schema.py)."""

    return grid_schema(CONTACT_COLUMNS)
