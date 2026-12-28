"""SalesOffer service layer (WP-8 PR-1). Creation and the container-based
autosave/completeness mechanics are split deliberately: PR-1 ships the bare
entity + grid; PR-2 adds `update_offer`'s container-completeness contract.
"""

import datetime as dt
import logging
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.contact.public import ContactLifecycleStatus, ContactRef, get_contact_or_404, resolve_live_contact_id
from app.core.audit import record_audit_event
from app.core.base import utcnow
from app.core.config import get_settings
from app.core.errors import ConflictError, NotFoundError
from app.core.outbox import OutboxEvent, publish
from app.core.own_session import own_session
from app.core.pagination import SortPageParams, count_capped, paginate_query_sorted
from app.core.sorting import build_page_for_sort
from app.core.updated_since import updated_since_clause
from app.inventory.public import stock_item_deleted_at
from app.sales.models.contract import SalesContract
from app.sales.models.offer import OfferStatus, SalesOffer
from app.sales.schemas.offer import OfferUpdate
from app.sales.services import ownership
from app.sales.services.configuration_reference import (
    publish_held_configurations,
    publish_trade_in_vehicle_linked,
)
from app.sales.services.contact_attach_lock import lock_contact_for_attach
from app.sales.services.deal_editing import apply_vehicle_and_pricing_changes
from app.sales.services.deal_margin import refresh_reopened_deal
from app.sales.services.deal_projection import remove_deal_projection, upsert_deal_projection
from app.sales.services.numbering import take_offer_number
from app.sales.services.offer_events import offer_envelope
from app.sales.services.priced_deal import (
    KEEP_ROW,
    PricedDeal,
    compute_containers,
    refresh_offer_or_404,
    require_editable,
    require_no_live_contract,
)
from app.sales.services.pricing import apply_build_up
from app.sales.services.snapshot import carry_seller_lines, freeze_vehicle_snapshot
from app.sales.services.vehicle_change import flag_reopened_deal
from app.vehicle.public import HostConfiguration, copy_configuration_for_host, discard_configuration_copy

_EVENT_PRODUCER = "sales"

logger = logging.getLogger(__name__)


def resolve_contact_label(contact: ContactRef) -> str:
    """Shared with contract.py's own contact_id-sourced denormalization
    (KAN-58) — one label rule for both "attach a contact to an offer" and
    "create a contract directly for a contact"."""

    if contact.company_name:
        return contact.company_name
    return " ".join(part for part in [contact.first_name, contact.last_name] if part) or contact.contact_number


def refuse_unattachable_contact(db: Session, *, contact: ContactRef, group_id: uuid.UUID, host: str) -> None:
    """The buyer rules an offer and a contract share, on create and on every
    change of buyer: a do-not-contact contact is refused (ADR-065/S-D19),
    and so is a merged one (KAN-656) — its record no longer exists as a
    working record, and an attach after `sales.contact_merged` moved the
    deals to the survivor would leave this deal behind on the duplicate.
    The refusal names the live contact the merge chain ends at, as an
    allocation's does (KAN-365), so the screen can offer it. `host` ends
    the sentence ("an offer", "a contract")."""

    # ADR-065/S-D19 — do-not-contact stops BOTH the offer and the
    # contract (it's about contact, not credit); a credit block is
    # the opposite case and deliberately does NOT stop here — it
    # only stops confirm_contract (S-D19: "quoting a blocked
    # contact is often how the block gets resolved").
    if contact.lifecycle_status == ContactLifecycleStatus.DO_NOT_CONTACT:
        raise ConflictError(
            f"Contact {contact.contact_number} is do-not-contact — cannot be attached to {host}.",
            details={"reason": "contact_do_not_contact", "contactNumber": contact.contact_number},
        )
    if contact.lifecycle_status == ContactLifecycleStatus.MERGED:
        survivor_id = resolve_live_contact_id(db, group_id=group_id, contact_id=contact.id)
        raise ConflictError(
            f"Contact {contact.contact_number} has been merged into another — cannot be attached to {host}; "
            "attach the contact it was merged into.",
            details={
                "reason": "contact_merged",
                "mergedIntoContactId": str(survivor_id) if survivor_id else None,
            },
        )


