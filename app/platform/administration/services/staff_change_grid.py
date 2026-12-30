"""«Änderungen durch Nexotec» (KAN-914, D-A-54): the columns of the list (ADR-060, FR-UI-01) and what it
reads.

It is a read of the append-only audit log beside `app.core.audit`'s own — never a second record. A row
belongs to it when its subject is the Betrieb (`tenant_id`), its actor is homed in Nexotec's own tenant,
and it wrote something. Homed, not «holds `platform_admin` today»: a change stays listed after the
employee who made it lost the role.

`StaffChange` maps that read — audit rows joined to their actor, with area, kind and stated reason worked
out in SQL — so every column sorts, filters and pages like a stored one. It has a base of its own: it is
no table, and neither Alembic nor the walks over the application's tables see it.
"""

import datetime as dt
import enum
import uuid
from typing import Any

from sqlalchemy import String, and_, case, func, null, select, type_coerce
from sqlalchemy.orm import DeclarativeBase, Mapped

from app.core.audit_model import AuditEvent
from app.core.enum_type import StoredEnum
from app.core.list_query import OPERATORS_BY_TYPE, ColumnSpec, GridSchemaRead, Registry, grid_schema
from app.platform.administration.services.offboarding import OFFBOARDING_REASON
from app.platform.identity.models.user import User
from app.platform.identity.services.recovery import RecordedAction
from app.platform.organisation.models.dealership import PLATFORM_DEALERSHIP_ID
from app.platform.organisation.services.bank_account import DEFAULT_MOVED_REASON
from app.platform.organisation.services.location import FIRST_LOCATION_REASON


class StaffChangeArea(str, enum.Enum):
    """The part of the Verwaltung a change was made in, as the screens name it."""

    BUSINESS = "business"
    BANK_ACCOUNTS = "bank_accounts"
    NUMBER_RANGES = "number_ranges"
    LOCATIONS = "locations"
    BRANDING = "branding"
    STANDARD_TEXTS = "standard_texts"
    SETTINGS = "settings"
    LABOUR_RATES = "labour_rates"
    WORKING_TIME = "working_time"
    PLANNER = "planner"
    SERVICE_CATALOGUE = "service_catalogue"
    PARTS = "parts"
    USERS = "users"
    SIGN_IN = "sign_in"
    MODULES = "modules"
    PUBLISHING = "publishing"
    VALUATIONS = "valuations"
    AI_PROMPTS = "ai_prompts"
    INTEGRATIONS = "integrations"
    OTHER = "other"


class StaffChangeKind(str, enum.Enum):
    CREATED = "created"
    CHANGED = "changed"
    REMOVED = "removed"


