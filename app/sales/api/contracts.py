"""SalesContract endpoints (WP-8 PR-1; confirmation/invoice-request PR-6;
KAN-67: editing a pending contract — PATCH, trade-in, line items — through
the same services and request bodies as the offer's)."""

import uuid
from collections.abc import Callable

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.auth import Principal, get_current_principal
from app.core.concurrency import check_version, require_if_match
from app.core.config import get_settings
from app.core.idempotent_route import IdempotentRoute
from app.core.pagination import SortPageParams
from app.core.permissions import (
    ModuleCode,
    ReadModule,
    require_entitlement,
    require_module_read,
    require_read,
    require_write,
)
from app.core.sorting import SortField, decode_cursor_for_sort, parse_sort
from app.core.updated_since import UpdatedSince
from app.db import get_db, get_session_factory
from app.sales.models.contract import SIGNED_STATUSES, SalesContract
from app.sales.models.contract_handover import SalesContractHandover
from app.sales.schemas.contract import (
    ContractCancelRequest,
    ContractConfirmRequest,
    ContractCreate,
    ContractDepositAgreementUpdate,
    ContractHandoverRead,
    ContractHandoverUpdate,
    ContractInvoiceRequest,
    ContractPage,
    ContractRead,
    ContractTermChoiceRead,
    ContractTermRead,
    ContractTermsRead,
    ContractUpdate,
)
from app.sales.schemas.line_item import LineItemPage, LineItemRead, LineItemsReplaceRequest
from app.sales.schemas.offer import AttachValuationRequest, TradeInRequest
from app.sales.services import contract as contract_service
from app.sales.services import (
    contract_deposit,
    contract_handover,
    contract_reopen,
    contract_terms,
    trade_in_arrival,
    vehicle_change,
)
from app.sales.services import line_items as line_items_service
from app.sales.services import offer as offer_service
from app.sales.services import trade_in as trade_in_service
from app.sales.services.contact_attach_lock import lock_contact_for_attach
from app.sales.services.invoice_handover import HandoverPlate
from app.sales.services.priced_deal import compute_containers, vehicle_condition

# KAN-198 (D-A-04): the entitlement gate runs before any role check; an
# unlicensed module is 404 for everyone (router-level, so every route).
# KAN-869: every route reads the «sales_contracts» row first — every role but the technician (decision 7).
router = APIRouter(tags=["sales"], route_class=IdempotentRoute, dependencies=[Depends(require_entitlement(ModuleCode.SALES)), Depends(require_read("sales_contracts")), Depends(require_module_read(ReadModule.SALES))])
settings = get_settings()

CONTRACT_SORT_FIELDS: dict[str, object] = {
    "contractNumber": SalesContract.contract_number,
    "updatedAt": SalesContract.updated_at,
    "createdAt": SalesContract.created_at,
}
_DEFAULT_CONTRACT_SORT = [
    SortField(api_name="updatedAt", column=SalesContract.updated_at, direction="desc", nullable=False)
]


def _contract_read(contract: SalesContract) -> ContractRead:
    """KAN-67 — containers and vehicle condition are computed here, never
    stored; every endpoint that returns a ContractRead goes through this
    one place (the offer API's _offer_read convention)."""

    base = ContractRead.model_validate(contract, from_attributes=True)
    return base.model_copy(
        update={"containers": compute_containers(contract), "vehicle_condition": vehicle_condition(contract)}
    )


@router.post("/sales/contracts", response_model=ContractRead, status_code=201)
def create_contract(
    body: ContractCreate,
    principal: Principal = Depends(require_write("sales_contracts")),
    db: Session = Depends(get_db),
    session_factory: Callable[[], Session] = Depends(get_session_factory),
):
    offer = None
    if body.offer_id is not None:
        offer = offer_service.get_offer_or_404(db, principal.tenant_id, body.offer_id)
    contract = contract_service.create_contract(
        db,
        tenant_id=principal.tenant_id,
        offer=offer,
        actor_id=principal.user_id,
        contact_id=body.contact_id,
        group_id=principal.group_id,
        stock_item_id=body.stock_item_id,
        vehicle_label=body.vehicle_label,
        session_factory=session_factory,
    )
    return _contract_read(contract)


