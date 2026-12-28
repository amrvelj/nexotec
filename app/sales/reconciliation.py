"""Sales's outbound cross-context references (PR-2). Everything here is
read-only — see app.core.reconciliation for the mechanism.

Every cross-context id on sales_offer and sales_contract must resolve
(KAN-145): the dealership, the contact, stock item, trade-in vehicle,
trade-in valuation and configurations. A contract's reservation_id names no
row of its own — it is the stock item's active_reservation_id, cleared when
the hold is released — so it is checked only while the contract is
confirmed: a signed contract whose car is no longer held for it could be
sold twice. So must every one on Sales' other tables (KAN-243): each row's
dealership, the deal projection's contact and the user who rendered a
document. Offer, contract and owner ids inside Sales are Sales' own.

Who wrote each row — created_by / updated_by on every table that has them —
must name a platform user, or be null for a system or legacy write
(KAN-243; Anto, 2026-10-12: everywhere). Those checks come from
app.platform.public.actor_reference_checks, one per column, for every
table in ACTOR_TABLES; tests/architecture/test_actor_columns_reconciled.py
fails when a table with those columns is missing from it.

Resolving on id is not enough where the target belongs to one dealership
(KAN-259): Sales reads a stock item, a configuration and a valuation only in
the deal's own dealership (is_invoiceable, reserve_for_contract,
get_configuration_for_host, the valuation stamp — valuations are
tenant-private, ADR-029), and a contact only in the dealership's group
(contacts are group-scoped, ADR-014). Each such reference is checked twice,
for two different defects: the ReferenceCheck reports an id that resolves to
nothing at all (orphan), the StateCheck one that resolves only outside the
deal's dealership or group (mismatch). The StateCheck asks for the target to
exist first, so a row is never reported by both.

The replica of Stock's purchase fact (KAN-100) is checked against Stock both
ways round, per dealership (KAN-145): each stock item Stock holds as purchased
(is_invoiceable) has its replica row in its own dealership — a purchase Sales
never learned of (an event lost, or a purchase written without one) would
otherwise leave the car un-invoiceable in Sales with no alarm — and each
replica row's item is purchased in Stock for that same dealership, or Sales
would invoice a car the dealership has not bought. Both match on tenant as
well as item because SalesContract.is_invoiceable does. A confirmed manual
configuration still not linked to its pipeline stock item (KAN-144) is
reported too, and so is a signed contract whose trade-in valuation is not
stamped «Verwendet» (KAN-115).

The deal grid's row is projected from its deal's live entity in the same
transaction as every write (deal_projection, KAN-408/KAN-409), so a row that
names another buyer, car, seller, number, status or document count than that entity — or has
the wrong shape: an offer's row while the offer has a live contract, a
cancelled contract's row while its offer is free again — is a defect the
projection missed, reported here (rule 10), never repaired.
"""

import datetime as dt
from collections.abc import Callable
from typing import Any

from sqlalchemy import ColumnElement, String, case, cast, func, or_, select
from sqlalchemy.orm import InstrumentedAttribute, Session

from app.contact.public import contact_exists, contact_in_group, contact_is_merged, contact_reference_check
from app.core.base import utcnow
from app.core.outbox_model import OutboxMessage
from app.core.reconciliation import ReconciliationRun, ReferenceCheck, RowsCheck, StateCheck, run_reconciliation
from app.inventory.public import (
    purchased_stock_item_check,
    stock_item_cost_known,
    stock_item_exists,
    stock_item_prices_moved,
    stock_item_reference_check,
    stock_item_reservation_exists,
    stock_item_was_deleted,
)
from app.platform.public import (
    NumberRangeDocumentType,
    actor_reference_checks,
    dealership_exists,
    dealership_group_of,
    dealership_reference_check,
    dealership_vat_rate_of,
    location_reference_check,
    number_known_to_range_check,
    user_is_deactivated,
    user_reference_check,
)
from app.sales.models.contract import SIGNED_STATUSES, ContractStatus, FinancingKind, SalesContract
from app.sales.models.contract_deposit_agreement import SalesContractDepositAgreement
from app.sales.models.contract_handover import SalesContractHandover
from app.sales.models.contract_registration import (
    RegistrationMode,
    RegistrationPointCode,
    RegistrationPointState,
    SalesContractRegistration,
    SalesContractRegistrationPoint,
)
from app.sales.models.deal import SalesDeal, SalesNumberSequence
from app.sales.models.document import DocumentOwnerType, SalesDocument
from app.sales.models.handover_trial import SalesHandoverTrialSample
from app.sales.models.line_item import SalesLineItem
from app.sales.models.offer import OfferStatus, SalesOffer
from app.sales.models.stock_item_purchase import SalesStockItemPurchase
from app.sales.models.version import SalesContractVersion, SalesOfferVersion
from app.sales.services.contract_registration import BUYER_CODES, GARAGE_CODES
from app.sales.services.deal_margin import cost_following_clause
from app.sales.services.ownership import offer_is_open
from app.valuation.public import (
    valuation_exists,
    valuation_not_used,
    valuation_reference_check,
)
from app.vehicle.public import (
    configuration_exists,
    configuration_reference_check,
    configuration_untaken,
    vehicle_reference_check,
)

CONTEXT = "sales"

# A fact is published in the same commit that makes it true and reaches Sales
# within outbox lag; only what is still missing after this long alarms.
_OUTBOX_LAG_GRACE = dt.timedelta(hours=1)

