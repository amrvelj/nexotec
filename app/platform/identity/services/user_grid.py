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

The columns the screen works out from other records - the access roles' badge, the other
Betriebe, the sites, the line manager's and the actors' names - are not stored on `User` and
stay unsortable on the screen, as before (KAN-200).

Word columns sort under `nexotec_text_sort` (ADR-190, applied by `SortField`); the phone
numbers, the employee number and the sales-advisor code are identifiers and keep byte order.
"""

from app.core.i18n import SwissLanguage
from app.core.list_query import ColumnSpec, GridSchemaRead, Registry, grid_schema
from app.platform.identity.models.user import EmploymentStatus, User, UserRole, UserStatus

_L = "usersAdmin.columns."

USER_COLUMNS: Registry = (
    # «Name» shows the first and the last name and sorts by the last (the default sort).
    ColumnSpec("lastName", User.last_name, "text", _L + "lastName", default_visible=True),
    ColumnSpec("firstName", User.first_name, "text", _L + "firstName"),
    ColumnSpec(
        "status", User.status, "enum", _L + "status", default_visible=True,
        enum=UserStatus, enum_label_prefix="usersAdmin.status",
    ),
    ColumnSpec("role", User.role, "enum", _L + "jobTitle", default_visible=True, enum=UserRole, enum_label_prefix="userRole"),
    ColumnSpec("isDealerManager", User.is_dealer_manager, "boolean", _L + "manager", default_visible=True),
    ColumnSpec("lastLoginAt", User.last_login_at, "datetime", _L + "lastLogin", default_visible=True),
    # ADR-060: every other stored fact of the user, one click away.
    ColumnSpec("validTo", User.valid_to, "date", _L + "validTo"),
    ColumnSpec("validFrom", User.valid_from, "date", _L + "validFrom"),
    ColumnSpec("email", User.email, "text", _L + "email"),
    ColumnSpec("phone", User.phone, "text", _L + "mobile"),
    ColumnSpec("directDial", User.direct_dial, "text", _L + "directDial"),
    ColumnSpec("department", User.department, "text", _L + "department"),
    ColumnSpec("employeeNumber", User.employee_number, "text", _L + "employeeNumber"),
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
    "access_roles": "a list of codes, shown as the «Zugriff» badge; one role is no order and no single value to compare",
    "line_manager_user_id": "a colleague's id with no label column; the screen shows the name it finds among the colleagues",
    "signature_image_ref": "a file reference; shown and filtered as `hasSignatureImage`",
    "photo_ref": "a file reference; shown as the photo beside the name (KAN-401)",
    "created_by": "a user id with no label column; the screen shows the name it finds among the colleagues",
    "updated_by": "a user id with no label column; the screen shows the name it finds among the colleagues",
}

# Last name, then first name - as the screen always opened (KAN-200).
DEFAULT_USER_SORT = (("lastName", "asc"), ("firstName", "asc"))


def user_grid_schema() -> GridSchemaRead:
    """The served schema of the Users list, as `platform.public` hands it to the type generator
    (scripts/generate_openapi_schema.py; ADR-047)."""

    return grid_schema(USER_COLUMNS)