@router.get("/sales/contracts", response_model=ContractPage)
def list_contracts(
    sort: str | None = Query(default=None),
    limit: int = Query(default=settings.pagination_default_limit, ge=1, le=settings.pagination_max_limit),
    cursor: str | None = Query(default=None),
    contact_id: uuid.UUID | None = Query(default=None, alias="contactId"),  # KAN-464 PR-3: renamed, so camelCase
    # KAN-927: the deals on one stock car, for its detail's «Offerten & Verträge» tab.
    stock_item_id: uuid.UUID | None = Query(default=None, alias="stockItemId"),
    number: str | None = Query(
        default=None,
        description=(
            "KAN-1641: the contract whose whole number this is, in any letter case; a part of a number finds "
            "nothing. The global search's: a cancelled contract gives its row on the Sales list back to its "
            "offer, and is found here."
        ),
    ),
    updated_since: UpdatedSince = None,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    sort_fields = parse_sort(sort, allowed=CONTRACT_SORT_FIELDS) or _DEFAULT_CONTRACT_SORT
    params = SortPageParams(
        limit=limit, cursor=decode_cursor_for_sort(cursor, sort_fields), sort_fields=sort_fields
    )
    rows, next_cursor, total, total_is_estimate = contract_service.list_contracts(
        db, tenant_id=principal.tenant_id, contact_id=contact_id, stock_item_id=stock_item_id, number=number,
        updated_since=updated_since, params=params,
    )
    return ContractPage(
        items=[_contract_read(r) for r in rows],
        next_cursor=next_cursor,
        total=total,
        total_is_estimate=total_is_estimate,
    )


@router.get("/sales/contracts/{contract_id}", response_model=ContractRead)
def get_contract(
    contract_id: uuid.UUID,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    contract = contract_service.get_contract_or_404(db, principal.tenant_id, contract_id)
    return _contract_read(contract)


@router.patch("/sales/contracts/{contract_id}", response_model=ContractRead)
def update_contract(
    contract_id: uuid.UUID,
    body: ContractUpdate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("sales_contracts")),
    db: Session = Depends(get_db),
    session_factory: Callable[[], Session] = Depends(get_session_factory),
):
    # KAN-657: a new buyer's attach lock comes before the contract's row lock.
    lock_contact_for_attach(db, body.contact_id)
    contract = contract_service.get_contract_or_404(db, principal.tenant_id, contract_id, for_update=True)
    check_version(contract.version, if_match, entity_name="SalesContract")
    contract = contract_service.update_contract(
        db,
        contract=contract,
        group_id=principal.group_id,
        data=body,
        actor_id=principal.user_id,
        session_factory=session_factory,
    )
    return _contract_read(contract)


def _handover_read(
    db: Session, contract: SalesContract, handover: SalesContractHandover | None
) -> ContractHandoverRead:
    deposit = contract_deposit.agreed_deposit(db, contract)
    read = ContractHandoverRead(
        contract_id=contract.id,
        deposit_amount=deposit.amount,
        deposit_agreed=deposit.amount is not None,
        deposit_due_date=deposit.due_date,
        deposit_overdue=contract.status in SIGNED_STATUSES
        and contract_deposit.is_overdue(deposit.due_date),
        deposit_agreed_at=deposit.agreed_at,
        deposit_agreed_by_label=deposit.agreed_by_label,
    )
    if handover is not None:
        read.delivery_date = handover.delivery_date
        read.delivery_time = contract_handover.format_time(handover.delivery_time)
        read.delivery_tentative = handover.delivery_tentative
        read.version = handover.version
        read.updated_at = handover.updated_at
    return read


@router.get("/sales/contracts/{contract_id}/handover", response_model=ContractHandoverRead)
def get_contract_handover(
    contract_id: uuid.UUID,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    """KAN-1375 (HO-01): the contract's agreed handover, version 0 while none is set."""

    contract = contract_service.get_contract_or_404(db, principal.tenant_id, contract_id)
    return _handover_read(db, contract, contract_handover.handover_of(db, contract))


@router.put("/sales/contracts/{contract_id}/handover", response_model=ContractHandoverRead)
def set_contract_handover(
    contract_id: uuid.UUID,
    body: ContractHandoverUpdate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("sales_contracts")),
    db: Session = Depends(get_db),
):
    """KAN-1375 (HO-01, ADR-408 (1)): «Übergabe am» on a signed contract. `If-Match` is the
    handover's own version (0 for the first), never the contract's; the contract's version does
    not move. A contract that is not signed is 409 `contract_not_signed`."""

    contract = contract_service.get_contract_or_404(db, principal.tenant_id, contract_id, for_update=True)
    handover = contract_handover.set_handover(
        db,
        contract=contract,
        if_match=if_match,
        delivery_date=body.delivery_date,
        delivery_time=body.delivery_time,
        delivery_tentative=body.delivery_tentative,
        actor_id=principal.user_id,
    )
    return _handover_read(db, contract, handover)


@router.put("/sales/contracts/{contract_id}/handover/deposit", response_model=ContractHandoverRead)
def agree_contract_deposit(
    contract_id: uuid.UUID,
    body: ContractDepositAgreementUpdate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("sales_contracts")),
    db: Session = Depends(get_db),
):
    """KAN-1376 (HO-02, H-1b): the deposit asked for after signing, beside the signed figures.
    `If-Match` is the handover's version, as for «Übergabe am»; the contract does not move. 422
    `deposit_above_payable`, `deposit_below_signed` or `deposit_due_date_past`; 409
    `contract_not_signed`."""

    contract = contract_service.get_contract_or_404(db, principal.tenant_id, contract_id, for_update=True)
    handover = contract_handover.agree_deposit(
        db,
        contract=contract,
        if_match=if_match,
        amount=body.deposit_amount,
        due_date=body.deposit_due_date,
        actor_id=principal.user_id,
    )
    return _handover_read(db, contract, handover)