# Every Sales table with created_by / updated_by (KAN-243).
ACTOR_TABLES = (
    SalesOffer,
    SalesContract,
    SalesDeal,
    SalesLineItem,
    SalesDocument,
    SalesOfferVersion,
    SalesContractVersion,
    SalesContractHandover,
    SalesContractRegistration,
    SalesContractRegistrationPoint,
    SalesHandoverTrialSample,
)

_Deal = type[SalesOffer] | type[SalesContract]


def _configuration_in_another_dealership(deal: _Deal, column: InstrumentedAttribute[Any]) -> StateCheck:
    """KAN-259 — the deal's `column` names a configuration that exists, but
    none in the deal's own dealership, built from Vehicle's own EXISTS
    builders (KAN-123 step 6: `vehicle.public` hands out no mapped class). A
    configuration that does not exist at all is the id-only ReferenceCheck's
    finding, not this one's."""

    def where() -> ColumnElement[bool]:
        return configuration_exists(column, correlate=deal) & ~configuration_exists(
            column, tenant_id=deal.tenant_id, correlate=deal
        )

    return StateCheck(
        label=f"{deal.__tablename__}.{column.key} names another dealership's configuration",
        source_model=deal,
        source_row_id_column=deal.id,
        where=where,
    )


def _stock_item_in_another_dealership(deal: _Deal, table: str) -> StateCheck:
    """KAN-259 — the stock car named in another dealership, built from Stock's
    own EXISTS builders (KAN-123 step 3: `inventory.public` hands out no mapped
    class). A stock item that does not exist at all is the id-only
    ReferenceCheck's finding, not this one's."""

    def where() -> ColumnElement[bool]:
        column = deal.stock_item_id
        return stock_item_exists(column) & ~stock_item_exists(column, tenant_id=deal.tenant_id)

    return StateCheck(
        label=f"{table}.stock_item_id names another dealership's stock item",
        source_model=deal,
        source_row_id_column=deal.id,
        where=where,
    )


def _valuation_in_another_dealership(deal: _Deal, table: str) -> StateCheck:
    """KAN-259 — the trade-in valuation named in another dealership, built from
    valuation's own EXISTS builders (KAN-123 step 2: `valuation.public` hands out
    no mapped class). A valuation that does not exist at all is the id-only
    ReferenceCheck's finding, not this one's."""

    def where() -> ColumnElement[bool]:
        column = deal.trade_in_valuation_id
        return valuation_exists(column) & ~valuation_exists(column, tenant_id=deal.tenant_id)

    return StateCheck(
        label=f"{table}.trade_in_valuation_id names another dealership's valuation",
        source_model=deal,
        source_row_id_column=deal.id,
        where=where,
    )


def _contact_outside_the_group(
    label: str, deal: _Deal | type[SalesContractRegistration], contact_id: InstrumentedAttribute[Any]
) -> StateCheck:
    """KAN-259 — contacts are group-scoped (ADR-014): the contact in the row's
    `contact_id` column exists, but not in the group of the row's dealership. A row
    whose dealership is itself missing is the tenant_id ReferenceCheck's finding."""

    def where() -> ColumnElement[bool]:
        contact_named = contact_exists(contact_id).correlate(deal)
        dealership_named = dealership_exists(deal.tenant_id, correlate=deal)
        dealerships_group = dealership_group_of(deal.tenant_id, correlate=deal)
        in_group = contact_in_group(contact_id, dealerships_group).correlate(deal)
        return contact_named & dealership_named & ~in_group

    return StateCheck(label=label, source_model=deal, source_row_id_column=deal.id, where=where)


def _names_a_merged_contact(
    model: _Deal | type[SalesDeal] | type[SalesContractRegistration], contact_id: InstrumentedAttribute[Any]
) -> StateCheck:
    """KAN-581 — a contact merge reaches Sales only through `contact.merged`
    (KAN-185): the consumer `sales.contact_merged` moves every offer,
    contract and deal row of the duplicate to the survivor. A row still naming a merged contact after outbox lag has one
    of two causes: that delivery failed — dead-lettered after its last
    attempt, or never run (staging has no worker, ADR-081). An attach or an
    offer copy no longer causes one: an attach refuses a merged contact
    (KAN-656), and both serialise with the consumer on Sales' attach lock, so
    one racing the merge is moved or refused (KAN-657). Either way the row is invisible from the
    survivor's Offers & Contracts tab. Read through `contact.public`; the
    hour runs from the merged contact's last write (see `contact_is_merged`)."""

    def where() -> ColumnElement[bool]:
        return contact_is_merged(contact_id, merged_before=utcnow() - _OUTBOX_LAG_GRACE).correlate(model)

    return StateCheck(
        label=f"{model.__tablename__}.{contact_id.key} names a merged contact",
        source_model=model,
        source_row_id_column=model.id,
        where=where,
    )


def _documents(entity: _Deal, owner_type: DocumentOwnerType, owner_id: Any) -> Any:
    return (
        select(func.count(SalesDocument.id))
        .where(
            SalesDocument.tenant_id == entity.tenant_id,
            SalesDocument.owner_type == owner_type,
            SalesDocument.owner_id == owner_id,
        )
        .scalar_subquery()
    )