def apply_contact_change(
    db: Session, *, deal: PricedDeal, group_id: uuid.UUID, contact_id: uuid.UUID | None, host: str
) -> None:
    """Sets or clears the buyer of an offer draft or a pending contract —
    one rule for both (the contract's since KAN-307, Anto 2026-10-12:
    "the same as offer generation"; ADR-083 amended). `contact_id` is
    resolved server-side into the denormalized label and correspondence
    language on every change (never trusted from the client). A
    do-not-contact or merged contact is refused
    (`refuse_unattachable_contact`); `host` ends its sentence. The caller has
    checked the deal is editable and owns the transaction."""

    if contact_id is None:
        deal.contact_id = None
        deal.contact_label = None
        deal.contact_language = None
        deal.contact_denorm_refreshed_at = None
        return
    # KAN-657: serialised with `sales.contact_merged` on this contact, so a
    # merge committing meanwhile either finds this deal or is read here. The
    # route took the lock before its row lock already (re-entrant).
    lock_contact_for_attach(db, contact_id)
    contact = get_contact_or_404(db, group_id, contact_id)
    refuse_unattachable_contact(db, contact=contact, group_id=group_id, host=host)
    deal.contact_id = contact.id
    deal.contact_label = resolve_contact_label(contact)
    # CLAUDE.md's own rule: "the contact's correspondence language
    # is not the user's UI language" — denormalized here so
    # services/document.py never has to reach back into contact
    # at generation time.
    deal.contact_language = contact.language.value
    # contact_locality is written by no path, here or anywhere else, and
    # stays as it is (Anto, 2026-11-10, KAN-590: neither filled nor dropped).
    deal.contact_denorm_refreshed_at = utcnow()


def get_offer_or_404(
    db: Session, tenant_id: uuid.UUID, offer_id: uuid.UUID, *, for_update: bool = False
) -> SalesOffer:
    """`for_update` (KAN-311) locks the row until the caller commits, as
    `get_contract_or_404` does since KAN-288: every route that changes an
    offer loads it this way, so two saves of one offer run one after the
    other and the second is refused as stale. Without it both passed the
    If-Match check against their own read and the later one overwrote the
    first (a lost update), and an edit could land on an offer finalised or
    cancelled in between. The offer is the first row in the offer ->
    contract -> deal lock order (KAN-147)."""

    stmt = select(SalesOffer).where(
        SalesOffer.id == offer_id,
        SalesOffer.tenant_id == tenant_id,
        # KAN-928 PR-2 (FR-S-10): a deleted offer is gone from every read.
        SalesOffer.deleted_at.is_(None),
    )
    if for_update:
        stmt = stmt.with_for_update()
    offer = db.scalar(stmt)
    if offer is None:
        raise NotFoundError(f"Offer {offer_id} was not found.")
    return offer


def create_offer(db: Session, *, tenant_id: uuid.UUID, actor_id: uuid.UUID | None) -> SalesOffer:
    """An empty draft: it takes its number when it is generated (KAN-1695)."""

    offer = SalesOffer(
        tenant_id=tenant_id,
        created_by=actor_id,
        updated_by=actor_id,
        # KAN-200: the creator is the responsible seller (when they are a
        # user of this dealership); a manager can hand the offer on later.
        **ownership.default_owner(db, tenant_id=tenant_id, actor_id=actor_id),
    )
    db.add(offer)
    db.flush()

    publish(
        db,
        OutboxEvent(
            event_type="sales.offer.created",
            tenant_id=tenant_id,
            producer=_EVENT_PRODUCER,
            aggregate_type="sales_offer",
            aggregate_id=offer.id,
            payload=offer_envelope(offer),
        ),
    )
    upsert_deal_projection(db, offer=offer)
    db.commit()
    db.refresh(offer)
    return offer


