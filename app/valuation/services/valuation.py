"""Valuation service layer (WP-8 PR-5).

**A valuation never creates a vehicle-mdm record** (Anto, 2026-10-31 /
2026-11-01, KAN-189 options B then A; ADR-070 as amended). A car enters the
shared register when the Betrieb buys it (ADR-103's purchase booking), not
when someone values it. A valuation keeps its VIN on its own row and only
*links* the record vehicle-mdm already holds for that VIN, read through
`vehicle.public.match_vehicle` (a read; before KAN-189 this path created the
record on a session of its own, KAN-328). The offer's trade-in finds a
valuation by that VIN (`list_valid_valuations_for_vin`, FR-S-08), so a car
not yet in the register is still offered its valuation.
"""

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.contact.public import ContactLifecycleStatus, ContactRef, get_contact_or_404, resolve_live_contact_id
from app.core.audit import record_audit_event
from app.core.base import utcnow
from app.core.config import get_settings
from app.core.errors import ConflictError, NotFoundError, UnprocessableEntityError
from app.core.list_query import ListQuery, run_list_query
from app.core.outbox import OutboxEvent, publish
from app.core.validators import (
    compact_plate,
    is_chassis_number,
    normalise_plate_spelling,
    normalise_vin,
    require_vin_or_pre_1981_chassis_number,
)
from app.valuation.models.contract_carry import ContractCarryState
from app.valuation.models.valuation import (
    Valuation,
    ValuationDeduction,
    ValuationNumberSequence,
    ValuationProviderQuote,
    ValuationSource,
)
from app.valuation.schemas.valuation import ValuationCreate
from app.valuation.services.contact_label import resolve_contact_label
from app.valuation.services.contact_merge import lock_valuation_contact
from app.valuation.services.contract_carry import carry_states, mark_pending, valuations_carried_by_signed_contracts
from app.valuation.services.provider_quote import lock_quote_for_reference_or_404
from app.vehicle.public import CONFIGURATION_MODE_RECORD, get_configuration_for_host, match_vehicle

_EVENT_PRODUCER = "valuation"

# A confirmation stamps its trade-in valuation on its own commit, before the
# contract is signed in the next (KAN-101, ADR-047): a stamp younger than this
# may be a confirmation in progress. The nightly check reports a stamp without
# a signed contract only past it, and «Verwendung aufheben» clears only such a
# stamp (KAN-253).
CONFIRMATION_GRACE = dt.timedelta(hours=1)


def allocate_valuation_number(db: Session, tenant_id: uuid.UUID) -> str:
    row = db.get(ValuationNumberSequence, tenant_id, with_for_update=True)
    if row is None:
        # First use of this key. A concurrent first caller can insert the same
        # row: its commit turns our INSERT into a UniqueViolation (KAN-70). The
        # savepoint keeps the caller's transaction alive through that, and the
        # locked re-read below then waits for and takes the winner's row.
        # Flush the caller's own pending rows first, so that the except below
        # can only ever see this counter row's INSERT.
        db.flush()
        try:
            with db.begin_nested():
                db.add(ValuationNumberSequence(tenant_id=tenant_id, next_value=1))
        except IntegrityError:
            pass  # the concurrent caller's row now exists; re-read it below
        row = db.get(ValuationNumberSequence, tenant_id, with_for_update=True)
        assert row is not None, "ValuationNumberSequence row missing after its first-use INSERT or the concurrent winner's"

    value = row.next_value
    row.next_value += 1
    db.flush()
    return f"B-{value:06d}"


def _linked_vehicle_id(db: Session, *, vin: str, group_id: uuid.UUID) -> uuid.UUID | None:
    """The vehicle-mdm record vehicle-mdm already holds for `vin`, or None —
    a read only; nothing is created (KAN-189). `match_vehicle` takes the
    group for its plate rung; a VIN alone never reaches that rung."""

    return getattr(match_vehicle(db, vin=vin, group_id=group_id).vehicle, "id", None)


def derive_status(valuation: Valuation) -> str:
    """Evaluated on read, ALWAYS — never stored, never repaired by a
    nightly job (ADR-066/FR-V-17, confirmed live: "Der Ablauf wird beim
    Lesen berechnet, nicht über Nacht nachgeführt.").
    """

    if valuation.used_at is not None:
        return "used"
    if valuation.is_draft:
        return "draft"
    if valuation.valid_until < utcnow():
        return "expired"
    return "valid"