def _row_differs_from(entity: _Deal) -> ColumnElement[bool]:
    """The grid's columns a user reads a deal by, against the entity's own —
    the document count as deal_projection counts it (a contract's row: its
    offer's documents and its own)."""

    if entity is SalesContract:
        number: Any = SalesContract.contract_number
        signed = SalesDeal.contract_signed_at.is_distinct_from(SalesContract.signed_at)  # KAN-928
        documents = _documents(SalesContract, DocumentOwnerType.OFFER, SalesContract.offer_id) + _documents(
            SalesContract, DocumentOwnerType.CONTRACT, SalesContract.id
        )
        # KAN-1375, KAN-1376, KAN-1378
        handover = or_(_handover_differs(), _deposit_differs(), _registration_differs())
    else:
        number = SalesOffer.offer_number
        documents = _documents(SalesOffer, DocumentOwnerType.OFFER, SalesOffer.id)
        signed = SalesDeal.contract_signed_at.is_not(None)
        handover = or_(
            SalesDeal.delivery_date.is_not(None),
            SalesDeal.delivery_time.is_not(None),
            SalesDeal.delivery_tentative,
            SalesDeal.deposit_amount.is_not(None),
            SalesDeal.deposit_due_date.is_not(None),
            SalesDeal.papers_open,
        )
    return or_(
        SalesDeal.number.is_distinct_from(number),
        SalesDeal.status.is_distinct_from(entity.status),
        SalesDeal.contact_id.is_distinct_from(entity.contact_id),
        SalesDeal.contact_label.is_distinct_from(entity.contact_label),
        SalesDeal.contact_locality.is_distinct_from(entity.contact_locality),
        SalesDeal.vehicle_label.is_distinct_from(entity.vehicle_label),
        SalesDeal.stock_item_label.is_distinct_from(entity.stock_item_label),  # KAN-570
        SalesDeal.owner_user_id.is_distinct_from(entity.owner_user_id),
        SalesDeal.vehicle_changed_at.is_distinct_from(entity.vehicle_changed_at),  # KAN-553
        SalesDeal.vehicle_removed_from_stock_at.is_distinct_from(entity.vehicle_removed_from_stock_at),  # KAN-926
        SalesDeal.documents_count != documents,
        signed,
        handover,
    )


def _handover_differs() -> ColumnElement[bool]:
    """KAN-1375 (HO-01): a contract's deal row against its handover row (none: no day, no time,
    not tentative), as deal_projection copies it — the time as its «HH:MM» text."""

    of_contract = (
        SalesContractHandover.tenant_id == SalesContract.tenant_id,
        SalesContractHandover.contract_id == SalesContract.id,
    )
    day = select(SalesContractHandover.delivery_date).where(*of_contract).scalar_subquery()
    # The first five characters of the time as text, «HH:MM», on Postgres («09:30:00») and on the
    # SQLite fast lane («09:30:00.000000») alike.
    time = (
        select(func.substr(cast(SalesContractHandover.delivery_time, String), 1, 5))
        .where(*of_contract)
        .scalar_subquery()
    )
    tentative = func.coalesce(
        select(SalesContractHandover.delivery_tentative).where(*of_contract).scalar_subquery(), False
    )
    return or_(
        SalesDeal.delivery_date.is_distinct_from(day),
        SalesDeal.delivery_time.is_distinct_from(time),
        SalesDeal.delivery_tentative.is_distinct_from(tentative),
    )


def _deposit_differs() -> ColumnElement[bool]:
    """KAN-1376 (HO-02): a contract's deal row against the deposit asked for now, as
    `contract_deposit.agreed_deposit` answers it — the latest agreement after signing, whole (one
    without a due day has none), else the contract's own two figures."""

    of_contract = (
        SalesContractDepositAgreement.tenant_id == SalesContract.tenant_id,
        SalesContractDepositAgreement.contract_id == SalesContract.id,
    )

    def latest(column: InstrumentedAttribute[Any]) -> Any:
        return (
            select(column)
            .where(*of_contract)
            .order_by(SalesContractDepositAgreement.agreed_at.desc(), SalesContractDepositAgreement.id.desc())
            .limit(1)
            .scalar_subquery()
        )

    agreed_later = select(SalesContractDepositAgreement.id).where(*of_contract).exists()
    return or_(
        SalesDeal.deposit_amount.is_distinct_from(
            case((agreed_later, latest(SalesContractDepositAgreement.amount)), else_=SalesContract.deposit_amount)
        ),
        SalesDeal.deposit_due_date.is_distinct_from(
            case((agreed_later, latest(SalesContractDepositAgreement.due_date)), else_=SalesContract.deposit_due_date)
        ),
    )


def _registration_differs() -> ColumnElement[bool]:
    """KAN-1378 (HO-04): a contract's «Papiere offen» against its registration, as
    `contract_registration.is_registration_open` answers it."""

    registration, point = SalesContractRegistration, SalesContractRegistrationPoint

    def registered_by(mode: RegistrationMode) -> ColumnElement[bool]:
        return (
            select(registration.id)
            .where(
                registration.tenant_id == SalesContract.tenant_id,
                registration.contract_id == SalesContract.id,
                registration.mode == mode,
            )
            .exists()
        )

    def has(code: RegistrationPointCode, state: ColumnElement[bool]) -> ColumnElement[bool]:
        return (
            select(point.id)
            .where(point.tenant_id == SalesContract.tenant_id, point.contract_id == SalesContract.id)
            .where(point.code == code, state)
            .exists()
        )

    def is_open(code: RegistrationPointCode) -> ColumnElement[bool]:
        return ~has(code, point.state != RegistrationPointState.OPEN)

    garage = ~(registered_by(RegistrationMode.BUYER) | registered_by(RegistrationMode.NONE)) & or_(
        *(is_open(code) for code in GARAGE_CODES),
        has(RegistrationPointCode.MFK, point.state == RegistrationPointState.OPEN),
        SalesContract.financing.is_not_distinct_from(FinancingKind.LEASING) & is_open(RegistrationPointCode.CODE_178),
    )
    buyer = registered_by(RegistrationMode.BUYER) & or_(*(is_open(code) for code in BUYER_CODES))
    return SalesDeal.papers_open.is_distinct_from(SalesContract.status.in_(SIGNED_STATUSES) & (garage | buyer))