def update_offer(
    db: Session, *, offer: SalesOffer, group_id: uuid.UUID, data: OfferUpdate, actor_id: uuid.UUID | None
) -> SalesOffer:
    """The autosave PATCH (FR-S-05) — applied incrementally, no field
    required, any order. `contact_id` is resolved server-side into a
    denormalized label/locality on every change (never trusted from the
    client) — see the module's "split by staleness class" rule.

    An edit publishes no event, except that an offer starting to hold a
    configuration id (Path B through deal_editing) publishes
    `sales.offer.configuration_attached` in this transaction, so Vehicle
    keeps a configuration a host took (KAN-270, `.claude/rules/events-worker.md`).
    """

    changes = data.model_dump(exclude_unset=True)
    if changes.keys() == {"owner_user_id"} and offer.status == OfferStatus.OPEN:
        return _change_seller_only(db, offer=offer, owner_user_id=changes["owner_user_id"], actor_id=actor_id)

    require_editable(db, offer)

    if "contact_id" in changes:
        apply_contact_change(db, deal=offer, group_id=group_id, contact_id=changes.pop("contact_id"), host="an offer")
    if "owner_user_id" in changes:
        # KAN-200: the responsible seller, re-assignable from the workspace.
        ownership.apply_owner(
            offer, ownership.resolve_owner_change(db, tenant_id=offer.tenant_id, owner_user_id=changes.pop("owner_user_id"))
        )

    apply_vehicle_and_pricing_changes(db, deal=offer, changes=changes, actor_id=actor_id, host="offer workspace")

    upsert_deal_projection(db, offer=offer)
    db.commit()
    db.refresh(offer)
    return offer


def _change_seller_only(
    db: Session, *, offer: SalesOffer, owner_user_id: uuid.UUID | None, actor_id: uuid.UUID | None
) -> SalesOffer:
    """KAN-405 (Anto, 2026-10-28, option A): an offer sent to the contact is
    read-only, but its responsible seller may still change — a PATCH of
    `ownerUserId` alone, so a deal in the unassigned queue can be taken over.
    The seller is not on the sent document; no price figure is touched and
    the snapshot is not re-frozen. An offer with a live contract still
    refuses (`offer_has_contract`): the contract carries the seller then."""

    require_no_live_contract(db, offer)
    ownership.apply_owner(offer, ownership.resolve_owner_change(db, tenant_id=offer.tenant_id, owner_user_id=owner_user_id))
    offer.updated_by = actor_id
    offer.version += 1
    upsert_deal_projection(db, offer=offer)
    db.commit()
    db.refresh(offer)
    return offer


def _copy_configuration(db: Session, *, source: SalesOffer, actor_id: uuid.UUID | None) -> HostConfiguration | None:
    """The source offer's configuration, copied and committed by vehicle on a
    session of its own (ADR-047) — never the request's, whose pending work
    vehicle's commit would land."""

    if source.configuration_id is None:
        return None
    with own_session(db) as own:
        return copy_configuration_for_host(
            own, tenant_id=source.tenant_id, configuration_id=source.configuration_id, actor_id=actor_id
        )


def _copied_car(db: Session, source: SalesOffer) -> dict[str, Any]:
    """The source's car, for the copy to freeze anew. None of it for a stock car that Stock deleted
    since (KAN-926): there is no such car to offer, so the copy starts without one, and a sent offer
    is taken up again with another car through its copy."""

    if (
        source.vehicle_source == "stock"
        and source.stock_item_id is not None
        and stock_item_deleted_at(db, tenant_id=source.tenant_id, stock_item_id=source.stock_item_id) is not None
    ):
        return {}
    return {
        "vehicle_source": source.vehicle_source,
        "stock_item_id": source.stock_item_id,
        "stock_item_label": source.stock_item_label,
        "stock_item_denorm_refreshed_at": source.stock_item_denorm_refreshed_at,
        "vehicle_label": source.vehicle_label,
        "manual_vehicle_condition": source.manual_vehicle_condition,
    }