def get_valuation_or_404(db: Session, tenant_id: uuid.UUID, valuation_id: uuid.UUID) -> Valuation:
    valuation = db.scalar(
        select(Valuation).where(Valuation.id == valuation_id, Valuation.tenant_id == tenant_id)
    )
    if valuation is None:
        raise NotFoundError(f"Valuation {valuation_id} was not found.")
    return valuation


def get_deductions(db: Session, valuation_id: uuid.UUID) -> list[ValuationDeduction]:
    return list(
        db.scalars(
            select(ValuationDeduction)
            .where(ValuationDeduction.valuation_id == valuation_id)
            .order_by(ValuationDeduction.position)
        ).all()
    )


def _normalised_or_none(vin: str | None) -> str | None:
    # A configuration VIN stored before KAN-338 may not be normalised yet
    # (scripts/repair_configuration_vins.py); the request's always is.
    return normalise_vin(vin) if vin is not None else None


def _provider_figure(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    data: ValuationCreate,
    first_registration: dt.date | None,
    mileage: int | None,
) -> tuple[ValuationSource, Decimal | None, ValuationProviderQuote | None]:
    """KAN-552 — the provider figure comes from a stored quote, never typed
    (Anto, 2026-11-09, option A). With a quote for this configuration, first
    registration and mileage: `auto_i_dat` and the quote's trade-in price,
    unless the advisor sent a figure of their own — then `manual`, the quote
    kept beside it. Without a quote: `manual`; `auto_i_dat` is refused."""

    if data.provider_quote_id is None:
        if data.source == ValuationSource.AUTO_I_DAT:
            raise UnprocessableEntityError(
                "An auto-i-dat figure comes from the provider: fetch it first («Bewertung von auto-i-dat holen»).",
                details={"reason": "provider_quote_required"},
            )
        return ValuationSource.MANUAL, data.provider_value, None

    quote = lock_quote_for_reference_or_404(db, tenant_id=tenant_id, quote_id=data.provider_quote_id)
    if data.configuration_id != quote.configuration_id:
        raise UnprocessableEntityError(
            "The provider quote was fetched for another configuration.",
            details={"reason": "provider_quote_mismatch"},
        )
    stale = [
        field
        for field, valued, quoted in (
            ("vehicleFirstRegistration", first_registration, quote.first_registration),
            ("mileage", mileage, quote.mileage),
        )
        if valued != quoted
    ]
    if stale:
        raise UnprocessableEntityError(
            "The provider valued other figures than this valuation states: fetch the valuation again.",
            details={"reason": "provider_quote_stale", "fields": stale},
        )
    if data.provider_value is None or data.provider_value == quote.exchange_price:
        return ValuationSource.AUTO_I_DAT, quote.exchange_price, quote
    return ValuationSource.MANUAL, data.provider_value, quote


