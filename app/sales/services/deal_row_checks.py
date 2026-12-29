"""The nightly comparison of the deal grid's row with the offer or contract it is projected from
(rule 10; KAN-408, KAN-409), registered in `app/sales/reconciliation.py`.

`deal_projection` writes the row in the same transaction as every write of its deal's live entity, so
a row that names another buyer, car, seller, number, status or document count than that entity, or has
the wrong shape (an offer's row while the offer has a live contract, a cancelled contract's row while
its offer is free again), is a defect the projection missed: reported here, never repaired. Only
Sales' own tables are read, so these checks need no other context's builders.
"""

from typing import Any

from sqlalchemy import ColumnElement, String, case, cast, func, or_, select
from sqlalchemy.orm import InstrumentedAttribute

from app.core.reconciliation import StateCheck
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
from app.sales.models.deal import SalesDeal
from app.sales.models.document import DocumentOwnerType, SalesDocument
from app.sales.models.offer import SalesOffer
from app.sales.services.contract_registration import BUYER_CODES, GARAGE_CODES

_Deal = type[SalesOffer] | type[SalesContract]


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
