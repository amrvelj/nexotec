"""Resetting Nexotec's own test Betrieb (KAN-962 PR-7; ADR-310 as amended).

Anto's D1 = A (2026-12-05), the option as he chose it: «A reset deactivates the current «Claude
Testgarage AG» and its users, renames it «Claude Testgarage AG (archiviert, Datum)», and seeds a new
Betrieb with the same three sign-ins. Nothing is deleted, so the audit log and numbering rules stay
intact. Cost: staging collects one archived test Betrieb per reset, which platform lists hide.»

Only the seed (`scripts/seed_test_betrieb.py`) can seed a Betrieb: it runs at every staging deploy
and holds the test users' passwords, and no route writes without a person (KAN-345). So a reset is
two steps:

- `request_reset` - the test Betrieb's Geschäftsführer asks for it (`POST
  /v1/platform/test-dealership/reset`), as a session with no person present does at the end of its
  run: the manager of a trading Betrieb marked as Nexotec's test one, never in production. One open
  request per Betrieb; asking again answers the open one. The Betrieb works on as before until the
  next deploy, which the run starts itself through staging's deploy hook (Anto, 2026-12-15).
- `archive_test_dealership` - the seed, at its next run, archives the Betrieb whose request is
  open, then makes the new one: KAN-345's system path (no actor, a `system_reason`), the seed its
  one caller (`tests/architecture/test_test_dealership_archive_has_one_caller.py`). In one
  transaction: every user deactivated as at an offboarding (sessions, delegations and connected
  accounts end) and each address released («+archiviert-…» before the @, so the new Betrieb's users
  take the address again), every membership into the Betrieb ended, the Betrieb offboarded
  (`offboarded_at`; `retention_until`, so its archive is kept as every offboarded Betrieb's is), its
  legal name and its group's name with «(archiviert, dd.mm.yyyy)», its UID released, the fact
  `platform.dealership.offboarded` (Stock withdraws its listings, Integration disables its
  connections, as at any offboarding), the request stamped. The mark stays: an archived test
  Betrieb is still Nexotec's, and staff lists hide it by the mark
  (`organisation/services/dealer_dealerships.py::archived_test_dealerships_hidden`). Nothing is
  deleted, and nothing is copied to the new Betrieb: the seed makes it from nothing.
"""

import enum
import uuid
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.base import utcnow
from app.core.config import get_settings
from app.core.deployment_environment import DeploymentEnvironment, current_deployment_environment
from app.core.errors import ConflictError, ForbiddenError
from app.core.i18n import format_date_ch
from app.platform.administration.models.dealership_reset import TestDealershipReset
from app.platform.administration.services.offboarding import (
    deactivate_user,
    end_memberships_into,
    publish_offboarded,
    retention_until_for,
)
from app.platform.identity.models.user import User, UserStatus
from app.platform.organisation.models.dealership import DealerGroup, Dealership, DealershipStatus
from app.platform.organisation.services.dealership import list_group_dealerships
from app.platform.organisation.services.marked_test_dealership import is_active_test_dealership
from app.platform.reference.services.system_writes import system_write_reason

ENTITY_TYPE = "test_dealership_reset"
ARCHIVED_ACTION = "test_dealership_archived"
# An e-mail address's local part holds at most 64 characters (RFC 5321).
_LOCAL_PART_LENGTH = 64
_NAME_LENGTH = 200  # dealership.legal_name, dealer_group.name


class ResetVerdict(enum.StrEnum):
    ALLOWED = "allowed"
    NOT_PERMITTED = "not_permitted"  # not the manager of a trading test Betrieb
    NOT_IN_PRODUCTION = "not_in_production"


def may_request_reset(db: Session, *, dealership_id: uuid.UUID, is_dealer_manager: bool) -> ResetVerdict:
    """Who first, then where, as the delivery on demand answers (`identity/services/on_demand_delivery.py`)."""

    if not (is_dealer_manager and is_active_test_dealership(db, dealership_id)):
        return ResetVerdict.NOT_PERMITTED
    if current_deployment_environment() is DeploymentEnvironment.PRODUCTION:
        return ResetVerdict.NOT_IN_PRODUCTION
    return ResetVerdict.ALLOWED


def open_reset(db: Session, dealership_id: uuid.UUID) -> TestDealershipReset | None:
    return db.scalar(
        select(TestDealershipReset).where(
            TestDealershipReset.dealership_id == dealership_id, TestDealershipReset.archived_at.is_(None)
        )
    )


def request_reset(
    db: Session, *, dealership_id: uuid.UUID, user_id: uuid.UUID, is_dealer_manager: bool
) -> TestDealershipReset:
    """The open request of the caller's Betrieb, made now if there is none, audited with him as its
    actor. Refused (403) unless he manages a trading test Betrieb outside production. The caller
    commits."""

    # Under the Betrieb's lock, so the answer holds while the request is written: a second request
    # waits for the first and then finds it open, and one racing the seed's archive finds the Betrieb
    # no longer trading. Read afresh: the lock alone leaves a row the session holds as it was loaded.
    db.get(Dealership, dealership_id, with_for_update=True, populate_existing=True)
    verdict = may_request_reset(db, dealership_id=dealership_id, is_dealer_manager=is_dealer_manager)
    if verdict is ResetVerdict.NOT_PERMITTED:
        raise ForbiddenError(
            "Only the manager of Nexotec's own test business may reset it.",
            details={"reason": "test_dealership_reset_not_permitted"},
        )
    if verdict is ResetVerdict.NOT_IN_PRODUCTION:
        raise ForbiddenError(
            "Nexotec's test business is reset on staging only.",
            details={"reason": "test_dealership_reset_not_in_production"},
        )
    existing = open_reset(db, dealership_id)
    if existing is not None:
        return existing
    request = TestDealershipReset(dealership_id=dealership_id, requested_by=user_id, requested_at=utcnow())
    db.add(request)
    db.flush()
    record_audit_event(
        db,
        entity_type=ENTITY_TYPE,
        entity_id=request.id,
        tenant_id=dealership_id,
        action="create",
        actor_id=user_id,
        after={"requestedAt": request.requested_at.isoformat()},
    )
    return request