def create_valuation(
    db: Session, *, tenant_id: uuid.UUID, group_id: uuid.UUID, data: ValuationCreate, actor_id: uuid.UUID | None
) -> Valuation:
    """Creatable with no contact, no offer, no vehicle in the register
    (confirmed live). Nothing is ever written to vehicle-mdm (KAN-189;
    with a configuration, FR-C-14, ADR-070): without a configuration a `vin`
    links the record vehicle-mdm already holds for it, if any; with one, the
    record the configuration links.
    """

    configuration = None
    if data.configuration_id is not None:
        # FR-C-14 (amends FR-V-17, ADR-070): a valuation captured in the
        # configurator creates a configuration, not a vehicle — the vehicle
        # fields default from it, and only an MDM record the configuration
        # already links is referenced. `record` mode only (PRD v1.4).
        configuration = get_configuration_for_host(db, tenant_id=tenant_id, configuration_id=data.configuration_id)
        configuration.require_mode(host="valuation", allowed=(CONFIGURATION_MODE_RECORD,))
        # KAN-449 (Anto, 2026-10-25): with a configuration the VIN *is* the
        # configuration's. A different one would be stored beside the
        # configuration's vehicleId, naming one car by VIN and another by id.
        # A configuration with no VIN links no car (the link follows the VIN,
        # KAN-326), so a VIN typed beside it can disagree with nothing: it is
        # stored and, as on every configuration path, links no car (ADR-070;
        # Anto, 2026-10-26, option A).
        names_a_car = configuration.vin is not None or configuration.vehicle_id is not None
        if names_a_car and data.vin is not None and data.vin != _normalised_or_none(configuration.vin):
            raise UnprocessableEntityError(
                "The VIN differs from the configuration's. A valuation built from a configuration takes its VIN.",
                details={"field": "vin", "reason": "vin_differs_from_configuration"},
            )

    # KAN-353: judged on what the valuation will store — the VIN and first
    # registration sent, else the configuration's. A chassis number is
    # accepted only with a first registration before 1981, and never resolves,
    # creates or links a vehicle-mdm record, not even the one a configuration
    # links.
    stored_vin = data.vin if data.vin is not None or configuration is None else _normalised_or_none(configuration.vin)

    def _from_configuration(value, attribute: str):
        if value is not None or configuration is None:
            return value
        return getattr(configuration, attribute)

    require_vin_or_pre_1981_chassis_number(
        stored_vin,
        data.vehicle_first_registration
        if data.vehicle_first_registration is not None or configuration is None
        else configuration.first_registration_date,
    )
    # KAN-574 (Anto, 2026-11-07, option A): a valuation names its car — VIN,
    # make and model are required, each defaulted from the configuration when
    # it has one (a field sent wins, ADR-070) and typed otherwise. A VIN typed
    # beside a configuration without one is stored (KAN-449 option A, kept by
    # Anto on KAN-574, 2026-11-11). A pre-1981 chassis number counts as
    # the VIN (KAN-353, judged just above). Without them a
    # trade-in would lower a deal's price for a car nobody can take in.
    vehicle_make = _from_configuration(data.vehicle_make, "brand_display_name")
    vehicle_model = _from_configuration(data.vehicle_model, "model_group_name")
    missing = [
        field
        for field, value in (("vin", stored_vin), ("vehicleMake", vehicle_make), ("vehicleModel", vehicle_model))
        if value is None or not str(value).strip()
    ]
    if missing:
        raise UnprocessableEntityError(
            "A valuation names its car: VIN, make and model are required (from its configuration, or typed).",
            details={"reason": "valuation_names_no_car", "fields": missing},
        )
    vehicle_id = None
    if not is_chassis_number(stored_vin):
        if configuration is not None:
            vehicle_id = configuration.vehicle_id
        elif data.vin:
            vehicle_id = _linked_vehicle_id(db, vin=data.vin, group_id=group_id)

    first_registration = _from_configuration(data.vehicle_first_registration, "first_registration_date")
    mileage = _from_configuration(data.mileage, "mileage_km")
    source, provider_value, quote = _provider_figure(
        db, tenant_id=tenant_id, data=data, first_registration=first_registration, mileage=mileage
    )

    contact_label = None
    if data.contact_id is not None:
        # KAN-1557: refused as «Kontakt zuordnen» refuses it, by the same function — and, as
        # there (KAN-945), under the contact's lock, so a create racing a merge of this contact
        # either commits first (and `valuation.contact_merged` moves it) or reads it merged.
        lock_valuation_contact(db, data.contact_id)
        contact = attachable_contact(db, group_id=group_id, contact_id=data.contact_id)
        contact_label = resolve_contact_label(contact)

    valid_from = utcnow().date()
    valid_until = utcnow() + dt.timedelta(days=data.valid_for_days)

    valuation = Valuation(
        tenant_id=tenant_id,
        valuation_number=allocate_valuation_number(db, tenant_id),
        vehicle_id=vehicle_id,
        vehicle_make=vehicle_make,
        vehicle_model=vehicle_model,
        vehicle_trim=_from_configuration(data.vehicle_trim, "variant_name"),
        # KAN-1111: a Swiss plate in the register's one spelling, «ZH 348117»; anything else as typed.
        vehicle_plate=normalise_plate_spelling(_from_configuration(data.vehicle_plate, "licence_plate")),
        vehicle_vin=stored_vin,
        vehicle_first_registration=first_registration,
        mileage=mileage,
        configuration_id=configuration.id if configuration is not None else None,
        configuration_label=configuration.label if configuration is not None else None,
        configuration_label_refreshed_at=utcnow() if configuration is not None else None,
        contact_id=data.contact_id,
        contact_label=contact_label,
        contact_label_refreshed_at=utcnow() if data.contact_id is not None else None,
        source=source,
        provider_value=provider_value,
        provider_quote_id=quote.id if quote is not None else None,
        final_offer=data.final_offer,
        note=data.note,
        valid_from=valid_from,
        valid_until=valid_until,
        is_draft=data.is_draft,
        supersedes_valuation_id=data.supersedes_valuation_id,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(valuation)
    db.flush()

    for position, deduction in enumerate(data.deductions):
        db.add(
            ValuationDeduction(
                tenant_id=tenant_id,
                valuation_id=valuation.id,
                label=deduction.label,
                amount=deduction.amount,
                position=position,
            )
        )

    publish(
        db,
        OutboxEvent(
            event_type="valuation.created",
            tenant_id=tenant_id,
            producer=_EVENT_PRODUCER,
            aggregate_type="valuation",
            aggregate_id=valuation.id,
            # KAN-270: `configurationId`, only when the valuation has one (as
            # Stock's `inventory.stock_item.added` carries it) — vehicle keeps
            # a configuration a host took for good. Additive. KAN-1339: `vehicleId`,
            # only when the valuation names a vehicle-mdm record: the car is then
            # one the Betrieb's group has dealt with, for the list «Fahrzeuge».
            payload={
                "valuationNumber": valuation.valuation_number,
                **({"configurationId": str(valuation.configuration_id)} if valuation.configuration_id is not None else {}),
                **({"vehicleId": str(valuation.vehicle_id)} if valuation.vehicle_id is not None else {}),
            },
        ),
    )
    db.commit()
    db.refresh(valuation)
    return valuation


def mark_used(db: Session, *, valuation: Valuation, actor_id: uuid.UUID | None) -> Valuation:
    """Stamps the valuation «Verwendet» and publishes `valuation.used` — the
    one place that sets `used_at` (only the compensating `revert_use` clears
    it). Its two callers decide whether the stamp is
    allowed: `consume_for_contract` (a confirmation; refuses a valuation
    past its validity) and `mark_used_by_hand` (a signed contract must carry
    it, KAN-115). Own commit.
    """

    if valuation.used_at is not None:
        return valuation  # idempotent — a contract confirmed twice via retry must not double-fire

    valuation.used_at = utcnow()
    valuation.updated_by = actor_id
    valuation.version += 1
    db.flush()
    publish(
        db,
        OutboxEvent(
            event_type="valuation.used",
            tenant_id=valuation.tenant_id,
            producer=_EVENT_PRODUCER,
            aggregate_type="valuation",
            aggregate_id=valuation.id,
            payload={"valuationNumber": valuation.valuation_number},
        ),
    )
    db.commit()
    db.refresh(valuation)
    return valuation


def consume_for_contract(
    db: Session,
    *,
    valuation: Valuation,
    contract_id: uuid.UUID,
    contract_label: str | None,
    actor_id: uuid.UUID | None,
) -> bool:
    """KAN-101 — a contract's confirmation consumes its trade-in valuation.
    Returns True when THIS call set `used_at`, so the caller knows whether a
    compensating `revert_use` is its to make.

    One valuation may back several contracts (Anto, 2026-09-29): an
    already-used valuation is accepted and nothing is published again. A
    valuation past its validity is refused whether or not it is already
    used — the dealership no longer stands behind that figure. A draft is
    accepted, as `mark_used` accepts it.

    KAN-631: the confirming contract is recorded as carrying the valuation
    (pending; signed once the signing commits, `record_signed`), under the
    same row lock and in the same commit as the stamp — so a clear queued
    on that lock always finds the carry, even for a contract whose pending
    row was never written (one created before the backfill ran).
    """

    # Row lock: two contracts confirmed at the same moment serialise here,
    # so exactly one of them sets used_at and publishes valuation.used.
    db.refresh(valuation, with_for_update=True)
    if not valuation.is_draft and valuation.valid_until < utcnow():
        raise ConflictError(
            f"Valuation {valuation.valuation_number} expired on {valuation.valid_until.date().isoformat()}.",
            details={"reason": "valuation_expired", "valuationId": str(valuation.id)},
        )
    mark_pending(
        db, tenant_id=valuation.tenant_id, valuation_id=valuation.id, contract_id=contract_id,
        contract_label=contract_label, actor_id=actor_id,
    )
    if valuation.used_at is not None:
        db.commit()
        return False
    mark_used(db, valuation=valuation, actor_id=actor_id)
    return True


def mark_used_by_hand(db: Session, *, valuation: Valuation, actor_id: uuid.UUID | None) -> Valuation:
    """«Als verwendet markieren» — repairs a stamp a signed deal should have
    set. Only a signed deal stamps a valuation (Anto, 2026-10-07, KAN-115),
    so this is allowed only when a signed contract of this dealership
    carries the valuation as its trade-in, whatever its status: an expired
    one included, since the contract was signed on it — typically before
    KAN-101 stamped at confirmation. Refused otherwise
    (`details.reason == "no_signed_contract"`). A valuation already stamped
    is left as it is.
    """

    # Row lock, as in consume_for_contract: a confirmation stamping the same
    # valuation at this moment serialises here, so valuation.used fires once.
    # Both early exits write nothing; the rollback only releases the lock.
    db.refresh(valuation, with_for_update=True)
    if valuation.used_at is not None:
        db.rollback()
        return valuation
    carried = valuations_carried_by_signed_contracts(db, tenant_id=valuation.tenant_id, valuation_ids=[valuation.id])
    if valuation.id not in carried:
        db.rollback()
        raise ConflictError(
            f"Valuation {valuation.valuation_number} is the trade-in of no signed contract, so it cannot be "
            f"marked used: only a signed deal uses a valuation.",
            details={"reason": "no_signed_contract", "valuationId": str(valuation.id)},
        )
    return mark_used(db, valuation=valuation, actor_id=actor_id)


def revert_use(db: Session, *, valuation: Valuation, actor_id: uuid.UUID | None) -> Valuation:
    """Clears the stamp. Two callers: the compensating action for
    `consume_for_contract` (ADR-047), for a confirmation whose own
    transaction failed, and «Verwendung aufheben» (`revert_use_by_hand`,
    KAN-253). Never a way to re-open a used valuation once a contract has
    been signed on it (ADR-066); the caller decides that.
    """

    if valuation.used_at is None:
        return valuation  # idempotent — a retried compensation is a no-op
    valuation.used_at = None
    valuation.updated_by = actor_id
    valuation.version += 1
    db.flush()
    publish(
        db,
        OutboxEvent(
            event_type="valuation.valuation.use_reverted",
            tenant_id=valuation.tenant_id,
            producer=_EVENT_PRODUCER,
            aggregate_type="valuation",
            aggregate_id=valuation.id,
            payload={"valuationNumber": valuation.valuation_number},
        ),
    )
    db.commit()
    db.refresh(valuation)
    return valuation


def revert_use_by_hand(db: Session, *, valuation: Valuation, actor_id: uuid.UUID | None, reason: str) -> Valuation:
    """«Verwendung aufheben» (Anto, 2026-10-31, KAN-253 option C) — clears a
    «Verwendet» stamp that no signed deal stands behind: a hand stamp from
    before KAN-115, or a confirmation whose own commit and compensating
    `revert_use` both failed and whose contract was then cancelled. Nightly
    reconciliation reports both and never repairs them (rule 10), so this is
    the dealer manager's audited correction; the API gates it on the
    manager-only matrix row `valuation_use_reversal`.

    Refused while a signed contract of this dealership (cancelled included)
    carries the valuation — a signed deal used it, and it stays used
    (ADR-066, KAN-115) — with `details.reason == "signed_contract_carries_it"`;
    and refused for a valuation that is not stamped (`"valuation_not_used"`). A
    pending contract never used the valuation, but it blocks the clear (below).
    A stamp younger than `CONFIRMATION_GRACE`
    is refused too (`"stamp_too_recent"`): its confirmation may still be
    signing the contract, and the lock here holds only the valuation row, not
    the contract (another context's) — so the action clears what the nightly
    check reports, and nothing younger.

    **Refused while a PENDING contract of this dealership carries the
    valuation** (KAN-520, Anto 2026-11-03, option A; `"pending_contract_carries_it"`).
    Such a contract's confirmation may run at any moment: finding the stamp
    already set, it writes nothing and releases the valuation's lock before it
    signs, so a clear landing in between would leave a signed contract on an
    unstamped valuation. Both answers come from valuation's own rows
    (`valuation_contract_carry`, KAN-631), read in one statement: Sales
    records a contract as pending before the write that makes it carry the
    valuation commits, the confirmation's consume records it again under this
    same row lock, and the row turns signed only after the signing commits —
    a carry once pending is pending or signed in any snapshot until its
    contract is cancelled, so no signing falls between two reads. A stamp a failed confirmation left behind is
    therefore cleared once its contract is cancelled. The reason is mandatory
    and is kept on the audit row (`valuation_use_reverted_by_hand`, before/after `usedAt`);
    the clear itself is `revert_use`'s, so `valuation.valuation.use_reverted`
    is published as for the compensation. One commit.
    """

    # Row lock, as in mark_used_by_hand: a confirmation stamping this
    # valuation at the same moment serialises here.
    db.refresh(valuation, with_for_update=True)
    if valuation.used_at is None:
        db.rollback()
        raise ConflictError(
            f"Valuation {valuation.valuation_number} is not marked used.",
            details={"reason": "valuation_not_used", "valuationId": str(valuation.id)},
        )
    # KAN-520 / KAN-631: pending and signed in ONE statement, one snapshot.
    states = carry_states(db, tenant_id=valuation.tenant_id, valuation_ids=[valuation.id]).get(valuation.id, set())
    if ContractCarryState.SIGNED in states:
        db.rollback()
        raise ConflictError(
            f"Valuation {valuation.valuation_number} is the trade-in of a signed contract, so it stays used.",
            details={"reason": "signed_contract_carries_it", "valuationId": str(valuation.id)},
        )
    if valuation.used_at > utcnow() - CONFIRMATION_GRACE:
        db.rollback()
        raise ConflictError(
            f"Valuation {valuation.valuation_number} was marked used less than an hour ago; "
            "its contract's confirmation may still be in progress.",
            details={"reason": "stamp_too_recent", "valuationId": str(valuation.id)},
        )
    if ContractCarryState.PENDING in states:
        db.rollback()
        raise ConflictError(
            f"Valuation {valuation.valuation_number} is the trade-in of a pending contract, whose confirmation "
            "would use it; cancel that contract first.",
            details={"reason": "pending_contract_carries_it", "valuationId": str(valuation.id)},
        )
    used_at = valuation.used_at
    record_audit_event(
        db,
        entity_type="valuation",
        entity_id=valuation.id,
        tenant_id=valuation.tenant_id,
        action="valuation_use_reverted_by_hand",
        actor_id=actor_id,
        before={"usedAt": used_at.isoformat()},
        after={"usedAt": None},
        reason=reason,
    )
    return revert_use(db, valuation=valuation, actor_id=actor_id)


def attachable_contact(db: Session, *, group_id: uuid.UUID, contact_id: uuid.UUID) -> ContactRef:
    """The one check of a valuation's contact, at creation and at «Kontakt zuordnen» (KAN-1557):
    read in the caller's group (another group's is 404, rule 7) and refused as on the offer
    (ADR-065/S-D19, KAN-656) — do-not-contact is 409 `contact_do_not_contact`, a merged one 409
    `contact_merged`, naming the contact the merge ended at. A refusal rolls the caller's work
    back first (`attach_contact` holds the valuation's row lock)."""

    contact = get_contact_or_404(db, group_id, contact_id)
    if contact.lifecycle_status == ContactLifecycleStatus.DO_NOT_CONTACT:
        db.rollback()
        raise ConflictError(
            f"Contact {contact.contact_number} is do-not-contact — cannot be attached to a valuation.",
            details={"reason": "contact_do_not_contact", "contactNumber": contact.contact_number},
        )
    if contact.lifecycle_status == ContactLifecycleStatus.MERGED:
        survivor_id = resolve_live_contact_id(db, group_id=group_id, contact_id=contact.id)
        db.rollback()
        raise ConflictError(
            f"Contact {contact.contact_number} has been merged into another — attach the contact it was merged into.",
            details={"reason": "contact_merged", "mergedIntoContactId": str(survivor_id) if survivor_id else None},
        )
    return contact


def attach_contact(
    db: Session, *, valuation: Valuation, group_id: uuid.UUID, contact_id: uuid.UUID, actor_id: uuid.UUID | None
) -> Valuation:
    """«Kontakt zuordnen» (KAN-928; WP-8 exit criterion clause 5) — a walk-in's
    valuation, made with no contact (it is a standalone application,
    ADR-066), gets its customer afterwards, so «Offerte aus dieser Bewertung
    erstellen» opens the offer with that contact and the trade-in without
    re-entry.

    Only a valuation **without** a contact takes one (409
    `valuation_has_contact` otherwise): Anto ruled on KAN-929 Q1
    (11.12.2026, A; KAN-1696): within the Betrieb a valuation belongs to the
    car, and one that names a contact keeps it — an offer finds it by the car
    and says whose valuation it was and its date — so nothing here moves one. A **used** valuation is refused too (409
    `valuation_used`): a signed contract carries it, and a contact set now
    could differ from that contract's buyer; the signing hands the buyer over
    itself (Anto, KAN-928: `contract_carry.take_buyer_as_contact`). So is one
    an open (pending) contract carries (409 `open_contract_carries_it`, Anto
    2026-12-03 option 1): its buyer arrives at signing. The contact is read in the caller's group (another
    group's is 404, rule 7) and refused as on the offer (ADR-065/S-D19,
    KAN-656): do-not-contact is 409 `contact_do_not_contact`, a merged one
    409 `contact_merged`, naming the contact the merge ended at. The label is
    resolved here, as `create_valuation` resolves it, never taken from the
    client. Otherwise status does not matter: a draft or
    an expired valuation is still the record of what the car was worth, and
    attaching changes no figure (the one edit beside `used_at` that
    valuation.md allows). Audited
    (`valuation_contact_attached`, before/after `contactId`); one commit.
    """

    # KAN-945: before any row lock and before the contact is read — an attach
    # racing a merge of this contact either commits first (and
    # `valuation.contact_merged` moves it) or waits and reads it merged.
    lock_valuation_contact(db, contact_id)
    # Row lock: two attaches of the same valuation serialise, and the second
    # finds the contact the first set.
    db.refresh(valuation, with_for_update=True)
    if valuation.contact_id is not None:
        db.rollback()
        raise ConflictError(
            f"Valuation {valuation.valuation_number} already names a contact.",
            details={"reason": "valuation_has_contact", "valuationId": str(valuation.id)},
        )
    if valuation.used_at is not None:
        db.rollback()
        raise ConflictError(
            f"Valuation {valuation.valuation_number} is used by a signed contract; its contact comes from that contract.",
            details={"reason": "valuation_used", "valuationId": str(valuation.id)},
        )
    # Anto, 2026-12-03 (option 1): an open contract carrying the valuation
    # brings its buyer at signing (`contract_carry.take_buyer_as_contact`),
    # so no contact is set by hand meanwhile — the two would disagree. Read
    # from valuation's own carry rows under this row lock; a contract
    # created after an attach is a valuation used for another contact's
    # deal, KAN-929 Q1.
    states = carry_states(db, tenant_id=valuation.tenant_id, valuation_ids=[valuation.id]).get(valuation.id, set())
    if ContractCarryState.PENDING in states:
        db.rollback()
        raise ConflictError(
            f"Valuation {valuation.valuation_number} is the trade-in of an open contract; its contact comes from "
            "that contract when it is signed.",
            details={"reason": "open_contract_carries_it", "valuationId": str(valuation.id)},
        )
    contact = attachable_contact(db, group_id=group_id, contact_id=contact_id)
    valuation.contact_id = contact.id
    valuation.contact_label = resolve_contact_label(contact)
    valuation.contact_label_refreshed_at = utcnow()
    valuation.updated_by = actor_id
    valuation.version += 1
    record_audit_event(
        db,
        entity_type="valuation",
        entity_id=valuation.id,
        tenant_id=valuation.tenant_id,
        action="valuation_contact_attached",
        actor_id=actor_id,
        before={"contactId": None},
        after={"contactId": str(contact.id)},
    )
    db.commit()
    db.refresh(valuation)
    return valuation


def list_valid_valuations_for_vehicle(db: Session, *, tenant_id: uuid.UUID, vehicle_id: uuid.UUID) -> list[Valuation]:
    """FR-S-08: "an existing valid valuation is offered before making a
    new one." Newest first — the newest is current (ADR-048 as amended).
    """

    rows = db.scalars(
        select(Valuation)
        .where(Valuation.tenant_id == tenant_id, Valuation.vehicle_id == vehicle_id)
        .order_by(Valuation.created_at.desc())
    ).all()
    return [v for v in rows if derive_status(v) == "valid"]


def list_valid_valuations_for_vin(db: Session, *, tenant_id: uuid.UUID, vin: str) -> list[Valuation]:
    """FR-S-08 for a car that is not in the register (KAN-189): this
    Betrieb's valid valuations whose VIN is `vin`, newest first. Compared
    normalised on both sides (upper case, no spaces), so a row stored before
    the create normalised its VIN (KAN-338) is found too. A chassis number
    (KAN-353) is matched like a VIN: it is stored the same way."""

    wanted = normalise_vin(vin)
    if not wanted:
        return []
    rows = db.scalars(
        select(Valuation)
        .where(
            Valuation.tenant_id == tenant_id,
            func.upper(func.replace(Valuation.vehicle_vin, " ", "")) == wanted,
        )
        .order_by(Valuation.created_at.desc())
    ).all()
    return [v for v in rows if derive_status(v) == "valid"]


# Chip -> SQL predicate, matching the confirmed reference prototype's own
# filter set exactly. "Läuft ab" (expiring soon)'s window is not specified
# anywhere found — a placeholder, single named constant, flagged for
# product (Open Item O-4 in the plan).
EXPIRING_SOON_WINDOW_DAYS = 14


def list_valuations(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    chip: str | None,
    q: str | None,
    created_by: uuid.UUID | None,
    query: ListQuery,
) -> tuple[list[Valuation], str | None, int, bool]:
    """The valuation list (KAN-461 PR-4a): the chip and the search box as before, ANDed with the
    grid's `filter` predicates and sorted by any registry field (`services/valuation_grid.py`),
    inside the tenant's scope (ADR-029: tenant-private even within a group)."""
    stmt = select(Valuation)

    now = utcnow()
    if chip == "valid":
        stmt = stmt.where(Valuation.used_at.is_(None), ~Valuation.is_draft, Valuation.valid_until >= now)
    elif chip == "expiring_soon":
        stmt = stmt.where(
            Valuation.used_at.is_(None),
            ~Valuation.is_draft,
            Valuation.valid_until >= now,
            Valuation.valid_until <= now + dt.timedelta(days=EXPIRING_SOON_WINDOW_DAYS),
        )
    elif chip == "expired":
        stmt = stmt.where(Valuation.used_at.is_(None), Valuation.valid_until < now)
    elif chip == "unattached":
        stmt = stmt.where(Valuation.contact_id.is_(None))
    elif chip == "mine":
        stmt = stmt.where(Valuation.created_by == created_by)

    if q:
        like = f"%{q}%"
        # KAN-1111: a plate is found in any spelling — «ZH 348117», «zh348117», «ZH-348 117» — and finds a
        # valuation stored before its spelling was normalised, so both sides are compared compacted.
        compact_q = compact_plate(q)
        plate_matches = (
            func.replace(func.replace(func.replace(func.upper(Valuation.vehicle_plate), " ", ""), ".", ""), "-", "").like(
                f"%{compact_q}%"
            )
            if compact_q
            else Valuation.vehicle_plate.ilike(like)
        )
        stmt = stmt.where(
            or_(
                Valuation.valuation_number.ilike(like),
                Valuation.vehicle_vin.ilike(like),
                plate_matches,
                Valuation.contact_label.ilike(like),
                # KAN-922: ⌘K finds a valuation by its car too (make or model).
                Valuation.vehicle_make.ilike(like),
                Valuation.vehicle_model.ilike(like),
            )
        )

    return run_list_query(
        db, stmt, model=Valuation, scope=[Valuation.tenant_id == tenant_id], query=query,
        count_threshold=get_settings().count_exact_threshold,
    )