# The entity type an audit row names → its area. A type that is not here reads «Weiteres», never a code.
AREA_OF_ENTITY: dict[str, StaffChangeArea] = {
    "dealership": StaffChangeArea.BUSINESS,
    "dealership_settings": StaffChangeArea.BUSINESS,
    "dealership_bank_account": StaffChangeArea.BANK_ACCOUNTS,
    "number_range": StaffChangeArea.NUMBER_RANGES,
    "location": StaffChangeArea.LOCATIONS,
    "location_opening_hours": StaffChangeArea.LOCATIONS,
    "location_closure": StaffChangeArea.LOCATIONS,
    "document_template": StaffChangeArea.BRANDING,
    "standard_text": StaffChangeArea.STANDARD_TEXTS,
    "setting_value": StaffChangeArea.SETTINGS,
    "labour_rate": StaffChangeArea.LABOUR_RATES,
    "labour_rate_category": StaffChangeArea.LABOUR_RATES,
    "labour_rate_agreement": StaffChangeArea.LABOUR_RATES,
    "user_labour_category": StaffChangeArea.LABOUR_RATES,
    "worktime_absence_category": StaffChangeArea.WORKING_TIME,
    "worktime_break": StaffChangeArea.WORKING_TIME,
    "worktime_person": StaffChangeArea.WORKING_TIME,
    "worktime_template": StaffChangeArea.WORKING_TIME,
    "planning_workplace_type": StaffChangeArea.PLANNER,
    "planning_technician_type": StaffChangeArea.PLANNER,
    "planning_qualification": StaffChangeArea.PLANNER,
    "planning_resource": StaffChangeArea.PLANNER,
    "service_package": StaffChangeArea.SERVICE_CATALOGUE,
    "service_quick_choice": StaffChangeArea.SERVICE_CATALOGUE,
    # KAN-1389: the kinds of work, beside the catalogue in Verwaltung → Werkstatt.
    "service_work_kind": StaffChangeArea.SERVICE_CATALOGUE,
    "parts_unit": StaffChangeArea.PARTS,
    "parts_article_group": StaffChangeArea.PARTS,
    "parts_reason": StaffChangeArea.PARTS,
    "user": StaffChangeArea.USERS,
    "publishing_profile": StaffChangeArea.PUBLISHING,
    "valuation_deduction_preset": StaffChangeArea.VALUATIONS,
    "integration_ai_prompt": StaffChangeArea.AI_PROMPTS,
    "integration_connection": StaffChangeArea.INTEGRATIONS,
    "integration_secret_ref": StaffChangeArea.INTEGRATIONS,
    "integration_sending_identity": StaffChangeArea.INTEGRATIONS,
    "integration_gbp_location_binding": StaffChangeArea.INTEGRATIONS,
}
# «dealership» is also the subject of these writes; the action says which screen made them.
AREA_OF_DEALERSHIP_ACTION: dict[str, StaffChangeArea] = {
    "branding_updated": StaffChangeArea.BRANDING,
    "branding_asset_set": StaffChangeArea.BRANDING,
    "branding_asset_removed": StaffChangeArea.BRANDING,
    "auth_config_set": StaffChangeArea.SIGN_IN,
    "entitlements_set": StaffChangeArea.MODULES,
}

_CREATED = (
    "create", "membership_grant", "image_added", "location_override_created", "create_secret", "mailbox_connected",
    "business_profile_linked", "deduction_preset_created",
)
_REMOVED = (
    "delete", "withdraw", "membership_end", "branding_asset_removed", "agb_document_removed", "image_removed",
    "location_override_removed", "photo_removed", "signature_image_removed", "connected_account_revoked",
    "delete_secret", "business_profile_disconnected", "deduction_preset_deleted",
)

# Audited, but nothing was entered or changed: a secret used by an adapter, a payload read. A support
# session is the page's other list.
NOT_A_CHANGE_ENTITIES = ("support_session", "integration_call_payload")
NOT_A_CHANGE_ACTIONS = (
    "secret_resolved", "break_glass_read", "sandbox_refused_in_production", "demo_refused_in_production"
)

# The writes whose `reason` a person typed. Anywhere else the column holds a sentence of the system's, in
# English, that no screen asked anybody for: it is not shown as a reason.
STATED_REASON_ACTIONS: dict[str, tuple[str, ...]] = {
    "dealership": ("update", "offboarded"),
    "dealership_settings": ("update",),
    "dealership_bank_account": ("create", "update", "delete"),
    "location": ("create", "update"),
    "number_range": ("number_range_updated", "number_range_frozen_changed"),
    "user": ("update", "ownership_transferred", *(f"recovery_{a.value.replace('-', '_')}" for a in RecordedAction)),
}
SYSTEM_REASONS = (DEFAULT_MOVED_REASON, FIRST_LOCATION_REASON, OFFBOARDING_REASON)

_event = AuditEvent.__table__.alias("event")
_staff = User.__table__.alias("staff_member")

_area = type_coerce(
    case(
        *(
            (and_(_event.c.entity_type == "dealership", _event.c.action == action), area.value)
            for action, area in AREA_OF_DEALERSHIP_ACTION.items()
        ),
        *((_event.c.entity_type == entity, area.value) for entity, area in AREA_OF_ENTITY.items()),
        else_=StaffChangeArea.OTHER.value,
    ),
    StoredEnum(StaffChangeArea, length=32),
)
_kind = type_coerce(
    case(
        (_event.c.action.in_(_CREATED), StaffChangeKind.CREATED.value),
        (_event.c.action.in_(_REMOVED), StaffChangeKind.REMOVED.value),
        else_=StaffChangeKind.CHANGED.value,
    ),
    StoredEnum(StaffChangeKind, length=16),
)
_stated_reason = case(
    (_event.c.reason.in_(SYSTEM_REASONS), null()),
    *(
        (and_(_event.c.entity_type == entity, _event.c.action.in_(actions)), _event.c.reason)
        for entity, actions in STATED_REASON_ACTIONS.items()
    ),
    else_=null(),
)

