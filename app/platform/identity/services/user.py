"""User service layer: create/read/update within a Dealership tenant, plus the
audit-logging and lifecycle rules the spec calls out (role/status changes,
especially `terminated`, are audit-logged for access-deprovisioning
accountability).
"""

import datetime as dt
import uuid
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.auth import AccessRole
from app.core.base import utcnow
from app.core.errors import BadRequestError, ConflictError, ForbiddenError, UnprocessableEntityError
from app.core.uuid7 import uuid7
from app.platform.identity.models.auth_event import AuthEventKind
from app.platform.identity.models.credential import Credential
from app.platform.identity.models.dealership_membership import DealershipMembership
from app.platform.identity.models.user import EmploymentStatus, User, UserStatus
from app.platform.identity.schemas.user import UserCreate, UserUpdate
from app.platform.identity.services import auth_events, auth_sessions, connected_account, user_location
from app.platform.identity.services.user_common import (
    _ACTIVE_USER_STATUSES,
    _TERMINAL_USER_STATUSES,
    membership_is_active,
)
from app.platform.identity.services.user_reads import list_membership_dealership_ids
from app.platform.organisation.services.dealer_dealerships import is_platform_dealership
from app.platform.reference.services.system_writes import system_write_reason

# access_roles/is_dealer_manager are audited alongside role/status even
# though the spec text only says "role and status" — they gate
# authorization, which is exactly the "auth deprovisioning" concern the
# spec cites as the reason to audit in the first place. Flagged as an
# added-safety interpretation in the PR.
_AUDITED_FIELDS = {
    "role",
    "access_roles",
    "is_dealer_manager",
    "status",
    "employment_status",
    # KAN-200: who the user reports to and when their access starts and
    # ends are administrative facts a manager will ask about afterwards.
    "line_manager_user_id",
    "valid_from",
    "valid_to",
}
# KAN-914 (criterion 21): what a Nexotec employee changes on a Betrieb's user is
# recorded whole, so the Betriebs-Admin reads it in «Änderungen durch Nexotec».
# These are named as changed, without their values: contact details (KAN-201's
# rule, `me.py`; the sign-in address keeps both values in the sign-in log).
_NAMED_WITHOUT_VALUES = {"email", "phone", "direct_dial"}
# The one PATCH a deactivated user accepts: reactivation (with, when the
# employment ended with them, its return in the same request).
# KAN-200: a reactivation may bring the employment back and set a new validity
# window — an expired user would otherwise be deactivated again that night.
_REACTIVATION_FIELDS = {"status", "employment_status", "valid_from", "valid_to"}


def assert_user_is_not_deactivated(user: User) -> None:
    """Nothing is granted to a deactivated user and no flag of theirs changes
    (until a reactivation): a membership grant and every
    manager-flag change — the dedicated endpoints and PATCH alike — refuse
    with 409, like a status change on such a row. Ending a deactivated
    user's membership stays possible: cutting access is the safe direction."""

    if user.status in _TERMINAL_USER_STATUSES:
        raise ConflictError(
            f"User status '{user.status.value}' — reactivate the user first (status: active) to change their access.",
            details={"currentStatus": user.status.value},
        )


def assert_may_touch(*, user: User, actor_roles: frozenset[AccessRole]) -> None:
    """KAN-97 for the sibling services: a dealer manager never touches a
    user who holds platform_admin (403)."""

    _assert_may_update(user=user, changes={}, actor_roles=actor_roles)


def assert_not_last_manager(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    excluding_user_id: uuid.UUID,
    message: str | None = None,
    reason: str = "last_manager",
) -> None:
    _assert_not_last_manager(
        db, dealership_id=dealership_id, excluding_user_id=excluding_user_id, message=message, reason=reason
    )


def _plain(value: Any) -> Any:
    """A value as the audit row stores it: an enum's value, an id or a day as
    text (JSON), anything else as it is."""

    if hasattr(value, "value"):
        return value.value
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, dt.date):
        return value.isoformat()
    return value


def _role_values(roles) -> list[str]:
    """AccessRole members (or already-plain strings) -> a stable-sorted
    list of their string values. Sorted so two requests for the same role
    set never register as a "change" just because the client sent them in
    a different order (access_roles is a set, stored as JSON — SQL list
    equality would otherwise be order-sensitive where the domain isn't).
    """

    return sorted(_plain(role) for role in roles)