def _discard_configuration(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    source_offer_id: uuid.UUID,
    configuration_id: uuid.UUID,
    actor_id: uuid.UUID | None,
) -> None:
    """The compensation of `_copy_configuration` after the copy offer's write
    failed. A failing discard leaves an unreferenced configuration (KAN-270's
    territory) and must not hide the original error, so it is logged."""

    try:
        with own_session(db) as own:
            discard_configuration_copy(own, tenant_id=tenant_id, configuration_id=configuration_id, actor_id=actor_id)
    except Exception:
        logger.exception(
            "copied configuration not discarded after a failed offer copy",
            extra={"configuration_id": str(configuration_id), "source_offer_id": str(source_offer_id)},
        )


def _hold_source_contact(db: Session, source: SalesOffer) -> None:
    """KAN-657: a copy names its source's contact, so it takes that
    contact's attach lock before it reads it, then re-reads the source:
    a `sales.contact_merged` that moved the source meanwhile has committed,
    and the copy names the survivor; one that runs later waits for the copy
    and moves it too. Repeated until the source's contact is the one held
    (a chain of merges moves it more than once)."""

    while True:
        held = source.contact_id
        lock_contact_for_attach(db, held)
        refresh_offer_or_404(db, source)
        if source.contact_id == held:
            break
    # The copy names its source, which stays until the copy is written (KAN-1695). Not in the loop: a
    # merge holds the contact's lock while it waits for the offer's row.
    refresh_offer_or_404(db, source, lock=KEEP_ROW)


