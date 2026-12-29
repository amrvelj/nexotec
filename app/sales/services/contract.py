"""SalesContract service layer. Creation (PR-1) and confirmation/lifecycle
(PR-6: pending -> confirmed, the reservation call via a dedicated
session — ADR-047 Pattern B — and the two distinct events) live together
here.
"""

import copy
import datetime as dt
import logging
import uuid
from collections.abc import Callable, Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.contact.public import ContactLifecycleStatus, get_contact_or_404, has_usable_domicile_address
from app.core.audit import record_audit_event
from app.core.base import utcnow
from app.core.config import get_settings
from app.core.errors import ConflictError, NotFoundError
from app.core.outbox import OutboxEvent, publish
from app.core.pagination import SortPageParams, count_capped, paginate_query_sorted
from app.core.sorting import build_page_for_sort
from app.core.updated_since import updated_since_clause
from app.db import SessionLocal
from app.inventory.public import release, reserve_for_contract
from app.sales.models.contract import ContractStatus, FinancingKind, SalesContract, TradeInReceivedSource
from app.sales.models.line_item import SalesLineItem
from app.sales.models.offer import OfferStatus, SalesOffer
from app.sales.models.version import VersionKind
from app.sales.schemas.contract import ContractUpdate
from app.sales.services import contract_plate, contract_terms, ownership, trade_in_arrival
from app.sales.services.car_facts import bring_car_facts_up_to_date
from app.sales.services.configuration_reference import (
    publish_held_configurations,
    publish_trade_in_vehicle_linked,
)
from app.sales.services.contact_attach_lock import lock_contact_for_attach
from app.sales.services.contract_compensation import ConfirmationIds, compensate_confirmation
from app.sales.services.contract_completeness import (
    is_priced_without_inputs,
    require_brand_and_model_for_stock,
    require_complete,
)
from app.sales.services.contract_deposit import require_valid_deposit
from app.sales.services.contract_document import (
    require_printable,
    write_document_at_creation,
    write_document_at_signing,
)
from app.sales.services.contract_events import confirmed_payload, contract_envelope, stock_item_named
from app.sales.services.contract_handover import handover_of, write_handover
from app.sales.services.contract_registration import mode_of, points_of, registration_of
from app.sales.services.contract_registration_edit import enter_plate
from app.sales.services.deal_editing import apply_vehicle_and_pricing_changes, financing_of
from app.sales.services.deal_margin import fix_margin, refresh_freed_offer
from app.sales.services.deal_projection import upsert_deal_projection
from app.sales.services.invoice_handover import HandoverPlate, handover_payload, now, swiss_day
from app.sales.services.numbering import allocate_contract_number, take_offer_number
from app.sales.services.offer import apply_contact_change, refuse_unattachable_contact, resolve_contact_label
from app.sales.services.priced_deal import has_trade_in, refresh_offer_or_404, require_editable, require_pending
from app.sales.services.pricing import apply_margin
from app.sales.services.trade_in import bring_trade_in_facts_up_to_date
from app.sales.services.valuation_carry import commit_carrying, record_signed_after_commit, release_after_cancel
from app.sales.services.vehicle_change import refuse_removed_vehicle
from app.sales.services.versions import actor_label, record_contract_version
from app.valuation.public import consume_valuation_for_contract

_EVENT_PRODUCER = "sales"

logger = logging.getLogger(__name__)


def get_contract_or_404(
    db: Session, tenant_id: uuid.UUID, contract_id: uuid.UUID, *, for_update: bool = False
) -> SalesContract:
    """`for_update` (KAN-288) locks the row until the caller commits: every
    route that changes a contract loads it this way, so an edit and a
    confirmation of the same contract run one after the other. Without it,
    an edit that read the contract while pending could write after it was
    signed (the If-Match check compares the version as read, not as
    written) and rewrite a frozen price behind the confirmed event. The
    lock is Postgres's row lock, taken in the request's own session; the
    cross-context calls confirmation makes run on sessions of their own and
    never touch this row."""

    stmt = select(SalesContract).where(SalesContract.id == contract_id, SalesContract.tenant_id == tenant_id)
    if for_update:
        stmt = stmt.with_for_update()
    contract = db.scalar(stmt)
    if contract is None:
        raise NotFoundError(f"Contract {contract_id} was not found.")
    return contract