def _assert_not_last_manager(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    excluding_user_id: uuid.UUID,
    message: str | None = None,
    reason: str = "last_manager",
) -> None:
    """Roles & Permissions enforcement rule 7 / RP-1 (Dealer Administration
    FR-A-13): a dealership must always have at least one active manager.
    Checked against every OTHER active manager of the dealership — a user
    who is themselves the last one can't demote or deactivate themselves
    out of existence, nor can another manager do it to them. A dealership's
    managers are its home users holding User.is_dealer_manager plus anyone
    whose membership of it holds the flag (KAN-98, D-A-01).
    """

    other_home_manager = db.scalar(
        select(User.id)
        .where(
            User.tenant_id == dealership_id,
            User.id != excluding_user_id,
            User.is_dealer_manager.is_(True),
            User.status.in_(_ACTIVE_USER_STATUSES),
        )
        .limit(1)
    )
    other_manager_by_membership = db.scalar(
        select(User.id)
        .join(DealershipMembership, DealershipMembership.user_id == User.id)
        .where(
            DealershipMembership.dealership_id == dealership_id,
            DealershipMembership.is_dealer_manager.is_(True),
            membership_is_active(),
            User.id != excluding_user_id,
            User.status.in_(_ACTIVE_USER_STATUSES),
        )
        .limit(1)
    )
    if other_home_manager is None and other_manager_by_membership is None:
        raise BadRequestError(
            message
            or "This dealership must always have at least one active manager — "
            "cannot remove or deactivate its last one.",
            details={"reason": reason},  # the SPA's key; never the sister Betrieb's id (KAN-98)
        )


def is_dealer_manager_in(db: Session, *, user: User, dealership_id: uuid.UUID) -> bool:
    """The user's manager flag in one dealership (KAN-98, D-A-01: held per
    dealership). The home dealership reads User.is_dealer_manager; any
    other dealership reads that membership's own flag, and no membership
    means no flag. Never the home flag carried into a sister dealership.
    """

    if dealership_id == user.tenant_id:
        return user.is_dealer_manager
    flag = db.scalar(
        select(DealershipMembership.is_dealer_manager).where(
            DealershipMembership.user_id == user.id,
            DealershipMembership.dealership_id == dealership_id,
            membership_is_active(),
        )
    )
    return bool(flag)


def _assert_may_create_with_roles(*, roles: list[AccessRole], actor_roles: frozenset[AccessRole]) -> None:
    """KAN-97 (Dealer Administration: "`platform_admin` is Nexotec staff
    only ... no dealer user can obtain it"): a dealer manager passes
    require_write("dealership_users"), so this service — not the route — is
    what stops them minting a platform_admin. 403, not 422: the body is
    valid; who sent it is not allowed to.
    """

    if AccessRole.PLATFORM_ADMIN in actor_roles:
        return
    if AccessRole.PLATFORM_ADMIN.value in _role_values(roles):
        raise ForbiddenError("Only platform staff can grant the platform_admin role.")


def _assert_credential_channel_rules(*, user: User, changes: dict[str, Any], actor_roles: frozenset[AccessRole]) -> None:
    """KAN-196 (D-A-16): the status `invited` is where an account starts,
    never where it returns to — otherwise a manager could re-open the
    onboarding path (re-invite) on an active colleague. And the e-mail
    address is the sign-in and recovery channel: while the user is
    `invited` the manager corrects it (onboarding); once the account is
    active, changing it is account recovery — a platform_admin's alone, at
    the recovery door (KAN-202), never through this PATCH."""

    if changes.get("status") == UserStatus.INVITED and user.status != UserStatus.INVITED:
        raise ConflictError(
            "An account is invited once, when it is created; it cannot return to 'invited'.",
            details={"currentStatus": user.status.value},
        )
    if (
        isinstance(changes.get("email"), str)
        and changes["email"] != user.email
        and user.status != UserStatus.INVITED
    ):
        # KAN-202 (Anto, 2026-10-22): platform staff too — the change is
        # recovery, with a stated reason, at
        # `POST /v1/platform/users/{id}/recovery/change-email`.
        raise ForbiddenError(
            "Changing an active user's e-mail address is account recovery, which platform staff handle.",
            details={"recovery": "change-email"},
        )