def copy_offer(db: Session, *, source: SalesOffer, actor_id: uuid.UUID | None) -> SalesOffer:
    """KAN-12 / PRD-Sales v2: "Copy Offer (new offerId, prefilled)" — the
    action available on a `pending`/`open` offer, so the seller can start
    a fresh negotiation from an already-configured one without retyping
    everything. Starts a genuinely new lineage: a fresh `id`, `version=1`
    (via the model default), `status=DRAFT` — never the source offer's own
    status, since the whole point is a new draft to edit — and, as any draft,
    no number until it is generated (KAN-1695). `copied_from_offer_id`
    records where it came from.

    Copies the identifying/configuration fields (contact, vehicle
    reference, discount, trade-in reference, leasing) and, since KAN-1564
    (FR-S-23, «Bestätigen und kopieren»), every line: the seller's
    accessories and what they did to the factory options — never the
    source's own frozen `vehicle_snapshot`/computed pricing verbatim.
    Those are re-derived immediately below via the exact same
    `freeze_vehicle_snapshot`/`apply_build_up` calls `update_offer` makes
    on every touch, so a copy reflects current stock/pricing data, not a
    stale echo of whatever the source happened to show when it was
    generated.

    FR-C-11 (KAN-188): a configured car gets a configuration of its own,
    copied by vehicle on a session of its own before the offer is written
    (ADR-047), so reopening the configurator on the copy never edits the
    source's configuration — nor the pipeline item a contract from the
    source points at. If the offer's own write fails, the copy is discarded
    again (the compensating action).
    """

    _hold_source_contact(db, source)
    tenant_id, source_offer_id = source.tenant_id, source.id
    configuration = _copy_configuration(db, source=source, actor_id=actor_id)
    try:
        offer = SalesOffer(
            tenant_id=source.tenant_id,
            copied_from_offer_id=source.id,
            contact_id=source.contact_id,
            contact_label=source.contact_label,
            contact_locality=source.contact_locality,
            contact_language=source.contact_language,
            contact_denorm_refreshed_at=source.contact_denorm_refreshed_at,
            **_copied_car(db, source),
            manual_base_price=source.manual_base_price,
            # C-F (KAN-10): a configured car stays configured on the copy, re-frozen
            # below like everything else — on a configuration of its own (KAN-188).
            configuration_id=configuration.id if configuration is not None else None,
            configuration_label=configuration.label if configuration is not None else None,
            configuration_label_refreshed_at=utcnow() if configuration is not None else None,
            discount_type=source.discount_type,
            discount_value=source.discount_value,
            trade_in_vehicle_id=source.trade_in_vehicle_id,
            trade_in_label=source.trade_in_label,
            trade_in_vin=source.trade_in_vin,
            trade_in_first_registration=source.trade_in_first_registration,
            trade_in_mileage=source.trade_in_mileage,
            trade_in_valuation_id=source.trade_in_valuation_id,
            # KAN-188, Anto's ruling 2026-10-28 (option A): the trade-in keeps the
            # configuration its valuation was judged on — a copy of its own would
            # disagree with the valuation the copy still carries.
            trade_in_configuration_id=source.trade_in_configuration_id,
            trade_in_configuration_label_refreshed_at=source.trade_in_configuration_label_refreshed_at,
            trade_in_value=source.trade_in_value,
            trade_in_purchase_price=source.trade_in_purchase_price,
            leasing_down_payment=source.leasing_down_payment,
            leasing_term_months=source.leasing_term_months,
            leasing_km_per_year=source.leasing_km_per_year,
            # KAN-200: a copy is the copier's own offer, not the source seller's.
            **ownership.default_owner(db, tenant_id=source.tenant_id, actor_id=actor_id),
            created_by=actor_id,
            updated_by=actor_id,
        )
        db.add(offer)
        db.flush()

        if freeze_vehicle_snapshot(db, deal=offer):
            db.flush()
        # KAN-1564 (FR-S-23): every line of the source — its accessories, and what the seller did to
        # its factory options — before the price is built from them.
        accessories_copied = carry_seller_lines(db, source=source, target=offer)
        if offer.vehicle_snapshot is not None or accessories_copied:
            apply_build_up(db, deal=offer)
            db.flush()

        publish(
            db,
            OutboxEvent(
                event_type="sales.offer.created",
                tenant_id=source.tenant_id,
                producer=_EVENT_PRODUCER,
                aggregate_type="sales_offer",
                aggregate_id=offer.id,
                payload={**offer_envelope(offer), "copiedFromOfferId": str(source.id)},
            ),
        )
        # KAN-270: the copy holds its own configuration and the source's
        # trade-in one; vehicle keeps a configuration a host took for good.
        publish_held_configurations(db, deal=offer)
        publish_trade_in_vehicle_linked(db, deal=offer)  # KAN-1339
        upsert_deal_projection(db, offer=offer)
        db.commit()
    except Exception:
        db.rollback()
        if configuration is not None:
            _discard_configuration(
                db, tenant_id=tenant_id, source_offer_id=source_offer_id, configuration_id=configuration.id,
                actor_id=actor_id,
            )
        raise
    db.refresh(offer)
    return offer


def finalize_offer(db: Session, *, offer: SalesOffer, actor_id: uuid.UUID | None) -> SalesOffer:
    """WP-8 PR-8 (ADR-063) — the second half of "build, then review": the
    seller has already generated at least one document
    (POST .../documents, PR-7) and reviewed it beside the margin panel;
    this is the explicit confirmation that ends the draft-editing phase.
    No new outbox event — sales.offer.created already fired at bare
    creation (ADR-005: events are facts, not commands, and nothing
    downstream needs to know an offer stopped being editable) — only
    `status` changes here, which the deal grid already reflects via
    upsert_deal_projection, and the offer takes its number (KAN-1695,
    ADR-507). The route holds the offer's row lock and its If-Match, so a
    second press is refused as stale; a refusal below takes no number.
    """

    if offer.status != OfferStatus.DRAFT:
        raise ConflictError(f"{offer.named} is not a draft (status '{offer.status.value}').")
    require_no_live_contract(db, offer)  # KAN-408

    missing = [c.id for c in compute_containers(offer) if c.requirement == "required" and c.status != "complete"]
    if missing:
        raise ConflictError(
            f"{offer.named} is missing required containers: {', '.join(missing)}.",
            details={"reason": "missing_containers", "missingContainers": missing},
        )

    take_offer_number(db, offer)
    offer.status = OfferStatus.OPEN
    offer.updated_by = actor_id
    offer.version += 1
    db.flush()

    upsert_deal_projection(db, offer=offer)
    db.commit()
    db.refresh(offer)
    return offer


