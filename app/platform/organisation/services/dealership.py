"""Dealership service layer: create/read/update + the audit-logging and
lifecycle rules the spec calls out (legal identity — legal name, UID, VAT
number, VAT liability — and status changes are audit-logged, the permission
matrix's "Dealership legal identity" row; `offboarded` is a terminal status).
"""

import datetime as dt
import uuid
from collections.abc import Collection
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.errors import BadRequestError, ConflictError, NotFoundError, UnprocessableEntityError
from app.core.i18n import SwissLanguage
from app.core.pagination import PageParams, build_page, paginate_query
from app.platform.organisation.models.dealership import (
    LEGAL_IDENTITY_FIELDS,
    STAFF_REASON_FIELDS,
    DealerGroup,
    Dealership,
    DealershipStatus,
)
from app.platform.organisation.schemas.dealership import (
    DealershipAddress,
    DealershipCreate,
    DealershipOverrideAddress,
    DealershipUpdate,
)
from app.platform.organisation.services.dealer_dealerships import (
    archived_test_dealerships_hidden,
    assert_dealer_dealership,
    dealer_dealerships_only,
    refuse_platform_dealer_group,
)
from app.platform.organisation.services.dealership_facts import publish_dealership_changes
from app.platform.organisation.services.decimal_places import decimal_places
from app.platform.organisation.services.staff_reason import stated_reason
from app.platform.reference.services.reference_data import get_active_reference_value_codes
from app.platform.reference.services.system_writes import system_write_reason
from app.platform.reference_data_seed import ASSOCIATION_MEMBERSHIP_LIST_CODE, LEGAL_FORM_LIST_CODE

# KAN-203 (enforcement rule 7: every administrative write with before and
# after): every changed column is audited, the address blocks as a whole.
# The UID is public (D-A-22), so nothing is redacted. Before KAN-203 only the
# legal identity and the status were.
_NOT_STORED = {"confirmation", "audit_note"}
_TERMINAL_DEALERSHIP_STATUSES = {DealershipStatus.OFFBOARDED}
# KAN-712: the one status change the PATCH still makes — platform staff
# suspending a Betrieb and lifting the suspension (Platform Administration:
# "create, suspend"). Activation (D-A-21, KAN-214) and offboarding (FR-A-45,
# KAN-218's `POST /v1/platform/dealerships/{id}/offboard`) are procedures of
# their own; a PATCH never makes them optional.
_STAFF_STATUS_TRANSITIONS = {
    (DealershipStatus.ACTIVE, DealershipStatus.SUSPENDED),
    (DealershipStatus.SUSPENDED, DealershipStatus.ACTIVE),
}
_ADDRESS_FIELDS = ("street", "house_number", "postal_code", "locality", "canton", "country")
_ADDRESS_BLOCKS = ("address", "correspondence_address", "billing_address")


def _plain(value: Any) -> Any:
    """A JSON-safe copy of a column value for the audit row: enum members as
    their value, Decimals and dates as strings (KAN-203 audits every field)."""

    if hasattr(value, "value"):
        return value.value
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dt.date | dt.datetime):
        return value.isoformat()
    return value


def _apply_address(
    dealership: Dealership, prefix: str, address: DealershipAddress | DealershipOverrideAddress | None
) -> None:
    """Write one address block's six columns, or clear all six (D-A-25: an
    override is whole or absent). The registered seat (`address`) is never
    cleared — its schema field is not nullable."""

    for field in _ADDRESS_FIELDS:
        setattr(dealership, f"{prefix}_{field}", getattr(address, field) if address is not None else None)