def _assert_may_update(*, user: User, changes: dict[str, Any], actor_roles: frozenset[AccessRole]) -> None:
    """KAN-97: a non-platform_admin may neither grant platform_admin nor
    touch a user who already holds it — any field, not only the roles:
    rewriting a staff account's email or auth_identity_id is an account
    takeover, and deactivating it locks Nexotec staff out (Anto,
    2026-10-04, option 1).
    """

    if AccessRole.PLATFORM_ADMIN in actor_roles:
        return
    if AccessRole.PLATFORM_ADMIN.value in user.access_roles:
        raise ForbiddenError("Only platform staff can change a user who holds the platform_admin role.")
    if changes.get("access_roles") is not None:
        _assert_may_create_with_roles(roles=changes["access_roles"], actor_roles=actor_roles)


def _assert_platform_admin_homed_in_platform_tenant(
    db: Session, *, dealership_id: uuid.UUID, roles: list[str], held: list[str] | None = None
) -> None:
    """KAN-221 PR-1 (Q2 A, Anto 2026-11-14): Nexotec staff are homed in the
    platform tenant, never in a dealer's Betrieb, and the platform tenant
    homes nobody else. So `platform_admin` is granted only to a user homed
    there, and a user homed there always holds it — 422 either way, the body
    is wrong for this home. `held` is the user's current roles on an update:
    a staff member still homed in a Betrieb from before (the KAN-199 report)
    keeps the role until moved (`scripts/move_platform_admins_to_platform_tenant.py`),
    only a new grant is refused."""

    platform_home = is_platform_dealership(db, dealership_id)
    wants = AccessRole.PLATFORM_ADMIN.value in roles
    holds = held is not None and AccessRole.PLATFORM_ADMIN.value in held
    if wants and not holds and not platform_home:
        raise UnprocessableEntityError(
            "platform_admin is held only by Nexotec staff homed in the platform tenant — create the account there.",
            details={"reason": "platform_admin_outside_platform_tenant"},
        )
    if platform_home and not wants:
        raise UnprocessableEntityError(
            "The Nexotec platform tenant homes platform staff only — every user there holds platform_admin.",
            details={"reason": "platform_tenant_holds_staff_only"},
        )


def _assert_platform_admin_holds_no_membership(db: Session, *, user: User, changes: dict[str, Any]) -> None:
    """KAN-199: platform_admin is Nexotec staff, never a member of a
    dealership beyond the row that homes it today (KAN-97's open debt). A
    user who holds an active sister-Betrieb membership cannot be given the
    role — 422, the body is wrong for this user — and the membership service
    refuses the mirror case."""

    roles = changes.get("access_roles")
    if roles is None or AccessRole.PLATFORM_ADMIN.value not in _role_values(roles):
        return
    if list_membership_dealership_ids(db, user_id=user.id):
        raise UnprocessableEntityError(
            "platform_admin is never a member of a dealership — end this user's memberships first."
        )