_staff_changes = (
    select(
        _event.c.id,
        _event.c.tenant_id,
        _event.c.created_at,
        _event.c.actor_id,
        _event.c.entity_type,
        _event.c.entity_id,
        _event.c.action,
        _event.c.before,
        _event.c.after,
        type_coerce(func.concat_ws(" ", _staff.c.first_name, _staff.c.last_name), String()).label("staff_name"),
        _area.label("area"),
        _kind.label("kind"),
        type_coerce(_stated_reason, String()).label("stated_reason"),
    )
    .join(_staff, _staff.c.id == _event.c.actor_id)
    .where(
        _staff.c.tenant_id == PLATFORM_DEALERSHIP_ID,
        _event.c.entity_type.not_in(NOT_A_CHANGE_ENTITIES),
        _event.c.action.not_in(NOT_A_CHANGE_ACTIONS),
    )
    .subquery("staff_change")
)


class _ReadOnlyBase(DeclarativeBase):
    """Not `app.db.Base`: a class on it maps a query, never a table."""


class StaffChange(_ReadOnlyBase):
    __table__ = _staff_changes

    id: Mapped[uuid.UUID]
    tenant_id: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime]
    actor_id: Mapped[uuid.UUID]
    entity_type: Mapped[str]
    entity_id: Mapped[uuid.UUID]
    action: Mapped[str]
    before: Mapped[dict[str, Any] | None]
    after: Mapped[dict[str, Any] | None]
    staff_name: Mapped[str]
    area: Mapped[StaffChangeArea]
    kind: Mapped[StaffChangeKind]
    stated_reason: Mapped[str | None]


_L = "staffChanges.columns."

STAFF_CHANGE_COLUMNS: Registry = (
    ColumnSpec("createdAt", StaffChange.created_at, "datetime", _L + "createdAt", default_visible=True),
    ColumnSpec("staffName", StaffChange.staff_name, "text", _L + "staffName", default_visible=True),
    ColumnSpec(
        "area", StaffChange.area, "enum", _L + "area", default_visible=True,
        enum=StaffChangeArea, enum_label_prefix="staffChanges.area",
    ),
    ColumnSpec(
        "kind", StaffChange.kind, "enum", _L + "kind", default_visible=True,
        enum=StaffChangeKind, enum_label_prefix="staffChanges.kind",
    ),
    ColumnSpec(
        "reason", StaffChange.stated_reason, "text", _L + "reason", default_visible=True,
        operators=OPERATORS_BY_TYPE["text"],
        operators_reason="every text condition, «Nur leere» included: a write that needed no reason has none",
    ),
)

# What the row holds beside the columns, with why it neither sorts nor filters (ADR-060).
STAFF_CHANGE_EXCLUDED_COLUMNS: dict[str, str] = {
    "id": "the row's identity",
    "tenant_id": "the scope: the one business in the path (rule 7)",
    "actor_id": "a user id; shown, sorted and filtered by the name, `staffName`",
    "entity_type": "a code; shown, sorted and filtered as the part of the Verwaltung, `area`",
    "entity_id": "an id; the row names the record by `subject`",
    "action": "a code; shown, sorted and filtered as `kind`",
    "before": "the values before, shown field by field in `changes`: a JSON document has no order",
    "after": "the values after, shown field by field in `changes`: a JSON document has no order",
}

DEFAULT_STAFF_CHANGE_SORT = (("createdAt", "desc"),)


def staff_change_scope(dealership_id: uuid.UUID) -> list[Any]:
    return [StaffChange.tenant_id == dealership_id]


def staff_change_grid_schema() -> GridSchemaRead:
    """The served schema, as `platform.public` hands it to the type generator."""

    return grid_schema(STAFF_CHANGE_COLUMNS)