def _assert_reference_codes(db: Session, *, list_code: str, label: str, codes: list[str]) -> None:
    """KAN-203: `legalForm` and `associationMemberships` hold codes of the
    platform-seeded lists; an unknown or retired code is a 422, a missing
    list a deployment fault (the country rule, KAN-32)."""

    if not codes:
        return
    valid = get_active_reference_value_codes(db, list_code)
    if valid is None:
        raise RuntimeError(
            f"The '{list_code}' reference list is not seeded. Run `alembic upgrade heads` "
            "(migration e1f7a3c9b2d4) on this deployment."
        )
    unknown = [code for code in codes if code not in valid]
    if unknown:
        raise UnprocessableEntityError(
            f"{label}: {', '.join(repr(c) for c in unknown)} is not an active value of the '{list_code}' list.",
            details={"reason": "unknown_reference_code", "field": label, "codes": unknown},
        )


def _uid_conflict(uid: str | None) -> ConflictError:
    return ConflictError("A dealership with this UID already exists.", details={"uid": uid})


def _assert_vat_number_matches_uid(uid: str | None, vat_number: str | None) -> None:
    """The VAT number is the UID with the MWST / TVA / IVA suffix (D-A-22): a
    VAT number naming another UID is a typo, refused as 422 before it reaches
    a document."""

    if uid is not None and vat_number is not None and vat_number[:15] != uid:
        raise UnprocessableEntityError(
            "vatNumber must be this dealership's own UID followed by MWST, TVA or IVA.",
            details={"uid": uid, "vatNumber": vat_number},
        )


def get_dealer_group_or_404(db: Session, dealer_group_id: uuid.UUID) -> DealerGroup:
    group = db.get(DealerGroup, dealer_group_id)
    if group is None:
        raise NotFoundError(f"DealerGroup {dealer_group_id} was not found.")
    return group


def enable_group_read(
    db: Session, *, dealer_group: DealerGroup, actor_id: uuid.UUID, legal_basis_recorded: bool
) -> DealerGroup:
    """ADR-030 (2): platform_admin may flip this ONLY once at least one
    legal_basis row has ever been recorded for the group. This is a
    fail-fast admin UX check, not the actual security boundary — the
    group-read helper itself (app.contact.services.legal_basis.
    get_contact_group_read_or_404) re-checks a LIVE basis per contact on
    every call regardless of this flag, since a basis can be withdrawn
    later without this flag being touched again.

    Whether a basis was ever recorded is contact's fact, and contact sits
    above platform (ADR-131): platform never asks it. The caller that
    orchestrates the flip — the composition root's route,
    `app/api/v1/dealer_groups.py` — asks `contact.public.
    has_any_basis_for_group` and passes the answer in (KAN-629).
    """

    if not legal_basis_recorded:
        raise BadRequestError(
            "Cannot enable group-read for a group with no legal_basis recorded yet — "
            "record a signed joint-controller agreement first."
        )
    dealer_group.group_read_enabled = True
    dealer_group.updated_by = actor_id
    dealer_group.version += 1
    db.commit()
    db.refresh(dealer_group)
    return dealer_group


def get_dealership_or_404(db: Session, dealership_id: uuid.UUID) -> Dealership:
    dealership = db.get(Dealership, dealership_id)
    if dealership is None:
        raise NotFoundError(f"Dealership {dealership_id} was not found.")
    return dealership


def get_dealership_for_update_or_404(db: Session, dealership_id: uuid.UUID) -> Dealership:
    """The row locked for the rest of the transaction — for a write whose
    If-Match check and version bump must not race another writer (two PUTs of
    the entitlement set would otherwise both pass the check, both write the
    same `entitlements_version`, and leave a merged set neither sent)."""

    dealership = db.scalar(select(Dealership).where(Dealership.id == dealership_id).with_for_update())
    if dealership is None:
        raise NotFoundError(f"Dealership {dealership_id} was not found.")
    return dealership


def get_dealer_dealership_or_404(db: Session, dealership_id: uuid.UUID) -> Dealership:
    """KAN-221 PR-1: `get_dealership_or_404` for a route about a dealer's
    Betrieb (its master data, banking, settings, entitlements): the platform
    tenant answers 404 like a Betrieb that does not exist."""

    assert_dealer_dealership(db, dealership_id)
    return get_dealership_or_404(db, dealership_id)