def create_user(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    data: UserCreate,
    actor_id: uuid.UUID | None,
    actor_roles: frozenset[AccessRole],
    commit: bool = True,
    system_reason: str | None = None,
) -> User:
    """With `commit=False` the user is flushed, not committed: the create
    route issues the invitation on the same session and commits once, so
    the user and the invitation exist together or not at all (FR-A-09).

    `actor_id=None` with a `system_reason` is the system path for seeds and
    scripts only (KAN-345, `reference.services.system_writes.system_write_reason`)."""

    audit_reason = system_write_reason(actor_id, system_reason)
    _assert_may_create_with_roles(roles=data.access_roles, actor_roles=actor_roles)
    _assert_platform_admin_homed_in_platform_tenant(
        db, dealership_id=dealership_id, roles=_role_values(data.access_roles)
    )
    user_id = uuid7()
    user = User(
        id=user_id,
        tenant_id=dealership_id,
        first_name=data.first_name,
        last_name=data.last_name,
        # KAN-196: stored lower-cased — the login resolves the address
        # case-insensitively, and the unique index must not admit a second
        # spelling of one mailbox.
        email=data.email.lower(),
        phone=data.phone,
        role=data.role,
        access_roles=_role_values(data.access_roles),
        is_dealer_manager=data.is_dealer_manager,
        employment_status=data.employment_status,
        # KAN-196: a local-password user is resolved by e-mail; the subject
        # column stays unique and non-null for the federation seam (D-A-11).
        auth_identity_id=data.auth_identity_id or f"local:{user_id}",
        # KAN-200 (Users → Fields): every one optional.
        direct_dial=data.direct_dial,
        employee_number=data.employee_number,
        department=data.department,
        line_manager_user_id=data.line_manager_user_id,
        sales_advisor_code=data.sales_advisor_code,
        commission_relevant=data.commission_relevant,
        valid_from=data.valid_from,
        valid_to=data.valid_to,
        created_by=actor_id,
        updated_by=actor_id,
    )
    _assert_line_manager(db, user=user, changes={"line_manager_user_id": data.line_manager_user_id})
    db.add(user)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError(
            "A user with this email address already exists.",
            details={"reason": "user_email_taken", "field": "email", "email": data.email},
        ) from exc
    user_location.set_locations(
        db,
        user=user,
        primary_location_id=data.primary_location_id,
        additional_location_ids=data.additional_location_ids,
    )

    record_audit_event(
        db,
        entity_type="user",
        entity_id=user.id,
        tenant_id=dealership_id,
        action="create",
        actor_id=actor_id,
        reason=audit_reason,
        after={
            "role": _plain(user.role),
            "access_roles": user.access_roles,
            "is_dealer_manager": user.is_dealer_manager,
            "status": _plain(user.status),
            "employment_status": _plain(user.employment_status),
        },
    )
    if not commit:
        db.flush()
        return user
    db.commit()
    db.refresh(user)
    return user


def end_sessions(db: Session, *, user: User, reason: str, actor_id: uuid.UUID | None) -> int:
    """KAN-196: ends every live session of the user and records it — a
    status change, a change of roles, flag or membership, platform staff's
    MFA reset. Returns how many ended."""

    ended = auth_sessions.revoke_all_for_user(db, user_id=user.id, reason=reason)
    if ended:
        auth_events.record(
            db,
            AuthEventKind.SESSION_REVOKED,
            user_id=user.id,
            dealership_id=user.tenant_id,
            actor_id=actor_id,
            details={"count": ended, "reason": reason},
        )
    return ended