def _live_contract_of_the_offer() -> ColumnElement[bool]:
    return (
        select(SalesContract.id)
        .where(SalesContract.offer_id == SalesOffer.id, SalesContract.status != ContractStatus.CANCELLED)
        .correlate(SalesOffer)
        .exists()
    )


def _names_no_contract(
    model: type[SalesContractHandover]
    | type[SalesContractDepositAgreement]
    | type[SalesContractRegistration]
    | type[SalesContractRegistrationPoint],
) -> StateCheck:
    """KAN-1375, KAN-1376, KAN-1378: a row beside a signed contract is that contract's alone (same context,
    no FK by convention)."""

    return StateCheck(
        label=f"{model.__tablename__} names no contract of its dealership",
        source_model=model,
        source_row_id_column=model.id,
        where=lambda: ~select(SalesContract.id)
        .where(SalesContract.id == model.contract_id, SalesContract.tenant_id == model.tenant_id)
        .correlate(model)
        .exists(),
    )


def deal_row_checks() -> list[StateCheck]:
    """KAN-408 (rule 10): a deal row that disagrees with its live entity."""

    contract_row = StateCheck(
        # KAN-1131: a label fits reconciliation_orphan.check_label (128);
        # the columns compared are _row_differs_from's, not listed here.
        label="sales_deal row differs from its contract's grid columns, or names a cancelled contract whose offer is free again",
        source_model=SalesDeal,
        source_row_id_column=SalesDeal.id,
        where=lambda: SalesDeal.contract_id.is_not(None)
        & select(SalesContract.id)
        .where(
            SalesContract.id == SalesDeal.contract_id,
            or_(
                (SalesContract.status == ContractStatus.CANCELLED) & SalesContract.offer_id.is_not(None),
                _row_differs_from(SalesContract),
            ),
        )
        .correlate(SalesDeal)
        .exists(),
    )
    offer_row = StateCheck(
        label="sales_deal row differs from its offer's grid columns, or shows an offer with a live contract",
        source_model=SalesDeal,
        source_row_id_column=SalesDeal.id,
        where=lambda: SalesDeal.contract_id.is_(None)
        & select(SalesOffer.id)
        .where(
            SalesOffer.id == SalesDeal.id,
            or_(_live_contract_of_the_offer(), _row_differs_from(SalesOffer)),
        )
        .correlate(SalesDeal)
        .exists(),
    )
    return [contract_row, offer_row]


def _owned_by_a_deactivated_user(deal: _Deal, is_open: Callable[[], ColumnElement[bool]]) -> StateCheck:
    """KAN-200 (FR-A-37, rule 10): an open deal whose responsible seller is
    deactivated — a hand-over that failed after the status change (the
    expiry job's retry window may have passed), or an owner set after they
    left. The deactivation step moves every open record; this says when it
    did not. A seller who no longer exists is the owner ReferenceCheck's."""

    table = deal.__tablename__

    def where() -> ColumnElement[bool]:
        deactivated = user_is_deactivated(deal.owner_user_id, correlate=deal)
        return is_open() & deactivated

    return StateCheck(
        label=f"{table}.owner_user_id names a deactivated user while the {table.removeprefix('sales_')} is open",
        source_model=deal,
        source_row_id_column=deal.id,
        where=where,
    )


def _same_dealership_checks(deal: _Deal) -> list[StateCheck]:
    table = deal.__tablename__
    return [
        _contact_outside_the_group(
            f"{table}.contact_id names a contact outside its dealership's group", deal, deal.contact_id
        ),
        _stock_item_in_another_dealership(deal, table),
        _configuration_in_another_dealership(deal, deal.configuration_id),
        _configuration_in_another_dealership(deal, deal.trade_in_configuration_id),
        _valuation_in_another_dealership(deal, table),
    ]



def _names_an_untaken_configuration(deal: _Deal, column: InstrumentedAttribute[Any]) -> StateCheck:
    """KAN-633 (ADR-131, rule 10): the row names a configuration vehicle
    still counts as never taken (`first_taken_at` null) an hour after the
    row last changed — the host's `configuration_attached` fact was not
    consumed (dead-lettered, or the consumer is stuck), so vehicle's purge
    could delete it the day its safety net misses it. The hour is the
    outbox-lag grace: a fact in flight is not a finding. Vehicle names no
    host; each host reports its own rows. A configuration that no longer
    exists is the reference check's finding, not this one's."""

    def where() -> ColumnElement[bool]:
        untaken = configuration_untaken(column, correlate=deal)
        return untaken & (deal.updated_at < utcnow() - _OUTBOX_LAG_GRACE)

    return StateCheck(
        label=f"{deal.__tablename__}.{column.key} names a configuration vehicle has not stamped as taken",
        source_model=deal,
        source_row_id_column=deal.id,
        where=where,
    )