def get_dealer_dealership_for_update_or_404(db: Session, dealership_id: uuid.UUID) -> Dealership:
    """`get_dealership_for_update_or_404`, the platform tenant 404 (KAN-221 PR-1)."""

    assert_dealer_dealership(db, dealership_id)
    return get_dealership_for_update_or_404(db, dealership_id)


def get_dealership_default_correspondence_language(db: Session, dealership_id: uuid.UUID) -> SwissLanguage:
    """WP-6b: the "dealership default" half of Contacts FR-13's
    correspondence-language rule (document -> contact's language where one
    exists, else this). The "check the contact first" half is each calling
    module's own job — app.platform can't import app.contact to do it
    here, and this function's contract is deliberately narrow: it never
    guesses at a contact, it only ever answers "what does THIS dealership
    fall back to."
    """

    return get_dealership_or_404(db, dealership_id).default_correspondence_language


def list_dealerships_by_ids(db: Session, dealership_ids) -> list[Dealership]:
    """Unordered lookup for building a membership summary list (WP-3 PR-3)
    — the caller re-orders (active dealership first) if it needs a specific
    display order.
    """

    if not dealership_ids:
        return []
    return list(db.scalars(select(Dealership).where(Dealership.id.in_(dealership_ids))).all())


def list_group_dealerships(db: Session, *, dealer_group_id: uuid.UUID) -> list[Dealership]:
    """KAN-218: every Betrieb of one dealer group, offboarded ones included,
    for the export — platform's own listing (staff and the jobs only, never a
    dealer-facing read): whether the group holds this one Betrieb only
    (ADR-014)."""

    return list(
        db.scalars(
            select(Dealership).where(Dealership.dealer_group_id == dealer_group_id, dealer_dealerships_only())
        ).all()
    )


def dealer_group_ids_of(db: Session, dealership_ids: Collection[uuid.UUID]) -> dict[uuid.UUID, uuid.UUID]:
    """KAN-1339 (ADR-043 as amended): the dealer group of each of these Betriebe; an id naming none is
    absent. For Vehicle, which keeps the cars a group knows and learns of them from facts and rows
    that name a Betrieb. Ids only; a caller asks about the Betrieb a write, a fact or a row of its
    own names, never about one a request chose."""

    ids = list(dict.fromkeys(dealership_ids))
    if not ids:
        return {}
    rows = db.execute(select(Dealership.id, Dealership.dealer_group_id).where(Dealership.id.in_(ids))).all()
    return {dealership_id: group_id for dealership_id, group_id in rows}


def dealership_ids_of_group(db: Session, *, dealer_group_id: uuid.UUID) -> list[uuid.UUID]:
    """KAN-1339 (ADR-043 as amended): the ids of a dealer group's Betriebe, offboarded ones included,
    for the caller's own group (the token's) in the list «Fahrzeuge». Ids only, and not behind the
    group-read switch: which cars the group has dealt with is group-scoped, as its plates and
    contacts are (ADR-014, ADR-039), and names no Betrieb."""

    return list(db.scalars(select(Dealership.id).where(Dealership.dealer_group_id == dealer_group_id, dealer_dealerships_only())
    ).all())


def list_dealerships(
    db: Session,
    *,
    params: PageParams,
    status: DealershipStatus | None,
    dealer_group_id: uuid.UUID | None,
) -> tuple[list[Dealership], str | None]:
    stmt = select(Dealership).where(dealer_dealerships_only(), archived_test_dealerships_hidden())
    if status is not None:
        stmt = stmt.where(Dealership.status == status)
    if dealer_group_id is not None:
        stmt = stmt.where(Dealership.dealer_group_id == dealer_group_id)
    stmt = paginate_query(stmt, model=Dealership, params=params)
    rows = list(db.scalars(stmt).all())
    return build_page(rows, params)