def cancel_offer(db: Session, *, offer: SalesOffer, reason: str, actor_id: uuid.UUID | None) -> SalesOffer:
    if offer.status == OfferStatus.CANCELLED:
        raise ConflictError(f"{offer.named} is already cancelled.")
    # KAN-408: an offer with a live contract is closed by cancelling the
    # contract, which frees it; cancelling the offer under it is refused.
    require_no_live_contract(db, offer)

    offer.status_before_cancel = offer.status  # KAN-928 PR-2: what «Wieder öffnen» gives back
    offer.status = OfferStatus.CANCELLED
    offer.cancelled_reason = reason
    offer.updated_by = actor_id
    offer.version += 1
    db.flush()

    publish(
        db,
        OutboxEvent(
            event_type="sales.offer.cancelled",
            tenant_id=offer.tenant_id,
            producer=_EVENT_PRODUCER,
            aggregate_type="sales_offer",
            aggregate_id=offer.id,
            payload={**offer_envelope(offer), "reason": reason},
        ),
    )
    upsert_deal_projection(db, offer=offer)
    db.commit()
    db.refresh(offer)
    return offer


def _require_cancelled(offer: SalesOffer, *, action: str) -> None:
    if offer.status != OfferStatus.CANCELLED:
        raise ConflictError(
            f"{offer.named} is not cancelled (status '{offer.status.value}') — only a cancelled offer can be {action}.",
            details={"reason": "offer_not_cancelled", "status": offer.status.value},
        )


def reopen_offer(db: Session, *, offer: SalesOffer, group_id: uuid.UUID, actor_id: uuid.UUID | None) -> SalesOffer:
    """KAN-928 PR-2 (FR-S-10, «Wieder öffnen»): a cancelled offer is work again,
    in the status it was cancelled from — a draft as a draft, a sent offer as
    sent (an offer cancelled before that was recorded reopens as a draft, the
    safe side: the seller reviews and sends it again). The buyer is held to
    the attach rules again: a contact that became do-not-contact or was merged
    since is refused, as on any offer. A sent offer whose seller can no longer
    act in the Betrieb goes to the unassigned queue; a draft keeps its seller
    (a leaver's drafts stay hidden, sales.md). A car price that moved while
    the offer was closed is flagged (ADR-115). Audited; `sales.offer.reopened`
    states it."""

    _require_cancelled(offer, action="reopened")
    require_no_live_contract(db, offer)
    if offer.contact_id is not None:
        # A read, no attach: the buyer does not change, so no attach lock
        # (it would come after the offer's row lock, against the lock order).
        contact = get_contact_or_404(db, group_id, offer.contact_id)
        refuse_unattachable_contact(db, contact=contact, group_id=group_id, host="an offer")

    restored = offer.status_before_cancel or OfferStatus.DRAFT
    before = {"status": offer.status.value, "cancelledReason": offer.cancelled_reason}
    offer.status = restored
    offer.status_before_cancel = None
    offer.cancelled_reason = None
    # sales.md: a leaver's open offers go to the unassigned queue, drafts stay
    # hidden with their seller — so only a sent offer drops a departed seller.
    if (
        restored == OfferStatus.OPEN
        and offer.owner_user_id is not None
        and not ownership.can_own(db, tenant_id=offer.tenant_id, user_id=offer.owner_user_id)
    ):
        ownership.apply_owner(offer, ownership.no_owner())
    offer.updated_by = actor_id
    offer.version += 1
    db.flush()
    # ADR-115: what became of the car while the offer was closed — another price, or gone from
    # stock (KAN-926) — is flagged now (Stock's events flagged open deals only meanwhile).
    flag_reopened_deal(db, deal=offer, reason="sales.offer.reopened")
    refresh_reopened_deal(db, deal=offer, reason="sales.offer.reopened")  # KAN-1067

    record_audit_event(
        db,
        entity_type="sales_offer",
        entity_id=offer.id,
        tenant_id=offer.tenant_id,
        action="sales_offer_reopened",
        actor_id=actor_id,
        before=before,
        after={"status": restored.value},
    )
    publish(
        db,
        OutboxEvent(
            event_type="sales.offer.reopened",
            tenant_id=offer.tenant_id,
            producer=_EVENT_PRODUCER,
            aggregate_type="sales_offer",
            aggregate_id=offer.id,
            payload={**offer_envelope(offer), "status": restored.value},
        ),
    )
    upsert_deal_projection(db, offer=offer)
    db.commit()
    db.refresh(offer)
    return offer


