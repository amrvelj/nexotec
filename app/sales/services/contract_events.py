"""The envelope every `sales.contract.*` fact carries (ADR-202, ADR-253; KAN-926, KAN-928).

One entity's events share a payload shape: `contractId`, `contractNumber` and,
since KAN-928, `reopenCount` — which life of the contract the fact is of (a
reopen starts a new one), so a consumer merging the facts out of order never
lets a cancellation of the first life close the second (ADR-347). Additive
only — consumers never require the keys (rows written before lack them; a
missing `reopenCount` means 0).

`confirmed_payload` is `sales.contract.confirmed`'s own content, the one that carries the
frozen contract (moved here from `contract.py`; KAN-617's size limit)."""

import uuid

from app.sales.models.contract import FinancingKind, SalesContract
from app.sales.services.priced_deal import has_trade_in


def contract_envelope(contract: SalesContract) -> dict[str, str | int]:
    return {
        "contractId": str(contract.id),
        "contractNumber": contract.contract_number,
        "reopenCount": contract.reopen_count or 0,
    }


def pricing_snapshot(contract: SalesContract) -> dict:
    """The price build-up as it stood at confirmation — the contract's own
    columns (WP-8 PR-7, copied from the offer at creation and, since
    KAN-67, rebuilt only while the contract is pending; confirmation
    freezes them), not a recomputation at publish time. A frozen snapshot
    that could drift would not be a snapshot.

    Entity-private figures — `margin`, `trade_in_purchase_price`,
    `cost_basis` — are DELIBERATELY absent (ADR-029). An event fans out to
    consumers nobody reviewed, so this is the easiest place in the system
    to leak them; `test_contract_confirmed_event.py` asserts their absence
    by name.
    """

    def _money(value: object) -> str | None:
        return str(value) if value is not None else None

    leasing = contract.financing == FinancingKind.LEASING

    return {
        "currency": "CHF",
        "basePrice": _money(contract.base_price),
        "optionsTotal": _money(contract.options_total),
        "listPrice": _money(contract.list_price),
        "accessoriesTotal": _money(contract.accessories_total),
        "discountAmount": _money(contract.discount_amount),
        "grossPrice": _money(contract.gross_price),
        "tradeInValue": _money(contract.trade_in_value),
        "payable": _money(contract.payable),
        # KAN-943 (Anto, 2026-12-09, 1A): a leasing deal is signed with its down payment,
        # term and kilometres per year, so they freeze with the price (additive). Only a
        # leasing contract carries them, as only its document prints them: a cash contract
        # whose term was removed may still hold the other two, which nobody signed.
        # Free inputs (S-D03): no price is computed from them. No leasing partner (2A).
        "leasingDownPayment": _money(contract.leasing_down_payment) if leasing else None,
        "leasingTermMonths": contract.leasing_term_months if leasing else None,
        "leasingKmPerYear": contract.leasing_km_per_year if leasing else None,
    }


def stock_item_named(contract: SalesContract) -> dict[str, str | None]:
    """ADR-253: the stock item a contract on a stock car names, by id and by
    its stock number (the contract's three-column copy); null otherwise."""

    return {
        "stockItemId": str(contract.stock_item_id) if contract.stock_item_id else None,
        "stockNumber": contract.stock_item_label if contract.stock_item_id else None,
    }


def created_payload(contract: SalesContract) -> dict[str, str | int | None]:
    """The buyer and the offer it came from; since KAN-1588 also the stock car the contract holds,
    which Stock's projection reads (ADR-420 (4))."""

    return {
        **contract_envelope(contract),
        **stock_item_named(contract),
        "offerId": str(contract.offer_id) if contract.offer_id is not None else None,
        "contactId": str(contract.contact_id) if contract.contact_id is not None else None,
    }


def vehicle_changed_payload(
    contract: SalesContract, *, previous: uuid.UUID | None, current: uuid.UUID | None
) -> dict[str, str | int | None]:
    """`sales.contract.vehicle_changed` (KAN-1588, ADR-420 (4)): which stock car a pending contract
    names now, and which it named before; either may be none. Ids only."""

    return {
        **contract_envelope(contract),
        "previousStockItemId": str(previous) if previous is not None else None,
        "stockItemId": str(current) if current is not None else None,
    }