def create_contract(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    offer: SalesOffer | None,
    actor_id: uuid.UUID | None,
    contact_id: uuid.UUID | None = None,
    group_id: uuid.UUID | None = None,
    stock_item_id: uuid.UUID | None = None,
    vehicle_label: str | None = None,
    session_factory: Callable[[], Session] | None = None,
) -> SalesContract:
    """`offer=None, contact_id=None` — a contract with neither — is refused
    at the API since KAN-276 (Anto, 2026-10-11: "no empty contracts";
    `ContractCreate`'s validator); tests still build one here to set up a
    pending contract with no buyer, the state a contract from a contact-less
    offer is in. `offer` set is «Vertrag erstellen» on an open
    offer — its page's primary action and the Sales list's offer row menu
    (KAN-921) — which denormalizes the offer's number as lineage and copies
    its working fields across — the confirmed reference prototype's own
    "C-001195 ← O-003216" header. A cancelled offer is closed and makes no
    contract (409 `offer_cancelled`, KAN-921).

    `contact_id` set (KAN-58) is the contact→contract entry point — "New
    contract" on the contact's own row menu / 360 overflow / offers-and-
    contracts tab: a direct contract with no offer and no vehicle, just a
    known contact. Mutually exclusive with `offer` (`ContractCreate`'s own
    validator enforces this; not re-checked here) and requires `group_id`
    to resolve the contact. Only a `do_not_contact` or a merged contact
    refuses at this point (`refuse_unattachable_contact`: ADR-065/FR-21 and
    KAN-656 — the same attach-time guard `update_offer` uses for offers); a
    credit block and D-20's missing-address gate stay
    confirm-time-only refusals (KAN-55), because creating, like quoting,
    commits nobody.

    `stock_item_id` set (KAN-307, Anto 2026-10-12) is "Vertrag erstellen"
    on a stock car: the contract starts with that car, applied through the
    same Path A edit as the contract's own PATCH (`deal_editing`), in this
    transaction, so a car that cannot be read (404) leaves no contract
    behind. The buyer is then picked inside the pending contract
    (`ContractUpdate.contact_id`), as on an offer; confirmation refuses a
    contract without one.
    Mutually exclusive with `offer` and `contact_id` (`ContractCreate`).
    """

    contact = None
    if contact_id is not None:
        if group_id is None:
            raise ValueError("create_contract(contact_id=...) requires group_id.")
        lock_contact_for_attach(db, contact_id)  # KAN-657, before any row lock of this transaction
        contact = get_contact_or_404(db, group_id, contact_id)
        refuse_unattachable_contact(db, contact=contact, group_id=group_id, host="a contract")

    if offer is not None:
        # KAN-147 — one live contract per offer: a second one would sell the
        # same deal twice, and for a legacy sale's synthesised offer it would
        # hand a sale the old system invoiced to invoicing again. The offer's
        # row lock serialises two concurrent creations; a cancelled contract
        # frees the offer for a new one. Re-read under the lock, so the
        # contract copies the offer as committed (a contact merge since the
        # caller loaded it included), not the caller's stale object. The flush
        # first keeps a caller's own pending change to the offer, which a
        # refresh would otherwise discard.
        db.flush()
        refresh_offer_or_404(db, offer, lock=True)
        if offer.status == OfferStatus.CANCELLED:
            # KAN-921 — a cancelled offer is closed: no contract comes from
            # it. Checked under the lock and before a number is allocated.
            raise ConflictError(
                f"{offer.named} is cancelled; no contract can be made from it.",
                details={"reason": "offer_cancelled", "offerNumber": offer.offer_number},
            )
        live = db.scalar(
            select(SalesContract.contract_number)
            .where(
                SalesContract.tenant_id == tenant_id,
                SalesContract.offer_id == offer.id,
                SalesContract.status != ContractStatus.CANCELLED,
            )
            .limit(1)
        )
        if live is not None:
            raise ConflictError(
                f"{offer.named} already has contract {live}; only a cancelled contract frees an offer.",
                details={"reason": "offer_already_contracted", "contractNumber": live},
            )
        # KAN-1695 (ADR-507): a contract made straight from a draft ends it, so the offer takes
        # its number here, under the lock above; the contract names it.
        take_offer_number(db, offer)

    contract = SalesContract(
        tenant_id=tenant_id,
        contract_number=allocate_contract_number(db, tenant_id),
        offer_id=offer.id if offer is not None else None,
        offer_number=offer.offer_number if offer is not None else None,
        contact_id=offer.contact_id if offer is not None else (contact.id if contact is not None else None),
        contact_label=(
            offer.contact_label
            if offer is not None
            else resolve_contact_label(contact)
            if contact is not None
            else None
        ),
        contact_locality=offer.contact_locality if offer is not None else None,
        contact_denorm_refreshed_at=(
            offer.contact_denorm_refreshed_at if offer is not None else utcnow() if contact is not None else None
        ),
        contact_language=(
            offer.contact_language if offer is not None else contact.language.value if contact is not None else None
        ),
        vehicle_source=offer.vehicle_source if offer is not None else None,
        stock_item_id=offer.stock_item_id if offer is not None else None,
        stock_item_label=offer.stock_item_label if offer is not None else None,
        stock_item_denorm_refreshed_at=offer.stock_item_denorm_refreshed_at if offer is not None else None,
        vehicle_label=offer.vehicle_label if offer is not None else None,
        manual_vehicle_condition=offer.manual_vehicle_condition if offer is not None else None,
        # KAN-67 (ADR-083) — the pricing inputs travel with the figures, so
        # the contract can be edited while pending through the same build-up.
        manual_base_price=offer.manual_base_price if offer is not None else None,
        vehicle_snapshot=copy.deepcopy(offer.vehicle_snapshot) if offer is not None else None,
        vehicle_snapshot_frozen_at=offer.vehicle_snapshot_frozen_at if offer is not None else None,
        # KAN-553: the offer's frozen car comes with what Stock changed since.
        vehicle_changed_at=offer.vehicle_changed_at if offer is not None else None,
        vehicle_changed_fields=list(offer.vehicle_changed_fields or []) or None if offer is not None else None,
        # KAN-926: and with the notice that Stock deleted it.
        vehicle_removed_from_stock_at=offer.vehicle_removed_from_stock_at if offer is not None else None,
        vehicle_change_dismissed_at=offer.vehicle_change_dismissed_at if offer is not None else None,
        vehicle_change_dismissed_prices=(
            dict(offer.vehicle_change_dismissed_prices)
            if offer is not None and offer.vehicle_change_dismissed_prices
            else None
        ),
        discount_type=offer.discount_type if offer is not None else None,
        discount_value=offer.discount_value if offer is not None else None,
        total_before_discount=offer.total_before_discount if offer is not None else None,
        cost_basis=offer.cost_basis if offer is not None else None,
        configuration_id=offer.configuration_id if offer is not None else None,
        configuration_label=offer.configuration_label if offer is not None else None,
        configuration_label_refreshed_at=offer.configuration_label_refreshed_at if offer is not None else None,
        base_price=offer.base_price if offer is not None else None,
        options_total=offer.options_total if offer is not None else None,
        list_price=offer.list_price if offer is not None else None,
        accessories_total=offer.accessories_total if offer is not None else None,
        discount_amount=offer.discount_amount if offer is not None else None,
        gross_price=offer.gross_price if offer is not None else None,
        margin=offer.margin if offer is not None else None,
        trade_in_vehicle_id=offer.trade_in_vehicle_id if offer is not None else None,
        trade_in_label=offer.trade_in_label if offer is not None else None,
        trade_in_vin=offer.trade_in_vin if offer is not None else None,
        trade_in_first_registration=offer.trade_in_first_registration if offer is not None else None,
        trade_in_mileage=offer.trade_in_mileage if offer is not None else None,
        trade_in_configuration_id=offer.trade_in_configuration_id if offer is not None else None,
        trade_in_configuration_label_refreshed_at=(
            offer.trade_in_configuration_label_refreshed_at if offer is not None else None
        ),
        trade_in_valuation_id=offer.trade_in_valuation_id if offer is not None else None,
        trade_in_value=offer.trade_in_value if offer is not None else None,
        trade_in_purchase_price=offer.trade_in_purchase_price if offer is not None else None,
        payable=offer.payable if offer is not None else None,
        # KAN-943: the offer's leasing figures travel with it, and the
        # contract's financing follows them (deal_editing.financing_of).
        leasing_down_payment=offer.leasing_down_payment if offer is not None else None,
        leasing_term_months=offer.leasing_term_months if offer is not None else None,
        leasing_km_per_year=offer.leasing_km_per_year if offer is not None else None,
        financing=financing_of(offer) if offer is not None else FinancingKind.CASH,
        created_by=actor_id,
        updated_by=actor_id,
        # KAN-200: the responsible seller travels from the offer while they
        # may still hold an open deal; a contract started directly — or from
        # an offer whose seller has left — belongs to whoever started it.
        **(
            ownership.inherited_owner(db, tenant_id=tenant_id, offer=offer, actor_id=actor_id)
            if offer is not None
            else ownership.default_owner(db, tenant_id=tenant_id, actor_id=actor_id)
        ),
    )
    db.add(contract)
    db.flush()
    if offer is not None:
        _copy_line_items(db, offer=offer, contract=contract)
        if contract.vehicle_snapshot is not None:
            # KAN-1327: the price travels from the offer, the cost does not —
            # a sent offer may be older than the car's purchase.
            apply_margin(db, deal=contract)
    if stock_item_id is not None:
        apply_vehicle_and_pricing_changes(
            db,
            deal=contract,
            changes={"vehicle_source": "stock", "stock_item_id": stock_item_id, "vehicle_label": vehicle_label},
            actor_id=actor_id,
            host="contract",
        )

    publish(
        db,
        OutboxEvent(
            event_type="sales.contract.created",
            tenant_id=tenant_id,
            producer=_EVENT_PRODUCER,
            aggregate_type="sales_contract",
            aggregate_id=contract.id,
            payload={
                **contract_envelope(contract),
                "offerId": str(offer.id) if offer is not None else None,
                "contactId": str(contract.contact_id) if contract.contact_id is not None else None,
            },
        ),
    )
    # KAN-270: a contract from an offer holds the offer's configurations too.
    publish_held_configurations(db, deal=contract)
    publish_trade_in_vehicle_linked(db, deal=contract)  # KAN-1339
    write_document_at_creation(db, contract=contract, actor_id=actor_id)  # KAN-955
    upsert_deal_projection(db, contract=contract)
    # KAN-631: a contract from an offer carries the offer's trade-in
    # valuation — valuation records it before this commit.
    commit_carrying(
        db, contract=contract, previous_valuation_id=None, actor_id=actor_id, session_factory=session_factory
    )
    db.refresh(contract)
    return contract


