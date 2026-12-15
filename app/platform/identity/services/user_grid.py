"""The Users list's column registry (KAN-461 PR-4b; ADR-179, FR-UI-01, ADR-060: every
column sortable and filterable server-side). Each stored field the Users screen shows sorts
and filters through `app.core.list_query`; the grid reads which ones sort, its filter fields
and its default columns from `GET /v1/dealerships/{dealership_id}/users/grid-schema`.

Every persisted column of `User` is a registry column or on `USER_EXCLUDED_COLUMNS` with the
reason it is not one; `tests/platform/test_kan461_user_grid.py` holds the two lists to the
model, so a new column fails until someone decides.

The screen's status chip (`status`), the job-title parameter (`role`) and the search box (`q`)
stay as they were; a filter is ANDed with them. The status filters the stored status: «Einladung
abgelaufen» is an invitation whose link has lapsed (derived on read from the invitation row),
so it is found under «Eingeladen».

The columns worked out from platform's other rows - the access roles, the line manager's and
the actors' names, the sites, the other Betriebe - sort and filter too (Anto's U-10: every column
on every grid), as SQL expressions on the row (`models/user_grid_columns.py`). «Weitere Betriebe»
shows only the sister Betriebe the reader may see (KAN-199), so its sort and filter are bound to
the reader per request (`user_columns(visible_dealership_ids=…)`); the unbound entry of
`USER_COLUMNS` serves the schema and the guards and refuses to filter.

Word columns sort under `nexotec_text_sort` (ADR-190, applied by `SortField`); the phone
numbers, the employee number and the sales-advisor code are identifiers and keep byte order.
"""

import dataclasses
import uuid
from collections.abc import Collection
from typing import Any

from sqlalchemy import ColumnElement, false, func, not_, or_

from app.core.auth import AccessRole
from app.core.i18n import SwissLanguage
from app.core.list_query import ColumnSpec, GridSchemaRead, Registry, grid_schema
from app.platform.identity.models.user import EmploymentStatus, User, UserRole, UserStatus
from app.platform.identity.models.user_grid_columns import (
    additional_location_named,
    other_dealership_named,
    other_dealerships_column,
    roles_text_holds,
)
from app.platform.organisation.models.dealership import Dealership, Location

_L = "usersAdmin.columns."


def _access_roles_filter(operator: str, value: Any) -> ColumnElement[bool]:
    """A person matches when they hold the role; «ist nicht» keeps everyone without it."""

    if operator == "in":
        return or_(false(), *(roles_text_holds(code) for code in value))
    holds = roles_text_holds(value)
    return holds if operator == "is" else not_(holds)


def _name_condition(column: Any, operator: str, value: str) -> ColumnElement[bool]:
    if operator == "contains":
        return column.icontains(value, autoescape=True)
    return func.lower(column) == value.lower()


def _additional_locations_filter(operator: str, value: Any) -> ColumnElement[bool]:
    """A person matches when one of their further sites does; «ist nicht gleich» keeps those
    with no such site, none at all included (ADR-102)."""

    named = additional_location_named(_name_condition(Location.name, operator, value))
    return not_(named) if operator == "notEquals" else named


def _unbound_other_dealerships_filter(operator: str, value: Any) -> ColumnElement[bool]:
    raise AssertionError(
        "the other businesses column shows what the reader may see: run the list on user_columns(visible_dealership_ids=…)"
    )


def _other_dealerships_filter(visible: Collection[uuid.UUID] | None):
    def build(operator: str, value: Any) -> ColumnElement[bool]:
        named = other_dealership_named(visible, _name_condition(Dealership.legal_name, operator, value))
        return not_(named) if operator == "notEquals" else named

    return build