def update_user(
    db: Session,
    *,
    user: User,
    data: UserUpdate,
    actor_id: uuid.UUID | None,
    actor_roles: frozenset[AccessRole],
    on_email_change: Callable[[User, str], None] | None = None,
    reason: str | None = None,
    allow_deactivation: bool = False,
) -> User:
    """`on_email_change(user, old_email)` runs inside this transaction when
    the address changes (KAN-196: the route hands in `identity.email_changed`,
    so the new address, the ended tokens and sessions and the notice to the
    old address commit together, or not at all).

    KAN-200: `status: deactivated` is refused here (409) unless
    `allow_deactivation` — deactivation goes through `deactivate_user`,
    which carries the reassignment step (FR-A-37); `reason` lands on the
    audit row and, for a deactivation, on the user. A deactivated user
    accepts one PATCH: reactivation (`status: active`), alone or with the
    employment status that returns with them."""

    changes = data.model_dump(exclude_unset=True)
    if isinstance(changes.get("email"), str):
        changes["email"] = changes["email"].lower()
    _assert_may_update(user=user, changes=changes, actor_roles=actor_roles)
    _assert_platform_admin_holds_no_membership(db, user=user, changes=changes)
    if changes.get("access_roles") is not None:
        _assert_platform_admin_homed_in_platform_tenant(
            db,
            dealership_id=user.tenant_id,
            roles=_role_values(changes["access_roles"]),
            held=list(user.access_roles or []),
        )
    _assert_credential_channel_rules(user=user, changes=changes, actor_roles=actor_roles)
    _assert_line_manager(db, user=user, changes=changes)
    old_email = user.email

    # Terminating employment revokes access — spec: "access is revoked, not
    # the record deleted" — and since KAN-200 revoking access is the
    # deactivation step (FR-A-37), so a PATCH that would deactivate, by
    # status or by a termination, is sent there instead (409).
    if changes.get("employment_status") == EmploymentStatus.TERMINATED and user.status != UserStatus.DEACTIVATED:
        # Whatever status the body carries beside it: a termination that keeps
        # the user active or suspended would skip the reassignment step.
        changes["status"] = UserStatus.DEACTIVATED
    if (
        changes.get("status") == UserStatus.DEACTIVATED
        and user.status != UserStatus.DEACTIVATED
        and not allow_deactivation
    ):
        raise ConflictError(
            "Deactivating a user goes through the deactivation step, which reassigns what they still own.",
            details={"reason": "use_deactivate_endpoint"},
        )
    if user.status in _TERMINAL_USER_STATUSES:
        reactivating = changes.get("status") == UserStatus.ACTIVE
        if not reactivating or set(changes) - _REACTIVATION_FIELDS:
            raise ConflictError(
                f"User status '{user.status.value}' — reactivate the user first (status: active).",
                details={"currentStatus": user.status.value},
            )
        if (
            user.employment_status == EmploymentStatus.TERMINATED
            and changes.get("employment_status", user.employment_status) == EmploymentStatus.TERMINATED
        ):
            raise UnprocessableEntityError(
                "A terminated employment cannot be reactivated as terminated — send employmentStatus with the status.",
                details={"currentEmploymentStatus": user.employment_status.value},
            )

    # The lifecycle (Users → Lifecycle): `Invited → Active` happens only by
    # accepting the invitation (the person sets their own password, FR-AU-10)
    # and only an active user can be suspended — a PATCH cannot skip a step.
    if changes.get("status") == UserStatus.ACTIVE and user.status == UserStatus.INVITED:
        raise ConflictError(
            "An invited user becomes active by accepting the invitation — resend it instead.",
            details={"reason": "accept_invitation_required", "currentStatus": user.status.value},
        )
    if changes.get("status") == UserStatus.SUSPENDED and user.status != UserStatus.ACTIVE:
        raise ConflictError(
            "Only an active user can be suspended.",
            details={"reason": "not_active", "currentStatus": user.status.value},
        )
    # Reactivating a user who never accepted their invitation (deactivated
    # while `invited`, or whose credential a staff reset removed) makes them
    # `invited` again, not `active`: nobody holds a password for them, and
    # the manager re-sends the invitation from the row menu.
    if (
        changes.get("status") == UserStatus.ACTIVE
        and user.status == UserStatus.DEACTIVATED
        and not _has_credential(db, user)
    ):
        changes["status"] = UserStatus.INVITED
    # The validity window as it will be after this write (the schema checks
    # a body that carries both dates; a PATCH may carry one).
    resulting_from = changes.get("valid_from", user.valid_from)
    resulting_to = changes.get("valid_to", user.valid_to)
    if resulting_from is not None and resulting_to is not None and resulting_from > resulting_to:
        raise UnprocessableEntityError(
            "validTo must not be before validFrom.",
            details={"validFrom": resulting_from.isoformat(), "validTo": resulting_to.isoformat()},
        )

    # Roles & Permissions rule 7 / RP-1: a dealership must always have at
    # least one active manager. Checked against the FINAL resulting state
    # (after the termination auto-transition above), not just the raw
    # request body, so demoting a manager via employment_status alone can't
    # slip past this the way it could slip past a check on `changes` only.
    resulting_is_manager = changes.get("is_dealer_manager", user.is_dealer_manager)
    resulting_status = changes.get("status", user.status)
    if resulting_is_manager != user.is_dealer_manager and resulting_status in _TERMINAL_USER_STATUSES:
        # KAN-199: the flag never changes on a deactivated row — the row as
        # it will be after this write, like the last-manager check below —
        # same answer as the dedicated manager-flag endpoints.
        raise ConflictError(
            f"User status '{resulting_status.value}' — the manager flag of a deactivated user does not change; reactivate first.",
            details={"currentStatus": user.status.value},
        )
    was_active_manager = user.is_dealer_manager and user.status in _ACTIVE_USER_STATUSES
    will_be_active_manager = resulting_is_manager and resulting_status in _ACTIVE_USER_STATUSES
    if was_active_manager and not will_be_active_manager:
        _assert_not_last_manager(db, dealership_id=user.tenant_id, excluding_user_id=user.id)
    # The same rule for every sister dealership whose membership holds the
    # flag (KAN-98): deactivating the user takes them out of those too.
    if user.status in _ACTIVE_USER_STATUSES and resulting_status not in _ACTIVE_USER_STATUSES:
        for managed_dealership_id in db.scalars(
            select(DealershipMembership.dealership_id).where(
                DealershipMembership.user_id == user.id,
                DealershipMembership.is_dealer_manager.is_(True),
                membership_is_active(),
            )
        ).all():
            # No dealership id in the error: the caller administers the
            # user's home dealership and need not learn the sister's.
            _assert_not_last_manager(
                db,
                dealership_id=managed_dealership_id,
                excluding_user_id=user.id,
                message="This user is the last active manager of another dealership they are a member of — "
                "cannot suspend or deactivate them until that dealership has another manager.",
                reason="last_manager_elsewhere",
            )

    before: dict[str, Any] = {}
    after: dict[str, Any] = {}

    # KAN-200: the sites are child rows, replaced as a set in this transaction.
    primary_location_id = changes.pop("primary_location_id", user_location.UNSET)
    additional_location_ids = changes.pop("additional_location_ids", user_location.UNSET)

    by_staff = AccessRole.PLATFORM_ADMIN in actor_roles
    named: list[str] = []
    for field, value in changes.items():
        if field == "access_roles":
            value = _role_values(value)
        current = getattr(user, field)
        if current == value:
            continue
        if by_staff and field in _NAMED_WITHOUT_VALUES:
            named.append(field)
        elif by_staff or field in _AUDITED_FIELDS:
            before[field] = _plain(current)
            after[field] = _plain(value)
        setattr(user, field, value)
    if named:
        after["changed"] = sorted(named)
    if user.email != old_email:
        # KAN-1830: a taken address is a 409 here, before any later flush (the audit row's, a query's
        # autoflush) sends it to the database unguarded and the unique index's refusal becomes a 500.
        try:
            db.flush()
        except IntegrityError as exc:
            db.rollback()
            raise ConflictError(
                "A user with this email address already exists.",
                details={"reason": "user_email_taken", "field": "email", "email": changes.get("email")},
            ) from exc

    if after.get("status") == UserStatus.DEACTIVATED.value:
        user.deactivated_at = utcnow()
        user.deactivation_reason = reason
    elif before.get("status") == UserStatus.DEACTIVATED.value:
        user.deactivated_at = None
        user.deactivation_reason = None

    locations_changed = False
    if primary_location_id is not user_location.UNSET or additional_location_ids is not user_location.UNSET:
        current_primary, current_additional = user_location.locations_of(db, user_ids=[user.id])[user.id]
        locations_changed = user_location.set_locations(
            db,
            user=user,
            primary_location_id=(
                current_primary if primary_location_id is user_location.UNSET else primary_location_id
            ),
            additional_location_ids=(
                current_additional if additional_location_ids is user_location.UNSET else additional_location_ids
            ),
        )

    user.updated_by = actor_id
    user.version += 1

    if before or after:
        record_audit_event(
            db,
            entity_type="user",
            entity_id=user.id,
            tenant_id=user.tenant_id,
            action="update",
            actor_id=actor_id,
            before=before or None,
            after=after or None,
            reason=reason,
        )
    if locations_changed:
        # The resulting set, read back — never the fields the PATCH happened to
        # send (a PATCH of the additional sites alone keeps the primary).
        resulting_primary, resulting_additional = user_location.locations_of(db, user_ids=[user.id])[user.id]
        record_audit_event(
            db,
            entity_type="user",
            entity_id=user.id,
            tenant_id=user.tenant_id,
            action="locations_set",
            actor_id=actor_id,
            after={
                "primary_location_id": str(resulting_primary) if resulting_primary is not None else None,
                "additional_location_ids": [str(lid) for lid in resulting_additional],
            },
        )
    if "is_dealer_manager" in after:
        # KAN-199: the manager flag is the privilege-escalation path of the
        # product; its grant or removal is its own audit row naming the
        # granter, the same action the dedicated manager-flag endpoint writes.
        record_manager_flag_event(
            db,
            user=user,
            dealership_id=user.tenant_id,
            before=before["is_dealer_manager"],
            after=after["is_dealer_manager"],
            actor_id=actor_id,
        )
    if user.email != old_email and on_email_change is not None:
        try:
            db.flush()  # a taken address fails here, as a 409 — not inside the consequences
        except IntegrityError as exc:
            db.rollback()
            raise ConflictError(
                "A user with this email address already exists.",
                details={"reason": "user_email_taken", "field": "email", "email": changes.get("email")},
            ) from exc
        on_email_change(user, old_email)
    if "status" in after and user.status == UserStatus.DEACTIVATED:
        # FR-AU-24 (KAN-201): deactivating a user revokes every connected
        # account — a leaver's mailbox grant must not outlive the access. Each
        # revoke's event, committed with the status, asks the provider (KAN-412).
        connected_account.revoke_all(
            db, user=user, actor_id=actor_id, reason=connected_account.REASON_DEACTIVATED
        )
    if "status" in after and user.status in (UserStatus.DEACTIVATED, UserStatus.SUSPENDED):
        # FR-AU-17 (KAN-196): a user who may no longer hold a session loses
        # every live one now, not when the cookie expires.
        end_sessions(db, user=user, reason=str(_plain(user.status)), actor_id=actor_id)
    elif "access_roles" in after or "is_dealer_manager" in after:
        # The roles and the manager flag are claims baked into the token for
        # the session's whole day (KAN-196): a change ends the sessions, so
        # the next sign-in carries the new set — the KAN-198 precedent for
        # entitlements.
        end_sessions(db, user=user, reason="access_changed", actor_id=actor_id)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError(
            "A user with this email address already exists.",
            details={"reason": "user_email_taken", "field": "email", "email": changes.get("email")},
        ) from exc
    db.refresh(user)
    return user