def delete_offer(db: Session, *, offer: SalesOffer, actor_id: uuid.UUID | None) -> None:
    """KAN-928 PR-2 (FR-S-10, «Löschen», soft delete): only a cancelled offer,
    and only one no contract was made from — a contract, cancelled or not, is
    kept for ten years and names its offer, so that offer stays with it. The
    row is kept (retention, PRD-Sales v2 §Data protection) with `deleted_at`;
    every read answers 404 and its Sales list row goes. Audited;
    `sales.offer.deleted` states it."""

    _require_cancelled(offer, action="deleted")
    contract_number = db.scalar(
        select(SalesContract.contract_number)
        .where(SalesContract.tenant_id == offer.tenant_id, SalesContract.offer_id == offer.id)
        .order_by(SalesContract.created_at.desc())
        .limit(1)
    )
    if contract_number is not None:
        raise ConflictError(
            f"{offer.named} has contract {contract_number} — an offer a contract was made from is kept with it.",
            details={"reason": "offer_has_contract_record", "contractNumber": contract_number},
        )

    offer.deleted_at = utcnow()
    offer.updated_by = actor_id
    offer.version += 1
    db.flush()

    record_audit_event(
        db,
        entity_type="sales_offer",
        entity_id=offer.id,
        tenant_id=offer.tenant_id,
        action="sales_offer_deleted",
        actor_id=actor_id,
        before={"deletedAt": None},
        after={"deletedAt": offer.deleted_at.isoformat()},
    )
    publish(
        db,
        OutboxEvent(
            event_type="sales.offer.deleted",
            tenant_id=offer.tenant_id,
            producer=_EVENT_PRODUCER,
            aggregate_type="sales_offer",
            aggregate_id=offer.id,
            payload=offer_envelope(offer),
        ),
    )
    remove_deal_projection(db, offer=offer)
    db.commit()


def list_offers(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    contact_id: uuid.UUID | None = None,
    stock_item_id: uuid.UUID | None = None,
    updated_since: dt.datetime | None = None,
    params: SortPageParams,
) -> tuple[list[SalesOffer], str | None, int, bool]:
    """Never a draft (KAN-1695; Anto, 27.12.2026): not on the contact, not on the stock car. Whoever
    started one or is responsible for it is offered it again on a new offer (`recent_drafts.py`)."""

    stmt = select(SalesOffer).where(
        SalesOffer.tenant_id == tenant_id, SalesOffer.deleted_at.is_(None), SalesOffer.status != OfferStatus.DRAFT
    )
    if contact_id is not None:
        stmt = stmt.where(SalesOffer.contact_id == contact_id)
    # KAN-927 (FR-I-10, FR-S-14): the stock car's «Offerten & Verträge» tab.
    if stock_item_id is not None:
        stmt = stmt.where(SalesOffer.stock_item_id == stock_item_id)
    # KAN-1054 (FR-S-18): the incremental-sync filter.
    if updated_since is not None:
        stmt = stmt.where(updated_since_clause(SalesOffer.updated_at, updated_since))
    total, total_is_estimate = count_capped(db, stmt, threshold=get_settings().count_exact_threshold)
    stmt = paginate_query_sorted(stmt, model=SalesOffer, params=params)
    rows = list(db.scalars(stmt).all())
    items, next_cursor = build_page_for_sort(rows, params)
    return items, next_cursor, total, total_is_estimate