def create_dealership(
    db: Session,
    *,
    data: DealershipCreate,
    actor_id: uuid.UUID | None,
    system_reason: str | None = None,
    commit: bool = True,
) -> Dealership:
    """`actor_id=None` with a `system_reason` is the system path for seeds and
    scripts only (KAN-345, `reference.services.system_writes.system_write_reason`).

    With `commit=False` everything is flushed, not committed: the onboarding
    (KAN-210, `services/onboarding.py`) writes the Betrieb, its entitlements
    and its first manager in one transaction."""

    audit_reason = system_write_reason(actor_id, system_reason)
    dealer_group_id = data.dealer_group_id
    refuse_platform_dealer_group(dealer_group_id)
    if dealer_group_id is None:
        # No group named — this dealership starts as a group of one (the
        # common case: onboarding a standalone dealer), same shape every
        # existing dealership was backfilled into.
        group = DealerGroup(name=data.legal_name, created_by=actor_id, updated_by=actor_id)
        db.add(group)
        db.flush()
        dealer_group_id = group.id

    _assert_vat_number_matches_uid(data.uid, data.vat_number)
    dealership = Dealership(
        dealer_group_id=dealer_group_id,
        legal_name=data.legal_name,
        trade_name=data.trade_name,
        franchise_type=data.franchise_type,
        oem_affiliations=data.oem_affiliations,
        phone=data.phone,
        uid=data.uid,
        vat_number=data.vat_number,
        vat_liable=data.vat_liable,
        created_by=actor_id,
        updated_by=actor_id,
    )
    _apply_address(dealership, "address", data.address)
    _apply_address(dealership, "correspondence_address", data.correspondence_address)
    _apply_address(dealership, "billing_address", data.billing_address)
    db.add(dealership)
    try:
        db.flush()
    except IntegrityError as exc:
        # uq_dealership_uid — the duplicate-tenant check D-A-06 asks for.
        db.rollback()
        raise _uid_conflict(data.uid) from exc
    # KAN-203 (FR-A-25): the fiscal defaults exist before anyone opens the
    # Business screen — the shipped values, nothing commercial.
    from app.platform.organisation.services.dealership_settings import new_settings

    db.add(new_settings(dealership.id, actor_id))
    # KAN-204 (FR-A-03): a Betrieb always has an active location — the first
    # one is its registered seat, made with it.
    from app.platform.organisation.services.location import new_first_location

    new_first_location(db, dealership=dealership, actor_id=actor_id, system_reason=audit_reason)
    # KAN-207 (D-A-17): its number ranges, with the neutral seeds, unfrozen.
    from app.platform.organisation.services.number_range import seed_number_ranges

    seed_number_ranges(db, dealership_id=dealership.id, actor_id=actor_id)

    record_audit_event(
        db,
        entity_type="dealership",
        entity_id=dealership.id,
        tenant_id=dealership.id,
        action="create",
        actor_id=actor_id,
        reason=audit_reason,
        after={
            "legal_name": dealership.legal_name,
            "uid": dealership.uid,
            "vat_number": dealership.vat_number,
            "vat_liable": dealership.vat_liable,
            "status": _plain(dealership.status),
        },
    )
    if not commit:
        db.flush()
        return dealership
    db.commit()
    db.refresh(dealership)
    return dealership