def _stock_price_moved_unflagged(deal: _Deal, is_open: Callable[[], ColumnElement[bool]]) -> StateCheck:
    """KAN-553 (ADR-115, rule 10): an open deal on a stock car whose frozen
    effective or list price differs from the car's current one, with no
    «Fahrzeug im Lager geändert» flag — Stock's
    `inventory.stock_item.commercial_changed` was lost or not consumed, so
    the seller could send a price the car no longer has. After «Ignorieren»
    the comparison is with the prices the seller accepted then
    (`vehicle_change_dismissed_prices`), so an unrelated write to the car is
    no finding. The car must have changed after the freeze and more than the
    outbox-lag grace ago. Read-only, like every check here."""

    def where() -> ColumnElement[bool]:
        moved = stock_item_prices_moved(
            deal.stock_item_id,
            tenant_id=deal.tenant_id,
            changed_after=deal.vehicle_snapshot_frozen_at,
            changed_before=utcnow() - _OUTBOX_LAG_GRACE,
            frozen_prices=deal.vehicle_snapshot,
            accepted_at=deal.vehicle_change_dismissed_at,
            accepted_prices=deal.vehicle_change_dismissed_prices,
        ).correlate(deal)
        return (
            is_open()
            & (deal.vehicle_source == "stock")
            & deal.vehicle_snapshot_frozen_at.is_not(None)
            & deal.vehicle_changed_at.is_(None)
            & moved
        )

    return StateCheck(
        label=f"{deal.__tablename__} on a stock car whose price changed after the freeze, without the vehicle-changed flag",
        source_model=deal,
        source_row_id_column=deal.id,
        where=where,
    )


def _car_removed_from_stock_unflagged(deal: _Deal, is_open: Callable[[], ColumnElement[bool]]) -> StateCheck:
    """KAN-926 (rule 10): an open deal on a stock car Stock deleted longer ago than the outbox-lag grace,
    without «Fahrzeug nicht mehr im Lager». `inventory.stock_item.deleted` was lost or not consumed, or
    the deal took the car in the moment it was deleted: the seller would offer a car that is gone.
    Read-only, like every check here."""

    def where() -> ColumnElement[bool]:
        gone = stock_item_was_deleted(
            deal.stock_item_id, tenant_id=deal.tenant_id, deleted_before=utcnow() - _OUTBOX_LAG_GRACE
        ).correlate(deal)
        return is_open() & (deal.vehicle_source == "stock") & deal.vehicle_removed_from_stock_at.is_(None) & gone

    return StateCheck(
        label=f"{deal.__tablename__} on a stock car deleted in Stock, without the removed-from-stock flag",
        source_model=deal,
        source_row_id_column=deal.id,
        where=where,
    )