def _copy_line_items(db: Session, *, offer: SalesOffer, contract: SalesContract) -> None:
    """KAN-67 — the offer's factory-option and accessory lines, as new rows
    owned by the contract (`contract_id`), so an edit of the pending
    contract rebuilds the price from the same lines the offer priced. The
    offer keeps its own rows: it stays the record of what was quoted."""

    rows = db.scalars(
        select(SalesLineItem).where(SalesLineItem.tenant_id == offer.tenant_id, SalesLineItem.offer_id == offer.id)
    ).all()
    for row in rows:
        db.add(
            SalesLineItem(
                tenant_id=contract.tenant_id,
                contract_id=contract.id,
                kind=row.kind,
                code=row.code,
                label=row.label,
                label_de=row.label_de,
                label_fr=row.label_fr,
                label_it=row.label_it,
                label_en=row.label_en,
                unit_price=row.unit_price,
                quantity=row.quantity,
                included=row.included,
                discount_type=row.discount_type,
                discount_value=row.discount_value,
                discount_resolved_amount=row.discount_resolved_amount,
                discount_suppressed_reason=row.discount_suppressed_reason,
                position=row.position,
            )
        )
    db.flush()


def update_contract(
    db: Session,
    *,
    contract: SalesContract,
    group_id: uuid.UUID,
    data: ContractUpdate,
    actor_id: uuid.UUID | None,
) -> SalesContract:
    """KAN-67 (ADR-083) — completes or adjusts a PENDING contract's vehicle
    and price, through the offer's own edit code (deal_editing), so the two
    can never price the same input differently. A confirmed contract is
    frozen (PRD-Sales v2: pricing "editable before confirmation, frozen on
    confirm"), a cancelled one closed: both refuse with
    `contract_not_pending`.

    An edit publishes no event — nothing outside Sales acts on a pending
    contract's figures, and the frozen ones travel in
    `sales.contract.confirmed`'s pricingSnapshot (ADR-046), as with an
    offer's autosave — except that a contract starting to hold a
    configuration id (Path B through deal_editing) publishes
    `sales.contract.configuration_attached` in this transaction, so Vehicle
    keeps a configuration a host took (KAN-270, `.claude/rules/events-worker.md`).
    The deal grid is re-projected in the same transaction.

    KAN-315 (Anto, 2026-10-12): a contract priced without inputs (KAN-67)
    is not editable, yet since KAN-307 it cannot be signed without a buyer —
    so one that has none may be given one. Contact only: that PATCH sets
    the buyer, bumps the version and touches no price figure; a buyer sent
    with any other field, an empty PATCH, and clearing or replacing a buyer
    it already has are still refused (`contract_priced_without_inputs`).
    KAN-405: a PATCH of the responsible seller alone is accepted on it too,
    and one of the warranty and payment line alone (KAN-1329).
    """

    changes = data.model_dump(exclude_unset=True)
    touches_no_price = is_priced_without_inputs(contract) and (
        # KAN-405 (Anto, 2026-10-28, option A): its price stands, but its
        # responsible seller may change, as on an open offer.
        changes.keys() == {"owner_user_id"}
        or _gives_a_buyer_only(contract, changes)
        # KAN-1329: it can still be signed, so its legal texts can be chosen.
        or (bool(changes) and changes.keys() <= contract_terms.CHOICE_FIELDS)
    )
    if touches_no_price:
        require_pending(contract)
    else:
        require_editable(db, contract)
    if "contact_id" in changes:
        # KAN-307 (ADR-083 amended): the buyer, as on the offer.
        apply_contact_change(
            db, deal=contract, group_id=group_id, contact_id=changes.pop("contact_id"), host="a contract"
        )
    if "owner_user_id" in changes:
        # KAN-200: the responsible seller, as on the offer.
        ownership.apply_owner(
            contract,
            ownership.resolve_owner_change(
                db, tenant_id=contract.tenant_id, owner_user_id=changes.pop("owner_user_id")
            ),
        )
    contract_terms.apply_choices(db, contract=contract, changes=changes)
    if touches_no_price:
        contract.updated_by = actor_id
        contract.version += 1
    else:
        apply_vehicle_and_pricing_changes(db, deal=contract, changes=changes, actor_id=actor_id, host="contract")
    upsert_deal_projection(db, contract=contract)
    db.commit()
    db.refresh(contract)
    return contract