@router.get("/sales/contracts/{contract_id}/terms", response_model=ContractTermsRead)
def get_contract_terms(
    contract_id: uuid.UUID,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    """KAN-1329 (FR-S-15): the contract's legal texts — while it is pending the Betrieb's lists
    and what would print now, afterwards the words it was signed with."""

    contract = contract_service.get_contract_or_404(db, principal.tenant_id, contract_id)
    return ContractTermsRead(
        contract_id=contract.id,
        terms=[
            ContractTermRead(
                slot=term.slot,
                code=term.code,
                text=term.text,
                chosen_code=term.chosen_code,
                chosen_unavailable=term.chosen_unavailable,
                choices=[ContractTermChoiceRead.model_validate(c, from_attributes=True) for c in term.choices],
            )
            for term in contract_terms.read_terms(db, contract=contract)
        ],
    )


@router.post("/sales/contracts/{contract_id}/trade-in", response_model=ContractRead)
def set_contract_trade_in(
    contract_id: uuid.UUID,
    body: TradeInRequest,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("sales_contracts")),
    db: Session = Depends(get_db),
    session_factory: Callable[[], Session] = Depends(get_session_factory),
):
    contract = contract_service.get_contract_or_404(db, principal.tenant_id, contract_id, for_update=True)
    check_version(contract.version, if_match, entity_name="SalesContract")
    contract = trade_in_service.set_trade_in(
        db,
        deal=contract,
        group_id=principal.group_id,
        vin=body.vin,
        plate=body.plate,
        canton=body.canton,
        vehicle_label=body.vehicle_label,
        contact_id=body.contact_id,
        final_offer=body.final_offer,
        final_offer_sent="final_offer" in body.model_fields_set,
        actor_id=principal.user_id,
        session_factory=session_factory,
    )
    return _contract_read(contract)


@router.delete("/sales/contracts/{contract_id}/trade-in", response_model=ContractRead)
def remove_contract_trade_in(
    contract_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("sales_contracts")),
    db: Session = Depends(get_db),
    session_factory: Callable[[], Session] = Depends(get_session_factory),
):
    """KAN-1331 — takes the trade-in off a pending contract, as on the offer; a valuation the
    contract carried is free again."""

    contract = contract_service.get_contract_or_404(db, principal.tenant_id, contract_id, for_update=True)
    check_version(contract.version, if_match, entity_name="SalesContract")
    contract = trade_in_service.remove_trade_in(
        db, deal=contract, actor_id=principal.user_id, session_factory=session_factory
    )
    return _contract_read(contract)