USER_COLUMNS: Registry = (
    # «Name» shows the first and the last name and sorts by the last (the default sort).
    ColumnSpec("lastName", User.last_name, "text", _L + "lastName", default_visible=True),
    ColumnSpec("firstName", User.first_name, "text", _L + "firstName"),
    ColumnSpec(
        "status", User.status, "enum", _L + "status", default_visible=True,
        enum=UserStatus, enum_label_prefix="usersAdmin.status",
    ),
    ColumnSpec("role", User.role, "enum", _L + "jobTitle", default_visible=True, enum=UserRole, enum_label_prefix="userRole"),
    # «Zugriff»: the roles as codes; sorted as the cell shows them, `platform_admin` left out.
    ColumnSpec(
        "accessRoles", User.access_roles, "enum", _L + "access", default_visible=True,
        enum=AccessRole, enum_label_prefix="usersAdmin.accessRole",
        sort_column=User.grid_access_roles_sort, filter_builder=_access_roles_filter,  # type: ignore[attr-defined]
    ),
    ColumnSpec("isDealerManager", User.is_dealer_manager, "boolean", _L + "manager", default_visible=True),
    # Bound to the reader per request (`user_columns`); this entry is the schema's.
    ColumnSpec(
        "otherDealerships", None, "text", _L + "otherDealerships", default_visible=True,
        sort_column=User.grid_other_dealerships, filter_builder=_unbound_other_dealerships_filter,  # type: ignore[attr-defined]
    ),
    ColumnSpec("primaryLocation", User.grid_primary_location, "text", _L + "primaryLocation", default_visible=True),  # type: ignore[attr-defined]
    ColumnSpec("lastLoginAt", User.last_login_at, "datetime", _L + "lastLogin", default_visible=True),
    # ADR-060: every other stored fact of the user, one click away.
    ColumnSpec("validTo", User.valid_to, "date", _L + "validTo"),
    ColumnSpec("validFrom", User.valid_from, "date", _L + "validFrom"),
    ColumnSpec("email", User.email, "text", _L + "email"),
    ColumnSpec("phone", User.phone, "text", _L + "mobile"),
    ColumnSpec("directDial", User.direct_dial, "text", _L + "directDial"),
    ColumnSpec("department", User.department, "text", _L + "department"),
    ColumnSpec("employeeNumber", User.employee_number, "text", _L + "employeeNumber"),
    ColumnSpec("lineManager", User.grid_line_manager, "text", _L + "lineManager"),  # type: ignore[attr-defined]
    ColumnSpec(
        "additionalLocations", None, "text", _L + "additionalLocations",
        sort_column=User.grid_additional_locations_sort, filter_builder=_additional_locations_filter,  # type: ignore[attr-defined]
    ),
    ColumnSpec(
        "employmentStatus", User.employment_status, "enum", _L + "employmentStatus",
        enum=EmploymentStatus, enum_label_prefix="usersAdmin.employmentStatus",
    ),
    ColumnSpec("salesAdvisorCode", User.sales_advisor_code, "text", _L + "salesAdvisorCode"),
    ColumnSpec("commissionRelevant", User.commission_relevant, "boolean", _L + "commissionRelevant"),
    ColumnSpec("invitedAt", User.invited_at, "datetime", _L + "invitedAt"),
    ColumnSpec("deactivatedAt", User.deactivated_at, "datetime", _L + "deactivatedAt"),
    ColumnSpec("deactivationReason", User.deactivation_reason, "text", _L + "deactivationReason"),
    # «Unterschrift»: whether a signature image is on file - the image itself is a file reference.
    ColumnSpec("hasSignatureImage", User.grid_has_signature_image, "boolean", _L + "signature"),  # type: ignore[attr-defined]
    ColumnSpec(
        "correspondenceLanguage", User.correspondence_language, "enum", _L + "correspondenceLanguage",
        enum=SwissLanguage, enum_label_prefix="account.languages",
    ),
    ColumnSpec("signatureBlock", User.signature_block, "text", _L + "signatureBlock"),
    # Who created and last changed the person, by the name the cell shows.
    ColumnSpec("createdBy", User.grid_created_by, "text", _L + "createdBy"),  # type: ignore[attr-defined]
    ColumnSpec("updatedBy", User.grid_updated_by, "text", _L + "updatedBy"),  # type: ignore[attr-defined]
    ColumnSpec("createdAt", User.created_at, "datetime", _L + "createdAt"),
    ColumnSpec("updatedAt", User.updated_at, "datetime", _L + "updatedAt"),
)

# ADR-060: each persisted column that is no grid column, with why. A new column of `User` fails
# the registry test until it is a column or listed here.
USER_EXCLUDED_COLUMNS: dict[str, str] = {
    "id": "the row's identity; the list opens the user by it",
    "tenant_id": "the list's scope (rule 7), the business in the path, the same for every row",
    "version": "If-Match bookkeeping, no business fact",
    "auth_identity_id": "the sign-in identity's reference, never shown (Authentication & Identity)",
    "line_manager_user_id": "a colleague's id; shown, sorted and filtered by the name, `lineManager`",
    "signature_image_ref": "a file reference; shown and filtered as `hasSignatureImage`",
    "photo_ref": "a file reference; shown as the photo beside the name (KAN-401)",
    "created_by": "a user id; shown, sorted and filtered by the name, `createdBy`",
    "updated_by": "a user id; shown, sorted and filtered by the name, `updatedBy`",
}

# Last name, then first name - as the screen always opened (KAN-200).
DEFAULT_USER_SORT = (("lastName", "asc"), ("firstName", "asc"))


def user_columns(*, visible_dealership_ids: Collection[uuid.UUID] | None) -> Registry:
    """The registry a list request runs on: `USER_COLUMNS` with «Weitere Betriebe» bound to the
    sister Betriebe the reader may see (None: every one, platform staff). The list loads the
    same expression into each row (`other_dealerships_expression`)."""

    column = other_dealerships_column(visible_dealership_ids=visible_dealership_ids)
    return tuple(
        dataclasses.replace(spec, sort_column=column, filter_builder=_other_dealerships_filter(visible_dealership_ids))
        if spec.api_name == "otherDealerships"
        else spec
        for spec in USER_COLUMNS
    )


def other_dealerships_expression(registry: Registry) -> Any:
    """The «Weitere Betriebe» expression a `user_columns` registry is bound to."""

    spec = next(spec for spec in registry if spec.api_name == "otherDealerships")
    if spec.filter_builder is _unbound_other_dealerships_filter:
        raise AssertionError("an unbound registry: run the list on user_columns(visible_dealership_ids=…)")
    return spec.sort_column


def user_grid_schema() -> GridSchemaRead:
    """The served schema of the Users list, as `platform.public` hands it to the type generator
    (scripts/generate_openapi_schema.py; ADR-047)."""

    return grid_schema(USER_COLUMNS)