def _deposit(contract: SalesContract) -> dict[str, str | None] | None:
    if contract.deposit_amount is None:
        return None
    due_date = contract.deposit_due_date
    return {"amount": str(contract.deposit_amount), "dueDate": due_date.isoformat() if due_date else None}


def confirmed_payload(contract: SalesContract) -> dict:
    """The four keys inventory's handle_sales_contract_confirmed reads
    (WP-7, plus `tradeIn.valuationId` since KAN-101) — "existing"/"manual" (not "stock"/"manual", SalesContract's own
    vocabulary) is the one translation this function exists to make —
    PLUS the frozen `pricingSnapshot` WP-8's exit criterion requires
    (ADR-046, additive) — the inventory consumer ignores `pricingSnapshot`;
    the WP-9 invoice leg is its second reader.

    `deposit` (KAN-1376, HO-02; additive): what the buyer agreed to pay
    before the handover and by when, null without one. An agreement, not a
    payment; what is agreed after signing publishes nothing (ADR-408 (3)).
    """

    manual_configuration = None
    if contract.vehicle_source == "manual":
        manual_configuration = {"vehicleLabel": contract.vehicle_label, "condition": contract.manual_vehicle_condition}
        if contract.configuration_id is not None:
            # C-F (KAN-10, FR-C-12) — additive: inventory carries it onto
            # the pipeline stock item it creates. No vehicle-mdm record is
            # written for it (ADR-070).
            manual_configuration["configurationId"] = str(contract.configuration_id)

    trade_in = None
    if has_trade_in(contract):
        # Trade-ins are always a used car by definition — there is no
        # separate condition concept on the trade-in side to carry here.
        # C-F (KAN-10): a trade-in captured through the valuation path has a
        # configuration and no vehicle-mdm record; it becomes a pipeline
        # item all the same (S-D11). KAN-189: so does one recorded by VIN
        # alone — the car is not in the register until its purchase is
        # booked (ADR-103), which is why it must become a pipeline item.
        trade_in = {"vehicleLabel": contract.trade_in_label, "condition": "used"}
        if contract.trade_in_configuration_id is not None:
            trade_in["configurationId"] = str(contract.trade_in_configuration_id)
        if contract.trade_in_valuation_id is not None:
            # KAN-101 — inventory copies this valuation's pointer onto the
            # trade-in's pipeline stock item when it creates it.
            trade_in["valuationId"] = str(contract.trade_in_valuation_id)
        if contract.trade_in_vin:
            # KAN-536 (additive; Anto, 2026-11-12, option A): the VIN the
            # contract holds for the trade-in, as stored (one spelling). Stock
            # keeps it on the pipeline item and prefills and checks the
            # purchase booking with it — the car still has no vehicle-mdm
            # record (ADR-045). Left out when the contract holds none.
            trade_in["vin"] = contract.trade_in_vin

    return {
        # ADR-253 (KAN-926, additive): the contract's number and the stock
        # item it reserves, by id and stock number — null for a manual
        # configuration, whose pipeline item Stock creates from this fact.
        **contract_envelope(contract),
        **stock_item_named(contract),
        # KAN-632 (additive): the buyer — the contact who traded the car in,
        # when there is a trade-in — named as `sales.contract.created` names
        # it, and the signature. Stock keeps both on a trade-in's pipeline item
        # and carries them on its purchase and storno events, so the contact
        # context records the former owner without asking Sales (ADR-131).
        "contactId": str(contract.contact_id) if contract.contact_id is not None else None,
        "signedAt": contract.signed_at.isoformat() if contract.signed_at is not None else None,
        "vehicleSource": "existing" if contract.vehicle_source == "stock" else "manual",
        "manualConfiguration": manual_configuration,
        "tradeIn": trade_in,
        "pricingSnapshot": pricing_snapshot(contract),
        "deposit": _deposit(contract),
    }