@router.post("/sales/contracts/{contract_id}/trade-in/valuation", response_model=ContractRead)
def attach_contract_trade_in_valuation(
    contract_id: uuid.UUID,
    body: AttachValuationRequest,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("sales_contracts")),
    db: Session = Depends(get_db),
    session_factory: Callable[[], Session] = Depends(get_session_factory),
):
    contract = contract_service.get_contract_or_404(db, principal.tenant_id, contract_id, for_update=True)
    check_version(contract.version, if_match, entity_name="SalesContract")
    contract = trade_in_service.attach_trade_in_valuation(
        db, deal=contract, valuation_id=body.valuation_id, actor_id=principal.user_id, session_factory=session_factory
    )
    return _contract_read(contract)


@router.get("/sales/contracts/{contract_id}/line-items", response_model=LineItemPage)
def list_contract_line_items(
    contract_id: uuid.UUID,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    contract = contract_service.get_contract_or_404(db, principal.tenant_id, contract_id)  # 404-not-403
    items = line_items_service.list_line_items(db, deal=contract)
    return LineItemPage(items=[LineItemRead.model_validate(i, from_attributes=True) for i in items])


@router.put("/sales/contracts/{contract_id}/line-items", response_model=ContractRead)
def replace_contract_line_items(
    contract_id: uuid.UUID,
    body: LineItemsReplaceRequest,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("sales_contracts")),
    db: Session = Depends(get_db),
):
    """S-D14, as on the offer: accessories are a full replace; factory
    options a per-id patch. Returns the contract with its price rebuilt."""

    contract = contract_service.get_contract_or_404(db, principal.tenant_id, contract_id, for_update=True)
    check_version(contract.version, if_match, entity_name="SalesContract")
    contract = line_items_service.replace_line_items(db, deal=contract, data=body, actor_id=principal.user_id)
    return _contract_read(contract)


@router.post("/sales/contracts/{contract_id}/vehicle-refresh", response_model=ContractRead)
def refresh_contract_vehicle(
    contract_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("sales_contracts")),
    db: Session = Depends(get_db),
):
    """KAN-553 (ADR-115) — «Aktualisieren» on a pending contract, under its
    editability rules (`priced_deal.lock_editable`)."""

    contract = contract_service.get_contract_or_404(db, principal.tenant_id, contract_id, for_update=True)
    check_version(contract.version, if_match, entity_name="SalesContract")
    contract = vehicle_change.refresh_vehicle(db, deal=contract, version_seen=if_match, actor_id=principal.user_id)
    return _contract_read(contract)


@router.post("/sales/contracts/{contract_id}/vehicle-refresh/dismiss", response_model=ContractRead)
def dismiss_contract_vehicle_change(
    contract_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("sales_contracts")),
    db: Session = Depends(get_db),
):
    """KAN-553 (ADR-115) — «Ignorieren» on a pending contract."""

    contract = contract_service.get_contract_or_404(db, principal.tenant_id, contract_id, for_update=True)
    check_version(contract.version, if_match, entity_name="SalesContract")
    contract = vehicle_change.dismiss_vehicle_change(
        db, deal=contract, version_seen=if_match, actor_id=principal.user_id
    )
    return _contract_read(contract)


@router.post("/sales/contracts/{contract_id}/confirm", response_model=ContractRead)
def confirm_contract(
    contract_id: uuid.UUID,
    body: ContractConfirmRequest | None = None,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("sales_contracts")),
    db: Session = Depends(get_db),
    session_factory: Callable[[], Session] = Depends(get_session_factory),
):
    contract = contract_service.get_contract_or_404(db, principal.tenant_id, contract_id, for_update=True)
    check_version(contract.version, if_match, entity_name="SalesContract")
    contract = contract_service.confirm_contract(
        db,
        contract=contract,
        group_id=principal.group_id,
        actor_id=principal.user_id,
        session_factory=session_factory,
        delivery_date=body.delivery_date if body is not None else None,
    )
    return _contract_read(contract)