def record_manager_flag_event(
    db: Session,
    *,
    user: User,
    dealership_id: uuid.UUID,
    before: bool,
    after: bool,
    actor_id: uuid.UUID | None,
) -> None:
    """One `manager_flag_set` audit row per flag change (KAN-199, matrix row
    "Granting is_dealer_manager"): the user entity, the dealership the flag
    is held in, before/after and the granter as actor."""

    record_audit_event(
        db,
        entity_type="user",
        entity_id=user.id,
        tenant_id=dealership_id,
        action="manager_flag_set",
        actor_id=actor_id,
        before={"dealership_id": str(dealership_id), "is_dealer_manager": before},
        after={"dealership_id": str(dealership_id), "is_dealer_manager": after},
    )


def _assert_line_manager(db: Session, *, user: User, changes: dict[str, Any]) -> None:
    """KAN-200: the line manager is another user of the same dealership —
    never the user themselves, never another Betrieb's (422; a 404 would
    confirm the id exists elsewhere)."""

    line_manager_id = changes.get("line_manager_user_id")
    if line_manager_id is None:
        return
    if line_manager_id == user.id:
        raise UnprocessableEntityError("A user cannot be their own line manager.")
    exists = db.scalar(select(User.id).where(User.id == line_manager_id, User.tenant_id == user.tenant_id))
    if exists is None:
        raise UnprocessableEntityError(
            "lineManagerUserId is not a user of this dealership.", details={"lineManagerUserId": str(line_manager_id)}
        )