def _assert_status_change(
    dealership: Dealership, new_status: DealershipStatus | None, *, actor_is_staff: bool
) -> None:
    """KAN-712: `status` in the PATCH is platform staff's, and only to
    suspend or lift a suspension. A manager naming it at all is 422 — the
    field is not theirs, even with the value it already has."""

    if not actor_is_staff:
        raise UnprocessableEntityError(
            "The status of a business is not changed here: activation and offboarding are procedures of their own.",
            details={"reason": "status_not_patchable", "field": "status"},
        )
    if new_status is None:
        # The body's validator refuses a null (KAN-312); a caller past it
        # would write NULL into the NOT NULL column, whose flush then reads
        # as the UID conflict. Refused here as what it is.
        raise UnprocessableEntityError(
            "status cannot be null — leave the field out to keep its value.",
            details={"reason": "status_required", "field": "status"},
        )
    if new_status == dealership.status:
        return
    if dealership.status in _TERMINAL_DEALERSHIP_STATUSES:
        raise ConflictError(
            f"Dealership status '{dealership.status.value}' is terminal and cannot be changed.",
            details={"currentStatus": dealership.status.value},
        )
    if (dealership.status, new_status) in _STAFF_STATUS_TRANSITIONS:
        return
    if new_status == DealershipStatus.OFFBOARDED:
        reason, message = "use_offboarding_procedure", "A business is offboarded through the offboarding procedure."
    elif new_status == DealershipStatus.ACTIVE and dealership.status == DealershipStatus.PENDING_ONBOARDING:
        reason, message = "use_activation_procedure", "A business is activated through the activation procedure."
    else:
        reason, message = "status_transition_not_allowed", "This status change is not made here."
    raise UnprocessableEntityError(
        message,
        details={"reason": reason, "currentStatus": dealership.status.value, "requestedStatus": new_status.value},
    )


# KAN-844: the range `app.core.money` takes a VAT rate in (ADR-215) — from 0 to
# below 100 %, at most two decimals (the column's DECIMAL(5, 2)). A rate outside
# it would be stored, then fail every price and document built from it.
_VAT_RATE_MAX_EXCLUSIVE = Decimal(100)
_VAT_RATE_PLACES = 2


def _assert_vat_rate(vat_rate: Decimal | None) -> None:
    if vat_rate is None:
        return
    # «8.100» is 8.10; only a third significant decimal is one the column would round away.
    places = decimal_places(vat_rate) if vat_rate.is_finite() else 0
    if not vat_rate.is_finite() or vat_rate < 0 or vat_rate >= _VAT_RATE_MAX_EXCLUSIVE or places > _VAT_RATE_PLACES:
        raise UnprocessableEntityError(
            "The VAT rate is a percentage from 0 to below 100 with at most two decimals (8.10 for 8.1 %).",
            details={"reason": "vat_rate_out_of_range", "field": "vatRate"},
        )


def _assert_ageing_alert_thresholds(thresholds: list[int] | None) -> list[int] | None:
    """KAN-1628 (PRD-Stock FR-I-14): the days on the lot at which the managers
    are told a car stands long. Null is the default (30/60/90), an empty list
    «no alerts»; every day is at least 1 and named once. Stored ascending, as
    the nightly check and the screen read it."""

    if thresholds is None:
        return None
    if any(days < 1 for days in thresholds):
        raise UnprocessableEntityError(
            "Each ageing alert threshold is a number of days of at least 1.",
            details={"reason": "ageing_alert_threshold_below_one", "field": "ageingAlertThresholds"},
        )
    if len(set(thresholds)) != len(thresholds):
        raise UnprocessableEntityError(
            "Each ageing alert threshold is named once.",
            details={"reason": "ageing_alert_threshold_repeated", "field": "ageingAlertThresholds"},
        )
    return sorted(thresholds)