@router.post("/sales/contracts/{contract_id}/request-invoice", response_model=ContractRead)
def request_invoice(
    contract_id: uuid.UUID,
    body: ContractInvoiceRequest | None = None,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("sales_contracts")),
    db: Session = Depends(get_db),
):
    """«Rechnung anfordern» (ADR-046). KAN-523, KAN-1379: the optional body types the
    plate the car leaves with, when the registration has none yet (409
    `invoice_plate_already_set` for another one, `registration_point_not_listed` «ohne
    Einlösung») — 409 `plate_current_on_other_vehicle` names the group's other car until
    `moveFrom` confirms the move."""

    contract = contract_service.get_contract_or_404(db, principal.tenant_id, contract_id, for_update=True)
    check_version(contract.version, if_match, entity_name="SalesContract")
    moves = [(m.plate_id, m.version) for m in body.move_from] if body is not None else []
    plate = None
    if body is not None and body.plate is not None and body.canton is not None:
        plate = HandoverPlate(plate=body.plate, canton=body.canton, move_from=moves)
    contract = contract_service.request_invoice(
        db, contract=contract, actor_id=principal.user_id, group_id=principal.group_id, plate=plate, move_from=moves
    )
    return _contract_read(contract)


@router.post("/sales/contracts/{contract_id}/trade-in-received", response_model=ContractRead)
def note_trade_in_received(
    contract_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("sales_contracts")),
    db: Session = Depends(get_db),
):
    """KAN-1566 (FR-S-33) — «Eintausch ist da». 409 `contract_not_confirmed`, `legacy_sale`,
    `no_trade_in`, `trade_in_already_received` (with `tradeInReceivedAt`)."""

    contract = contract_service.get_contract_or_404(db, principal.tenant_id, contract_id, for_update=True)
    check_version(contract.version, if_match, entity_name="SalesContract")
    return _contract_read(trade_in_arrival.note_by_seller(db, contract=contract, actor_id=principal.user_id))


@router.post("/sales/contracts/{contract_id}/trade-in-received/take-back", response_model=ContractRead)
def take_back_trade_in_received(
    contract_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("sales_contracts")),
    db: Session = Depends(get_db),
):
    """KAN-1566 — «Zurücknehmen» of a seller's note. 409 as for the note, `trade_in_not_received`,
    and `trade_in_received_not_by_seller` for one that came with the invoice request or the handover."""

    contract = contract_service.get_contract_or_404(db, principal.tenant_id, contract_id, for_update=True)
    check_version(contract.version, if_match, entity_name="SalesContract")
    return _contract_read(trade_in_arrival.take_back(db, contract=contract, actor_id=principal.user_id))


@router.post("/sales/contracts/{contract_id}/cancel", response_model=ContractRead)
def cancel_contract(
    contract_id: uuid.UUID,
    body: ContractCancelRequest,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("sales_contracts")),
    db: Session = Depends(get_db),
    session_factory: Callable[[], Session] = Depends(get_session_factory),
):
    contract = contract_service.get_contract_or_404(db, principal.tenant_id, contract_id, for_update=True)
    check_version(contract.version, if_match, entity_name="SalesContract")
    contract = contract_service.cancel_contract(
        db, contract=contract, reason=body.reason, actor_id=principal.user_id, session_factory=session_factory
    )
    return _contract_read(contract)


@router.post("/sales/contracts/{contract_id}/reopen", response_model=ContractRead)
def reopen_contract(
    contract_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("sales_contracts")),
    db: Session = Depends(get_db),
    session_factory: Callable[[], Session] = Depends(get_session_factory),
):
    """KAN-928 (FR-S-10, «Wieder öffnen»; Anto, 2026-12-11, option 1): a
    contract cancelled before signing is pending again. 409
    `contract_not_cancelled`, `contract_signed_before_cancel` (a signed
    contract stays closed), `offer_cancelled`, `offer_already_contracted`.
    It holds its stock car again (KAN-1588): 409 `vehicle_reserved` when
    another contract has it meanwhile, `vehicle_removed_from_stock` or
    `vehicle_left_stock` when it is gone; the contract stays cancelled. The
    buyer is held to the attach rules again (`contact_do_not_contact`,
    `contact_merged`). Read without a lock here: the service locks the offer
    before the contract (`sales.md`) and checks If-Match under that lock."""

    contract = contract_service.get_contract_or_404(db, principal.tenant_id, contract_id)
    contract = contract_reopen.reopen_contract(
        db,
        contract=contract,
        version_seen=if_match,
        group_id=principal.group_id,
        actor_id=principal.user_id,
        session_factory=session_factory,
    )
    return _contract_read(contract)