def _gives_a_buyer_only(contract: SalesContract, changes: dict) -> bool:
    """The one write KAN-315 allows a contract priced without inputs: a
    buyer for a contract that has none, and nothing else in the request."""

    return (
        contract.contact_id is None
        and changes.keys() == {"contact_id"}
        and changes["contact_id"] is not None
    )


def confirm_contract(
    db: Session,
    *,
    contract: SalesContract,
    group_id: uuid.UUID,
    actor_id: uuid.UUID,
    session_factory: Callable[[], Session] = SessionLocal,
    delivery_date: dt.date | None = None,
) -> SalesContract:
    """The core of PR-6. Guards (ADR-065/S-D19), then — for a "stock"
    vehicle source only — reserve_for_contract() on a DEDICATED SHORT-LIVED
    SESSION (ADR-047 Pattern B): it ends in its own commit, and passing the
    request session while holding this function's own uncommitted writes
    would sweep them in on the ordinary path and silently violate the rule
    on any other. If this function's own transaction then fails, the
    reservation is released as a compensating action (never rolled back
    together with it — that would be the shared-transaction anti-pattern
    ADR-047 exists to forbid).

    A trade-in valuation is consumed first (KAN-101), on its own short-lived
    session for the same reason, before the reservation. Several contracts
    may carry one valuation (Anto, 2026-09-29), so an already-used one is
    accepted; one past its validity refuses the confirmation before anything
    is reserved. If the reservation is then refused, "used" is reverted as below.
    If this function's own transaction fails, "used" is reverted only when
    this call set it and no other signed contract carries the valuation.
    Cancelling a signed contract never reverts it (ADR-066).

    `session_factory` defaults to the real `app.db.SessionLocal` (bound to
    the app's own configured database) — overridden only by tests, which
    run against a separate test-only engine and therefore need their own
    session factory rather than the production one.
    """

    if contract.status != ContractStatus.PENDING:
        raise ConflictError(
            f"Contract {contract.contract_number} cannot be confirmed from status '{contract.status.value}'.",
            details={"reason": "bad_status", "status": contract.status.value},
        )

    # One refusal path, ordered prohibitions-then-missing-field: a contact
    # the dealership may not contact, then one it may not extend credit to,
    # then one whose address it does not have (D-20 / KAN-55). Each carries a
    # machine-readable `details.reason` so the UI can localise the refusal —
    # the messages themselves are English (there is no backend i18n layer).
    if contract.contact_id is not None:
        contact = get_contact_or_404(db, group_id, contract.contact_id)
        if contact.lifecycle_status == ContactLifecycleStatus.DO_NOT_CONTACT:
            raise ConflictError(
                f"Contact is do-not-contact — contract {contract.contract_number} cannot be confirmed.",
                details={"reason": "do_not_contact"},
            )
        if contact.credit_block:
            raise ConflictError(
                f"Contact has a credit block ({contact.credit_block_reason}) — contract "
                f"{contract.contract_number} cannot be confirmed.",
                details={"reason": "credit_block", "creditBlockReason": contact.credit_block_reason},
            )
        if not has_usable_domicile_address(db, contact_id=contact.id):
            # D-20 (ruled 2026-09-07): the address stays optional at
            # creation and is gated here instead — the one moment it is
            # genuinely needed. Same shape as the credit-block refusal
            # (Sales FR-S-24). An offer is never blocked. "Usable" is the
            # FR-03 definition, single-sourced in contact.public.
            raise ConflictError(
                f"Contact has no usable address — contract {contract.contract_number} cannot be "
                f"confirmed. Add a current domicile address to the contact record first.",
                details={"reason": "missing_address"},
            )
    else:
        # KAN-307 (Anto, 2026-10-12): a contract is never signed without a
        # buyer. A contract started from a car, or from an offer that had
        # no contact, gets one in its own PATCH first.
        raise ConflictError(
            f"Contract {contract.contract_number} has no contact — cannot be confirmed. Choose the buyer first.",
            details={"reason": "missing_contact"},
        )

    # KAN-66 (G-67) — the contact->contract entry point (KAN-58) creates a
    # contract with no offer and therefore no vehicle or price at all; until
    # now nothing stopped that shell from being signed as-is. Mirrors the
    # offer side's own completeness gate (compute_containers: pricing
    # can never be "complete" without a vehicle first) rather than inventing
    # a new rule. Checked after the contact prohibitions/address above, for
    # the same "pointless to fix first" reason those are checked in that
    # order: a blocked or address-less contact refuses regardless of what
    # the contract is for, so that is named first when both are true.
    # KAN-67: the one definition, shared with contract document generation.
    require_complete(contract, action="confirmed")
    # KAN-926: before the valuation is used. A deletion Sales has not heard of yet is refused by the
    # reservation below, with the same reason.
    refuse_removed_vehicle(contract)
    require_brand_and_model_for_stock(db, contract)  # KAN-955
    # KAN-1376 (HO-02, H-1): the deposit's limit and its due day, again, before anything is reserved.
    require_valid_deposit(contract)
    # KAN-955, KAN-1329: a document or a legal text that cannot print refuses before any call below.
    require_printable(db, contract)

    # Plain values for the compensating actions: after db.rollback() the
    # contract's attributes are expired, and reloading them could itself fail
    # and hide why the confirmation failed.
    ids = ConfirmationIds(
        tenant_id=contract.tenant_id, contract_id=contract.id, valuation_id=contract.trade_in_valuation_id
    )

    # KAN-101 — the trade-in valuation is consumed BEFORE the reservation,
    # so a refused or failed valuation call never leaves a reservation to
    # undo. A retry after a compensated commit failure reuses the same key;
    # reserve_for_contract answers it from the item, so the retry reserves
    # the car again rather than replaying the released reservation (KAN-114).
    valuation_newly_used = False
    if contract.trade_in_valuation_id is not None:
        short_lived = session_factory()
        try:
            valuation_newly_used = consume_valuation_for_contract(
                short_lived,
                tenant_id=contract.tenant_id,
                valuation_id=contract.trade_in_valuation_id,
                contract_id=contract.id,
                contract_label=contract.contract_number,
                actor_id=actor_id,
            )
        except ConflictError as exc:
            if (exc.details or {}).get("reason") == "valuation_expired":
                raise ConflictError(
                    f"The trade-in valuation of contract {contract.contract_number} has expired, so the "
                    f"contract cannot be confirmed. Cancel it and create a new contract from an offer with a "
                    f"current valuation.",
                    details={
                        "reason": "trade_in_valuation_expired",
                        "valuationId": str(contract.trade_in_valuation_id),
                    },
                ) from exc
            raise
        finally:
            short_lived.close()

    reservation_id: uuid.UUID | None = None
    if contract.vehicle_source == "stock" and contract.stock_item_id is not None:
        short_lived = session_factory()
        try:
            result = reserve_for_contract(
                short_lived,
                tenant_id=contract.tenant_id,
                stock_item_id=contract.stock_item_id,
                contract_id=contract.id,
                idempotency_key=f"sales.contract.confirm:{contract.id}",
            )
        except Exception:
            # End both transactions first (KAN-192). The refused reservation
            # may still hold the stock item's row lock, and this request
            # holds the contract's, which the compensation takes on its own
            # session: kept, either one could leave the compensation waiting
            # on this request — directly, or through a second confirmation
            # of the same contract queued on the contract and then on the
            # item — and Postgres cannot see that wait to break it.
            short_lived.close()
            db.rollback()
            compensate_confirmation(
                ids,
                reservation_id=None,
                valuation_newly_used=valuation_newly_used,
                actor_id=actor_id,
                session_factory=session_factory,
            )
            raise
        finally:
            short_lived.close()
        reservation_id = uuid.UUID(result["reservationId"])

    try:
        # KAN-1329: what is signed names the car as it is known now (a VIN that arrived since the
        # freeze); snapshot keys only, no price.
        bring_car_facts_up_to_date(db, deal=contract)
        bring_trade_in_facts_up_to_date(db, deal=contract)  # KAN-1621: and the trade-in car
        if delivery_date is not None:
            # KAN-1563 (Anto, 24.12.2026, A): «Vertrag bestätigen» may name the agreed delivery day;
            # it fills the handover row beside the contract (ADR-408 (1)) in the signing's own
            # transaction, so the deal row projected below already carries it.
            write_handover(
                db,
                contract=contract,
                handover=handover_of(db, contract, for_update=True),
                delivery_date=delivery_date,
                delivery_time=None,
                delivery_tentative=False,
                actor_id=actor_id,
            )
        # KAN-955: the signed contract's document says what was signed. After the handover, so it
        # is judged, and printed, with the day agreed at the signing; before the status, because
        # its legal texts are rendered while it is pending (KAN-1329: the words that are signed).
        signed_paper = write_document_at_signing(db, contract=contract, actor_id=actor_id)
        contract.status = ContractStatus.CONFIRMED
        contract.signed_at = utcnow()
        contract.reservation_id = reservation_id
        contract.updated_by = actor_id
        contract.version += 1
        db.flush()
        # FR-S-13 (KAN-928 PR-3): signing freezes the contract and writes its final version.
        # KAN-1623: and the address the buyer signed at, which a signed contract prints from then on.
        record_contract_version(
            db, contract=contract, actor_id=actor_id, kind=VersionKind.CONFIRMED, terms=signed_paper.terms,
            buyer_address=signed_paper.buyer_address,
        )

        publish(
            db,
            OutboxEvent(
                event_type="sales.contract.confirmed",
                tenant_id=contract.tenant_id,
                producer=_EVENT_PRODUCER,
                aggregate_type="sales_contract",
                aggregate_id=contract.id,
                payload=confirmed_payload(contract),
            ),
        )
        upsert_deal_projection(db, contract=contract)
        db.commit()
    except Exception:
        db.rollback()
        compensate_confirmation(
            ids,
            reservation_id=reservation_id,
            valuation_newly_used=valuation_newly_used,
            actor_id=actor_id,
            session_factory=session_factory,
        )
        raise

    if ids.valuation_id is not None and contract.signed_at is not None:
        # KAN-631: signed on its valuation — told after the signing committed.
        record_signed_after_commit(
            session_factory,
            tenant_id=ids.tenant_id,
            valuation_id=ids.valuation_id,
            contract_id=ids.contract_id,
            contract_label=contract.contract_number,
            signed_at=contract.signed_at,
            actor_id=actor_id,
            # KAN-928: a signed contract always has its buyer (missing_contact).
            buyer_contact_id=contract.contact_id,
            buyer_contact_label=contract.contact_label,
        )
    db.refresh(contract)
    return contract