def _archived(name: str, label: str) -> str:
    return f"{name[: _NAME_LENGTH - len(label) - 1]} {label}"


def released_address(email: str, *, on: str, user_id: uuid.UUID) -> str:
    """The address with «+archiviert-<yyyymmdd>-<8 hex of the user's id>» before the @: unique, still
    an address, and the original free for the new Betrieb's user. The local part is cut so that it
    holds at most 64 characters."""

    local, _, domain = email.rpartition("@")
    suffix = f"+archiviert-{on}-{user_id.hex[-8:]}"
    return f"{local[: _LOCAL_PART_LENGTH - len(suffix)]}{suffix}@{domain}"


def archive_test_dealership(db: Session, *, dealership: Dealership, system_reason: str) -> TestDealershipReset:
    """The open reset of Nexotec's test Betrieb carried out (this module's docstring), as a system
    write that names `system_reason`. Refused (409) in production, for a Betrieb not marked as the test
    one, and with no open request. The caller commits; it then makes the new Betrieb."""

    reason = system_write_reason(None, system_reason)
    # Under the Betrieb's lock, read afresh: of two seed runs at once, the second finds the request
    # carried out (`no_reset_requested`) and archives nothing.
    locked = db.get(Dealership, dealership.id, with_for_update=True, populate_existing=True)
    assert locked is dealership, "the caller's business, read again under its lock"
    if current_deployment_environment() is DeploymentEnvironment.PRODUCTION:
        raise ConflictError(
            "Nexotec's test business is reset on staging only.",
            details={"reason": "test_dealership_reset_not_in_production"},
        )
    if not dealership.is_test_dealership:
        raise ConflictError(
            "Only Nexotec's own test business is reset.", details={"reason": "not_a_test_dealership"}
        )
    request = open_reset(db, dealership.id)
    if request is None:
        raise ConflictError("Nobody asked for a reset of this business.", details={"reason": "no_reset_requested"})

    now = utcnow()
    day = now.astimezone(ZoneInfo(get_settings().session_timezone)).date()
    label = f"(archiviert, {format_date_ch(day)})"
    users = db.scalars(select(User).where(User.tenant_id == dealership.id).order_by(User.id).with_for_update()).all()
    deactivated = 0
    for user in users:
        if user.status != UserStatus.DEACTIVATED:
            deactivate_user(db, user, actor_id=None, now=now)
            deactivated += 1
        released = released_address(user.email, on=day.strftime("%Y%m%d"), user_id=user.id)
        record_audit_event(
            db,
            entity_type="user",
            entity_id=user.id,
            tenant_id=user.tenant_id,
            action="update",
            actor_id=None,
            before={"email": user.email},
            after={"email": released},
            reason=reason,
        )
        user.email = released
        user.updated_by = None
        user.version += 1
    ended = end_memberships_into(db, dealership_id=dealership.id, actor_id=None, now=now)

    group = db.get(DealerGroup, dealership.dealer_group_id, with_for_update=True)
    assert group is not None, "a business always names its group"
    before = {
        "status": dealership.status.value,
        "legalName": dealership.legal_name,
        "uid": dealership.uid,
        "groupName": group.name,
    }
    dealership.legal_name = _archived(dealership.legal_name, label)
    dealership.uid = None
    dealership.status = DealershipStatus.OFFBOARDED
    dealership.offboarded_at = now
    dealership.retention_until = retention_until_for(now)
    dealership.updated_by = None
    dealership.version += 1
    # The seed makes each test Betrieb in a group of its own; a group that holds another Betrieb keeps its name.
    if [row.id for row in list_group_dealerships(db, dealer_group_id=group.id)] == [dealership.id]:
        group.name = _archived(group.name, label)
        group.updated_by = None
        group.version += 1
    record_audit_event(
        db,
        entity_type="dealership",
        entity_id=dealership.id,
        tenant_id=dealership.id,
        action=ARCHIVED_ACTION,
        actor_id=None,
        before=before,
        after={
            "status": DealershipStatus.OFFBOARDED.value,
            "legalName": dealership.legal_name,
            "uid": None,
            "groupName": group.name,
            "offboardedAt": now.isoformat(),
            "retentionUntil": dealership.retention_until.isoformat(),
            "resetId": str(request.id),
            "requestedBy": str(request.requested_by),
            "usersDeactivated": deactivated,
            "membershipsEnded": ended,
        },
        reason=reason,
    )
    publish_offboarded(db, dealership=dealership, offboarded_at=now)
    request.archived_at = now
    db.flush()
    return request