def _has_credential(db: Session, user: User) -> bool:
    return db.scalar(select(Credential.id).where(Credential.user_id == user.id)) is not None


def list_users_deactivated_for(db: Session, *, reason: str, since: dt.datetime) -> list[User]:
    """Users the automatic expiry (FR-A-12) deactivated since `since` — the
    nightly job's retry window for a hand-over that failed after the status
    change; reconciliation reports the long tail (rule 10)."""

    return list(
        db.scalars(
            select(User)
            .where(
                User.status == UserStatus.DEACTIVATED,
                User.deactivation_reason == reason,
                User.deactivated_at.is_not(None),
                User.deactivated_at >= since,
            )
            .order_by(User.id)
        ).all()
    )


_EXPIRY_STATUSES = (UserStatus.INVITED, UserStatus.ACTIVE, UserStatus.SUSPENDED)


def is_due_for_expiry(user: User, *, today: dt.date) -> bool:
    """`list_users_due_for_expiry`'s predicate for one row, as the nightly
    job re-judges it under the user-row lock."""

    return user.valid_to is not None and user.valid_to < today and user.status in _EXPIRY_STATUSES


def list_users_due_for_expiry(db: Session, *, today: dt.date) -> list[User]:
    """FR-A-12: users whose `valid_to` has passed and who still hold access
    (invited, active or suspended) — the nightly job deactivates them."""

    return list(
        db.scalars(
            select(User)
            .where(
                User.valid_to.is_not(None),
                User.valid_to < today,
                User.status.in_(_EXPIRY_STATUSES),
            )
            .order_by(User.tenant_id, User.id)
        ).all()
    )