def request_invoice(
    db: Session,
    *,
    contract: SalesContract,
    actor_id: uuid.UUID | None,
    group_id: uuid.UUID,
    plate: HandoverPlate | None = None,
    move_from: Sequence[tuple[uuid.UUID, int]] = (),
    session_factory: Callable[[], Session] = SessionLocal,
) -> SalesContract:
    """ADR-046 — a genuinely distinct event from `sales.contract.confirmed`,
    never the same name for both moments. Emitted at hand-off, not at
    signature; does not change the contract's status (INVOICED is
    finance's own trigger, WP-9+).

    The purchase gate (Anto, 2026-10-04; ADR-052, FR-I-12): the dealership
    cannot invoice a vehicle it has not bought. Confirmation is NOT gated —
    a contract may be signed and the car reserved before the purchase
    (PRD-Stock K-12). `is_invoiceable` is derived from the local replica
    in the query that loaded the contract — no call to Stock. A manually
    configured vehicle is refused too: confirmation makes it a pipeline
    stock item Sales is not told about, so Sales cannot see its purchase.

    A contract migrated from the legacy `transaction` table is refused
    whatever its purchase (Anto, 2026-10-10; KAN-147, ADR-050): the old
    system invoiced it, and a second invoice would break the gapless
    numbering's meaning (ADR-032). It stays CONFIRMED as migrated.

    KAN-523, KAN-1379 — the car leaves with the plate of its registration
    (`contract_plate.py`). `plate` is one typed in this step while that list
    has none; `move_from` answers about the other car a plate is on. A plate
    without «eingelöst am» is the car's from today, stated in its own event; a
    plate the register would refuse is refused here and nothing is written.
    The request is audited — whether a plate goes with it, never its value.

    KAN-539 (Anto, 2026-11-03, option A) — once per contract. The request
    stamps `invoice_requested_at` and bumps the version in the transaction
    that writes the outbox row. A second request is refused before anything
    is written: from a screen read before the first (another tab) by the
    stale If-Match (409, current version), from one with the current
    version by 409 `invoice_already_requested`. Finance never gets two
    triggers for one sale, and the car never gets a second plate from a
    repeat. The route holds the contract's row lock (`for_update`), so two
    concurrent requests run one after the other and the second sees both.

    KAN-1067 (Anto, 2026-12-15, option 1; ADR-434): the margin follows
    the car's cost until here and is fixed here (`deal_margin.fix_margin`).
    """

    if contract.status != ContractStatus.CONFIRMED:
        raise ConflictError(
            f"Contract {contract.contract_number} cannot request invoicing from status '{contract.status.value}'."
        )
    if contract.invoice_requested_at is not None:
        raise ConflictError(
            f"Invoicing of contract {contract.contract_number} was already requested "
            f"on {contract.invoice_requested_at.isoformat()}.",
            details={
                "reason": "invoice_already_requested",
                "invoiceRequestedAt": contract.invoice_requested_at.isoformat(),
            },
        )
    if contract.legacy_transaction_id is not None:
        raise ConflictError(
            f"Contract {contract.contract_number} was migrated from the legacy system, which invoiced it — "
            f"it cannot be invoiced again.",
            details={"reason": "legacy_sale"},
        )
    db.refresh(contract, ["is_invoiceable"])  # as of now, not as of when the caller loaded it
    if not contract.is_invoiceable:
        raise ConflictError(
            f"The vehicle of contract {contract.contract_number} has not been purchased yet — it cannot be "
            f"invoiced until Stock has booked its purchase.",
            details={"reason": "vehicle_not_purchased"},
        )

    requested_at = now()
    requested_on = swiss_day(requested_at)
    points, mode = points_of(db, contract), mode_of(registration_of(db, contract))
    typed = plate is not None and enter_plate(
        db, contract=contract, points=points, mode=mode, typed=plate, actor_id=actor_id
    )
    carried = contract_plate.state_plate(
        db,
        contract=contract,
        mode=mode,
        points=points,
        group_id=group_id,
        actor_id=actor_id,
        move_from=move_from or (plate.move_from if plate is not None else ()),
        typed=typed,
        requested_at=requested_at,
        session_factory=session_factory,
    )
    record_audit_event(
        db,
        entity_type="sales_contract",
        entity_id=contract.id,
        tenant_id=contract.tenant_id,
        action="invoice_requested",
        actor_id=actor_id,
        after={
            "deliveryDate": contract.delivery_date.isoformat() if contract.delivery_date else None,
            "requestedOn": requested_on.isoformat(),
            "withPlate": carried is not None,
        },
    )
    contract.invoice_requested_at = requested_at
    # KAN-1067: the margin is fixed here, on the cost as Stock has it now.
    fix_margin(db, contract=contract, at=contract.invoice_requested_at, actor_id=actor_id)
    # KAN-1176: who asked, by the name as it stood — shown in the contract's header.
    contract.invoice_requested_by = actor_id
    contract.invoice_requested_by_label = actor_label(db, actor_id)
    if has_trade_in(contract) and contract.trade_in_received_at is None:
        # KAN-1566 (FR-S-33): the trade-in is in the house at the latest now; this refuses nothing.
        trade_in_arrival.note(
            db,
            contract=contract,
            source=TradeInReceivedSource.INVOICE_REQUEST,
            at=contract.invoice_requested_at,
            actor_id=actor_id,
        )
    contract.updated_by = actor_id
    contract.version += 1
    publish(
        db,
        OutboxEvent(
            event_type="sales.contract.invoice_requested",
            tenant_id=contract.tenant_id,
            producer=_EVENT_PRODUCER,
            aggregate_type="sales_contract",
            aggregate_id=contract.id,
            payload={
                **contract_envelope(contract),
                **stock_item_named(contract),
                "grossPrice": str(contract.gross_price) if contract.gross_price is not None else None,
                "deliveryDate": contract.delivery_date.isoformat() if contract.delivery_date else None,
                **handover_payload(group_id=group_id, actor_id=actor_id, requested_on=requested_on),
            },
        ),
    )
    db.commit()
    db.refresh(contract)
    return contract