def update_dealership(
    db: Session, *, dealership: Dealership, data: DealershipUpdate, actor_id: uuid.UUID, actor_is_staff: bool = False
) -> Dealership:
    changes = data.model_dump(exclude_unset=True, exclude=set(_ADDRESS_BLOCKS) | _NOT_STORED)

    # KAN-203, the matrix row "Dealership legal identity": a change of legal
    # name, UID or VAT is saved only against an explicit confirmation (Anto,
    # 2026-10-24). A field sent with its current value is not a change.
    identity_changes = {
        field: value
        for field, value in changes.items()
        if field in LEGAL_IDENTITY_FIELDS and getattr(dealership, field) != value
    }
    if identity_changes and data.confirmation is not True:
        raise UnprocessableEntityError(
            "Changing the legal name, UID or VAT details needs your confirmation — send confirmation: true.",
            details={"reason": "confirmation_required", "fields": sorted(identity_changes)},
        )

    # KAN-914 (D-A-53): once the Betrieb is activated, staff say why.
    reason: str | None = None
    explained = {f for f, v in changes.items() if f in STAFF_REASON_FIELDS and getattr(dealership, f) != v}
    if explained:
        reason = stated_reason(dealership, actor_is_staff=actor_is_staff, reason=data.audit_note, fields=explained)

    if "legal_form" in changes and changes["legal_form"] is not None:
        _assert_reference_codes(db, list_code=LEGAL_FORM_LIST_CODE, label="legalForm", codes=[changes["legal_form"]])
    if changes.get("association_memberships"):
        _assert_reference_codes(
            db,
            list_code=ASSOCIATION_MEMBERSHIP_LIST_CODE,
            label="associationMemberships",
            codes=list(changes["association_memberships"]),
        )
    if data.collective_vehicle_licences is not None:
        # Stored as JSON: every key present, the date as ISO text.
        changes["collective_vehicle_licences"] = [
            {
                "plate_number": licence.plate_number,
                "canton": licence.canton,
                "expires_on": licence.expires_on.isoformat() if licence.expires_on else None,
            }
            for licence in data.collective_vehicle_licences
        ]

    if "vat_rate" in changes:
        _assert_vat_rate(changes["vat_rate"])
    if "ageing_alert_thresholds" in changes:
        changes["ageing_alert_thresholds"] = _assert_ageing_alert_thresholds(changes["ageing_alert_thresholds"])

    if "status" in data.model_fields_set:
        _assert_status_change(dealership, changes.get("status"), actor_is_staff=actor_is_staff)

    _assert_vat_number_matches_uid(
        changes.get("uid", dealership.uid),
        changes.get("vat_number", dealership.vat_number),
    )

    before: dict[str, Any] = {}
    after: dict[str, Any] = {}

    for field, value in changes.items():
        current = getattr(dealership, field)
        if current == value:
            continue
        before[field] = _plain(current)
        after[field] = _plain(value)
        setattr(dealership, field, value)

    if data.address is not None and data.address.model_dump() != dealership.address:
        before["address"], after["address"] = dealership.address, data.address.model_dump()
        _apply_address(dealership, "address", data.address)
    # An override sent as null clears the block (KAN-312 lists both as
    # nullable); one not sent at all is left alone.
    for block in ("correspondence_address", "billing_address"):
        if block in data.model_fields_set:
            new_block = getattr(data, block)
            new_value = new_block.model_dump() if new_block is not None else None
            if new_value != getattr(dealership, block):
                before[block], after[block] = getattr(dealership, block), new_value
            _apply_address(dealership, block, new_block)

    dealership.updated_by = actor_id
    dealership.version += 1

    # Flush the row itself before the audit row: a duplicate UID surfaces
    # here (uq_dealership_uid) as a 409, not as the audit helper's flush.
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise _uid_conflict(changes.get("uid")) from exc

    # KAN-785: a changed field another context acts on (the website, which the
    # Business Profile push sends; KAN-841: the correspondence language, which
    # planning's starting-set samples follow) is stated in the same transaction.
    publish_dealership_changes(db, dealership=dealership, changed_fields=after.keys())

    if before or after:
        record_audit_event(
            db,
            entity_type="dealership",
            entity_id=dealership.id,
            tenant_id=dealership.id,
            action="update",
            actor_id=actor_id,
            before=before or None,
            after=after or None,
            reason=reason,
        )

    db.commit()
    db.refresh(dealership)
    return dealership