CHECKS: list[ReferenceCheck | StateCheck | RowsCheck] = [
    # --- sales_offer (KAN-145) ---
    dealership_reference_check(
        label="sales_offer.tenant_id -> dealership.id",
        source_model=SalesOffer,
        source_row_id_column=SalesOffer.id,
        source_fk_column=SalesOffer.tenant_id,
    ),
    contact_reference_check(
        label="sales_offer.contact_id -> contact.id",
        source_model=SalesOffer,
        source_row_id_column=SalesOffer.id,
        source_fk_column=SalesOffer.contact_id,
        nullable=True,
    ),
    stock_item_reference_check(
        label="sales_offer.stock_item_id -> stock_item.id",
        source_model=SalesOffer,
        source_row_id_column=SalesOffer.id,
        source_fk_column=SalesOffer.stock_item_id,
        nullable=True,
    ),
    # C-F (KAN-10): the configuration it was built or captured in.
    configuration_reference_check(
        label="sales_offer.configuration_id -> vehicle_configuration.id",
        source_model=SalesOffer,
        source_row_id_column=SalesOffer.id,
        source_fk_column=SalesOffer.configuration_id,
        nullable=True,
    ),
    vehicle_reference_check(
        label="sales_offer.trade_in_vehicle_id -> vehicle_mdm.id",
        source_model=SalesOffer,
        source_row_id_column=SalesOffer.id,
        source_fk_column=SalesOffer.trade_in_vehicle_id,
        nullable=True,
    ),
    # C-F (KAN-10): the configuration it was built or captured in.
    configuration_reference_check(
        label="sales_offer.trade_in_configuration_id -> vehicle_configuration.id",
        source_model=SalesOffer,
        source_row_id_column=SalesOffer.id,
        source_fk_column=SalesOffer.trade_in_configuration_id,
        nullable=True,
    ),
    valuation_reference_check(
        label="sales_offer.trade_in_valuation_id -> valuation.id",
        source_model=SalesOffer,
        source_row_id_column=SalesOffer.id,
        source_fk_column=SalesOffer.trade_in_valuation_id,
        nullable=True,
    ),
    # --- sales_contract (KAN-145) ---
    dealership_reference_check(
        label="sales_contract.tenant_id -> dealership.id",
        source_model=SalesContract,
        source_row_id_column=SalesContract.id,
        source_fk_column=SalesContract.tenant_id,
    ),
    contact_reference_check(
        label="sales_contract.contact_id -> contact.id",
        source_model=SalesContract,
        source_row_id_column=SalesContract.id,
        source_fk_column=SalesContract.contact_id,
        nullable=True,
    ),
    stock_item_reference_check(
        label="sales_contract.stock_item_id -> stock_item.id",
        source_model=SalesContract,
        source_row_id_column=SalesContract.id,
        source_fk_column=SalesContract.stock_item_id,
        nullable=True,
    ),
    # C-F (KAN-10): the configuration it was built or captured in.
    configuration_reference_check(
        label="sales_contract.configuration_id -> vehicle_configuration.id",
        source_model=SalesContract,
        source_row_id_column=SalesContract.id,
        source_fk_column=SalesContract.configuration_id,
        nullable=True,
    ),
    vehicle_reference_check(
        label="sales_contract.trade_in_vehicle_id -> vehicle_mdm.id",
        source_model=SalesContract,
        source_row_id_column=SalesContract.id,
        source_fk_column=SalesContract.trade_in_vehicle_id,
        nullable=True,
    ),
    # C-F (KAN-10): the configuration it was built or captured in.
    configuration_reference_check(
        label="sales_contract.trade_in_configuration_id -> vehicle_configuration.id",
        source_model=SalesContract,
        source_row_id_column=SalesContract.id,
        source_fk_column=SalesContract.trade_in_configuration_id,
        nullable=True,
    ),
    valuation_reference_check(
        label="sales_contract.trade_in_valuation_id -> valuation.id",
        source_model=SalesContract,
        source_row_id_column=SalesContract.id,
        source_fk_column=SalesContract.trade_in_valuation_id,
        nullable=True,
    ),
    stock_item_reference_check(
        # Released holds are cleared on the stock item, so only a confirmed
        # contract's hold must still be there (a cancelled contract keeps
        # the id of the hold it released). Null on a manual configuration,
        # whose pipeline item Stock reserves itself (KAN-158).
        label="sales_contract.reservation_id -> stock_item.active_reservation_id",
        source_model=SalesContract,
        source_row_id_column=SalesContract.id,
        source_fk_column=SalesContract.reservation_id,
        by_reservation=True,
        nullable=True,
        source_where=lambda: SalesContract.status == ContractStatus.CONFIRMED,
    ),
    # KAN-259 — reserve_for_contract holds a car of the contract's own
    # dealership; a hold found only on another dealership's item is not
    # this contract's.
    StateCheck(
        label="sales_contract.reservation_id names a hold on another dealership's stock item",
        source_model=SalesContract,
        source_row_id_column=SalesContract.id,
        where=lambda: (SalesContract.status == ContractStatus.CONFIRMED)
        & stock_item_reservation_exists(SalesContract.reservation_id).correlate(SalesContract)
        & ~stock_item_reservation_exists(SalesContract.reservation_id, tenant_id=SalesContract.tenant_id).correlate(
            SalesContract
        ),
    ),
    StateCheck(
        # KAN-144 — Stock names the contract on inventory.stock_item.added
        # within outbox lag of the confirmation. A confirmed manual
        # configuration still unlinked after that can never be invoiced (a
        # lost event, or a contract confirmed before KAN-144: KAN-159).
        label="confirmed manual configuration with no pipeline stock item",
        source_model=SalesContract,
        source_row_id_column=SalesContract.id,
        where=lambda: (SalesContract.vehicle_source == "manual")
        & (SalesContract.status == ContractStatus.CONFIRMED)
        & SalesContract.stock_item_id.is_(None)
        & (SalesContract.signed_at < utcnow() - _OUTBOX_LAG_GRACE),
    ),
    # --- Sales' other tables (KAN-243) ---
    dealership_reference_check(
        label="sales_deal.tenant_id -> dealership.id",
        source_model=SalesDeal,
        source_row_id_column=SalesDeal.id,
        source_fk_column=SalesDeal.tenant_id,
    ),
    contact_reference_check(
        label="sales_deal.contact_id -> contact.id",
        source_model=SalesDeal,
        source_row_id_column=SalesDeal.id,
        source_fk_column=SalesDeal.contact_id,
        nullable=True,
    ),
    dealership_reference_check(
        label="sales_contract_handover.tenant_id -> dealership.id",
        source_model=SalesContractHandover,
        source_row_id_column=SalesContractHandover.id,
        source_fk_column=SalesContractHandover.tenant_id,
    ),
    _names_no_contract(SalesContractHandover),
    dealership_reference_check(
        label="sales_contract_deposit_agreement.tenant_id -> dealership.id",
        source_model=SalesContractDepositAgreement,
        source_row_id_column=SalesContractDepositAgreement.id,
        source_fk_column=SalesContractDepositAgreement.tenant_id,
    ),
    _names_no_contract(SalesContractDepositAgreement),
    user_reference_check(
        # KAN-1376: who agreed the deposit after signing; null for a system write.
        label="sales_contract_deposit_agreement.agreed_by -> user.id",
        source_model=SalesContractDepositAgreement,
        source_row_id_column=SalesContractDepositAgreement.id,
        source_fk_column=SalesContractDepositAgreement.agreed_by,
        nullable=True,
    ),
    # KAN-1378: the registration beside a signed contract, its points and the keeper it names.
    *(
        dealership_reference_check(
            label=f"{model.__tablename__}.tenant_id -> dealership.id",
            source_model=model,
            source_row_id_column=model.id,
            source_fk_column=model.tenant_id,
        )
        for model in (SalesContractRegistration, SalesContractRegistrationPoint)
    ),
    _names_no_contract(SalesContractRegistration),
    _names_no_contract(SalesContractRegistrationPoint),
    contact_reference_check(
        label="sales_contract_registration.keeper_contact_id -> contact.id",
        source_model=SalesContractRegistration,
        source_row_id_column=SalesContractRegistration.id,
        source_fk_column=SalesContractRegistration.keeper_contact_id,
        nullable=True,
    ),
    _contact_outside_the_group(
        "sales_contract_registration.keeper_contact_id names a contact outside its dealership's group",
        SalesContractRegistration,
        SalesContractRegistration.keeper_contact_id,
    ),
    user_reference_check(
        # Who closed the point; null while it is open.
        label="sales_contract_registration_point.closed_by -> user.id",
        source_model=SalesContractRegistrationPoint,
        source_row_id_column=SalesContractRegistrationPoint.id,
        source_fk_column=SalesContractRegistrationPoint.closed_by,
        nullable=True,
    ),
    dealership_reference_check(
        label="sales_handover_trial_sample.tenant_id -> dealership.id",
        source_model=SalesHandoverTrialSample,
        source_row_id_column=SalesHandoverTrialSample.id,
        source_fk_column=SalesHandoverTrialSample.tenant_id,
    ),
    dealership_reference_check(
        label="sales_line_item.tenant_id -> dealership.id",
        source_model=SalesLineItem,
        source_row_id_column=SalesLineItem.id,
        source_fk_column=SalesLineItem.tenant_id,
    ),
    dealership_reference_check(
        label="sales_document.tenant_id -> dealership.id",
        source_model=SalesDocument,
        source_row_id_column=SalesDocument.id,
        source_fk_column=SalesDocument.tenant_id,
    ),
    location_reference_check(
        # KAN-717: the site the document prints for; null prints for the seat.
        label="sales_document.location_id -> location.id",
        source_model=SalesDocument,
        source_row_id_column=SalesDocument.id,
        source_fk_column=SalesDocument.location_id,
        nullable=True,
    ),
    user_reference_check(
        # KAN-1176: who requested the contract's invoice; null before KAN-1176.
        label="sales_contract.invoice_requested_by -> user.id",
        source_model=SalesContract,
        source_row_id_column=SalesContract.id,
        source_fk_column=SalesContract.invoice_requested_by,
        nullable=True,
    ),
    user_reference_check(
        # The signed-in user who generated it; null for a system render.
        label="sales_document.rendered_by -> user.id",
        source_model=SalesDocument,
        source_row_id_column=SalesDocument.id,
        source_fk_column=SalesDocument.rendered_by,
        nullable=True,
    ),
    # KAN-928 PR-3 (FR-S-13): the versions' Betrieb.
    dealership_reference_check(
        label="sales_offer_version.tenant_id -> dealership.id",
        source_model=SalesOfferVersion,
        source_row_id_column=SalesOfferVersion.id,
        source_fk_column=SalesOfferVersion.tenant_id,
    ),
    dealership_reference_check(
        label="sales_contract_version.tenant_id -> dealership.id",
        source_model=SalesContractVersion,
        source_row_id_column=SalesContractVersion.id,
        source_fk_column=SalesContractVersion.tenant_id,
    ),
    dealership_reference_check(
        label="sales_stock_item_purchase.tenant_id -> dealership.id",
        source_model=SalesStockItemPurchase,
        source_row_id_column=SalesStockItemPurchase.id,
        source_fk_column=SalesStockItemPurchase.tenant_id,
    ),
    dealership_reference_check(
        # Keyed by (tenant_id, series): the finding names the row by its
        # tenant_id, the only id it has.
        label="sales_number_sequence.tenant_id -> dealership.id",
        source_model=SalesNumberSequence,
        source_row_id_column=SalesNumberSequence.tenant_id,
        source_fk_column=SalesNumberSequence.tenant_id,
    ),
    # --- the purchase replica against Stock's fact (KAN-100, KAN-145) ---
    stock_item_reference_check(
        label="sales_stock_item_purchase.stock_item_id -> stock_item.id",
        source_model=SalesStockItemPurchase,
        source_row_id_column=SalesStockItemPurchase.id,
        source_fk_column=SalesStockItemPurchase.stock_item_id,
    ),
    purchased_stock_item_check(
        label="stock item purchased in Stock with no purchase replica in its dealership",
        grace=_OUTBOX_LAG_GRACE,
        replica=lambda stock_item_id, tenant_id: select(SalesStockItemPurchase.id).where(
            SalesStockItemPurchase.stock_item_id == stock_item_id,
            SalesStockItemPurchase.tenant_id == tenant_id,
        ),
    ),
    StateCheck(
        # The item exists (a missing one is the reference check above) but is
        # not purchased in Stock for the replica's dealership. Since KAN-146
        # Stock sets is_invoiceable back when it stornos a purchase, and Sales
        # deletes the row only when it consumes inventory.stock_item.storno —
        # so a replica whose item Stock stornoed for this dealership less than
        # the outbox-lag grace ago (the storno event's occurred_at: when Stock
        # reversed the purchase) is not a finding yet.
        label="purchase replica whose stock item is not purchased in Stock for its dealership",
        source_model=SalesStockItemPurchase,
        source_row_id_column=SalesStockItemPurchase.id,
        where=lambda: stock_item_exists(SalesStockItemPurchase.stock_item_id).correlate(SalesStockItemPurchase)
        & ~stock_item_exists(
            SalesStockItemPurchase.stock_item_id, tenant_id=SalesStockItemPurchase.tenant_id, purchased=True
        ).correlate(SalesStockItemPurchase)
        & ~select(OutboxMessage.id)
        .where(
            OutboxMessage.event_type == "inventory.stock_item.storno",
            OutboxMessage.aggregate_id == SalesStockItemPurchase.stock_item_id,
            OutboxMessage.tenant_id == SalesStockItemPurchase.tenant_id,
            OutboxMessage.occurred_at >= utcnow() - _OUTBOX_LAG_GRACE,
        )
        .correlate(SalesStockItemPurchase)
        .exists(),
    ),
    StateCheck(
        # KAN-1067 — a contract that still follows its car's cost has none, although
        # Stock knows it for over an hour: the purchase was not consumed (or was before
        # KAN-1067: `scripts/backfill_open_deal_margins.py`). A Nebenkosten whose event is
        # lost is caught by «Rechnung anfordern», which reads the cost once more.
        label="contract without a margin although Stock knows what its car cost",
        source_model=SalesContract,
        source_row_id_column=SalesContract.id,
        where=lambda: cost_following_clause(SalesContract)
        & SalesContract.cost_basis.is_(None)
        & SalesContract.gross_price.is_not(None)
        & stock_item_cost_known(
            SalesContract.stock_item_id,
            tenant_id=SalesContract.tenant_id,
            vat_rate=dealership_vat_rate_of(SalesContract.tenant_id, correlate=SalesContract),
            changed_before=utcnow() - _OUTBOX_LAG_GRACE,
        ).correlate(SalesContract),
    ),
    StateCheck(
        # KAN-146 — «Einkauf stornieren» refuses a car whose invoice a contract
        # requested, but the two can race: request_invoice reads Sales' replica,
        # which a storno clears only when its event is consumed, and the
        # storno's read of Sales takes no lock. A contract that handed a sale to
        # Finance for a stock car Stock does not hold as bought in its
        # dealership is the result. No grace: nothing makes it right later.
        label="contract whose invoice was requested for a stock item Stock does not hold as purchased",
        source_model=SalesContract,
        source_row_id_column=SalesContract.id,
        where=lambda: SalesContract.invoice_requested_at.is_not(None)
        & (SalesContract.status != ContractStatus.CANCELLED)
        & SalesContract.stock_item_id.is_not(None)
        # A stock item that does not exist is the reference check's finding.
        & stock_item_exists(SalesContract.stock_item_id).correlate(SalesContract)
        & ~stock_item_exists(
            SalesContract.stock_item_id, tenant_id=SalesContract.tenant_id, purchased=True
        ).correlate(SalesContract),
    ),
    StateCheck(
        # KAN-115 — a confirmation stamps its trade-in valuation before the
        # contract is signed (KAN-101), so a signed contract whose valuation
        # is not stamped was signed before KAN-101, or lost the stamp to
        # another confirmation's compensation in the race ADR-047 leaves to
        # this job. Signed is `signed_at` set: cancelling keeps the stamp
        # (ADR-066). Repaired by hand: «Als verwendet markieren» stamps a
        # valuation a signed contract carries, expired or not. Only a
        # valuation of the contract's own dealership counts (tenant-private,
        # ADR-029; the hand stamp looks for contracts there too): one that
        # does not exist at all is KAN-145's reference check; one of another
        # dealership is KAN-259's tenant check below.
        label="signed contract whose trade-in valuation is not used",
        source_model=SalesContract,
        source_row_id_column=SalesContract.id,
        where=lambda: SalesContract.signed_at.is_not(None)
        & valuation_not_used(SalesContract.trade_in_valuation_id, tenant_id=SalesContract.tenant_id),
    ),
    # --- each reference in the deal's own dealership or group (KAN-259) ---
    *_same_dealership_checks(SalesOffer),
    *_same_dealership_checks(SalesContract),
    # --- every configuration a deal holds is one vehicle counts as taken (KAN-633) ---
    *(
        _names_an_untaken_configuration(deal, column)
        for deal in (SalesOffer, SalesContract)
        for column in (deal.configuration_id, deal.trade_in_configuration_id)
    ),
    # --- who wrote each row (KAN-243) ---
    *actor_reference_checks(*ACTOR_TABLES),
    # --- the responsible seller (KAN-200): a platform User id on three tables ---
    *(
        user_reference_check(
            label=f"{model.__tablename__}.owner_user_id -> user.id",
            source_model=model,
            source_row_id_column=model.id,
            source_fk_column=model.owner_user_id,
            nullable=True,  # unassigned is a state, not a dangling reference
        )
        for model in (SalesOffer, SalesContract, SalesDeal)
    ),
    _owned_by_a_deactivated_user(SalesOffer, offer_is_open),
    _owned_by_a_deactivated_user(SalesContract, lambda: SalesContract.status == ContractStatus.PENDING),
    # --- a stock car's price moved under an open deal, unflagged (KAN-553) ---
    _stock_price_moved_unflagged(SalesOffer, lambda: SalesOffer.status.in_((OfferStatus.DRAFT, OfferStatus.OPEN))),
    _stock_price_moved_unflagged(SalesContract, lambda: SalesContract.status == ContractStatus.PENDING),
    _car_removed_from_stock_unflagged(
        SalesOffer,
        lambda: SalesOffer.status.in_((OfferStatus.DRAFT, OfferStatus.OPEN)) & SalesOffer.deleted_at.is_(None),
    ),
    _car_removed_from_stock_unflagged(SalesContract, lambda: SalesContract.status == ContractStatus.PENDING),
    # --- the deal grid against its live entity (KAN-408, KAN-409) ---
    *deal_row_checks(),
    # --- a contact merge Sales never followed (KAN-581) ---
    *(_names_a_merged_contact(model, model.contact_id) for model in (SalesOffer, SalesContract, SalesDeal)),
    _names_a_merged_contact(SalesContractRegistration, SalesContractRegistration.keeper_contact_id),
    # --- every number is one the business's number range has handed out (KAN-1335) ---
    number_known_to_range_check(
        label="sales_offer.offer_number is not a number the business's range has handed out",
        source_model=SalesOffer,
        source_row_id_column=SalesOffer.id,
        tenant_column=SalesOffer.tenant_id,
        number_column=SalesOffer.offer_number,
        document_type=NumberRangeDocumentType.OFFER,
        source_where=lambda: SalesOffer.offer_number.is_not(None),  # a draft has none yet (KAN-1695)
    ),
    number_known_to_range_check(
        label="sales_contract.contract_number is not a number the business's range has handed out",
        source_model=SalesContract,
        source_row_id_column=SalesContract.id,
        tenant_column=SalesContract.tenant_id,
        number_column=SalesContract.contract_number,
        document_type=NumberRangeDocumentType.SALES_CONTRACT,
    ),
]


def run(db: Session) -> ReconciliationRun:
    return run_reconciliation(db, context=CONTEXT, checks=CHECKS)