def cancel_contract(
    db: Session,
    *,
    contract: SalesContract,
    reason: str,
    actor_id: uuid.UUID | None,
    session_factory: Callable[[], Session] = SessionLocal,
) -> SalesContract:
    """PENDING or CONFIRMED can both be cancelled — CONFIRMED additionally
    releases the stock reservation first (Pattern B, dedicated session,
    same reasoning as confirm_contract's own reserve_for_contract() call).
    A contract migrated from the legacy system is refused (KAN-147).
    A manual configuration has no reservation_id here: Stock reserved its
    pipeline item itself and releases it on `sales.contract.cancelled`
    (KAN-158).
    """

    if contract.status not in (ContractStatus.PENDING, ContractStatus.CONFIRMED):
        raise ConflictError(
            f"Contract {contract.contract_number} cannot be cancelled from status '{contract.status.value}'.",
            details={"status": contract.status.value},
        )
    if contract.legacy_transaction_id is not None:
        # KAN-147 — a legacy sale is history (ADR-050): cancelling it would
        # publish a years-old sale as today's business and free its offer
        # for a second contract.
        raise ConflictError(
            f"Contract {contract.contract_number} was migrated from the legacy system — it cannot be cancelled.",
            details={"reason": "legacy_sale"},
        )

    if contract.status == ContractStatus.CONFIRMED and contract.reservation_id is not None:
        short_lived = session_factory()
        try:
            release(
                short_lived,
                tenant_id=contract.tenant_id,
                reservation_id=contract.reservation_id,
                idempotency_key=f"sales.contract.cancel:{contract.id}",
            )
        except NotFoundError:
            # KAN-114 — a contract confirmed before that fix may point at a
            # reservation its own compensation already released. Nothing is
            # left to release under that id, and Stock's cancellation
            # consumer still releases whatever this contract holds (KAN-158),
            # so the cancellation goes ahead rather than 404ing.
            logger.warning(
                "contract_cancel_reservation_already_released",
                extra={"contractId": str(contract.id), "reservationId": str(contract.reservation_id)},
            )
        finally:
            short_lived.close()

    # KAN-631: a pending contract's cancel frees its valuation; a signed one
    # stays signed on it (ADR-066).
    released_valuation_id = contract.trade_in_valuation_id if contract.status == ContractStatus.PENDING else None
    contract.status = ContractStatus.CANCELLED
    contract.cancelled_reason = reason
    contract.updated_by = actor_id
    contract.version += 1
    db.flush()

    publish(
        db,
        OutboxEvent(
            event_type="sales.contract.cancelled",
            tenant_id=contract.tenant_id,
            producer=_EVENT_PRODUCER,
            aggregate_type="sales_contract",
            aggregate_id=contract.id,
            payload={**contract_envelope(contract), "reason": reason},
        ),
    )
    upsert_deal_projection(db, contract=contract)
    db.commit()
    if released_valuation_id is not None:
        release_after_cancel(
            session_factory,
            tenant_id=contract.tenant_id,
            valuation_id=released_valuation_id,
            contract_id=contract.id,
            actor_id=actor_id,
        )
    if contract.offer_id is not None and contract.signed_at is not None:
        # KAN-1067: the offer is work again and missed the costs of its signed time.
        refresh_freed_offer(db, tenant_id=contract.tenant_id, offer_id=contract.offer_id)
    db.refresh(contract)
    return contract


def list_contracts(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    contact_id: uuid.UUID | None = None,
    stock_item_id: uuid.UUID | None = None,
    number: str | None = None,
    updated_since: dt.datetime | None = None,
    params: SortPageParams,
) -> tuple[list[SalesContract], str | None, int, bool]:
    stmt = select(SalesContract).where(SalesContract.tenant_id == tenant_id)
    # KAN-1641: a contract by its whole number, whatever became of its deal's row.
    number = (number or "").strip()
    if number:
        stmt = stmt.where(func.lower(SalesContract.contract_number) == number.lower())
    if contact_id is not None:
        stmt = stmt.where(SalesContract.contact_id == contact_id)
    # KAN-927 (FR-I-10, FR-S-14): the stock car's «Offerten & Verträge» tab.
    if stock_item_id is not None:
        stmt = stmt.where(SalesContract.stock_item_id == stock_item_id)
    # KAN-1054 (FR-S-18): the incremental-sync filter.
    if updated_since is not None:
        stmt = stmt.where(updated_since_clause(SalesContract.updated_at, updated_since))
    total, total_is_estimate = count_capped(db, stmt, threshold=get_settings().count_exact_threshold)
    stmt = paginate_query_sorted(stmt, model=SalesContract, params=params)
    rows = list(db.scalars(stmt).all())
    items, next_cursor = build_page_for_sort(rows, params)
    return items, next_cursor, total, total_is_estimate
