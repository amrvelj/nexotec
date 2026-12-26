"""What makes a contract complete enough to sign or to print (KAN-66,
KAN-67): a vehicle and a price. One definition, read by
`contract.confirm_contract` and `document.generate_contract_document`, so
the two refusals can never disagree about what "complete" means.

Mirrors the offer side's own completeness gate (compute_containers:
pricing can never be "complete" without a vehicle first), so the vehicle is
named before the price when both are missing.

KAN-955 adds what only signing asks: the cars it puts into stock name their brand and model, and
the signed contract calls them by those names.
"""

import dataclasses

from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.core.errors import ConflictError, UnprocessableEntityError
from app.sales.models.contract import SalesContract
from app.sales.models.offer import SalesOffer
from app.vehicle.public import HostConfiguration, get_configuration_for_host


def has_vehicle(deal: SalesOffer | SalesContract) -> bool:
    """Also the vehicle container's "complete" on an offer or a contract
    (priced_deal.compute_containers) — one definition for both."""

    return deal.vehicle_source is not None and (deal.stock_item_id is not None or deal.vehicle_label is not None)


def has_base_price(deal: SalesOffer | SalesContract) -> bool:
    """A REAL price to build from, not merely `gross_price is not None`:
    build_up() always materializes a figure, including Decimal(0) for a car
    whose base price was never entered — that is not "priced" (WP-8 PR-3)."""

    return (deal.vehicle_source == "manual" and deal.manual_base_price is not None) or (
        deal.vehicle_source == "stock"
        and deal.vehicle_snapshot is not None
        and deal.vehicle_snapshot.get("basePrice") is not None
    )


def is_priced_without_inputs(contract: SalesContract) -> bool:
    """KAN-67 — a contract that carries price figures but none of the inputs
    they were built from: copied from an offer before contracts kept their
    inputs, and not backfilled because its offer has since changed
    (migration 381b0c2c67dc). Its figures stand as they are; rebuilding them
    from nothing would rewrite its price, so it is not editable."""

    return contract.vehicle_snapshot is None and contract.gross_price is not None


def has_price(contract: SalesContract) -> bool:
    """What confirmation and printing require: a price figure. CHF 0.00 —
    what a car whose base price was never entered builds to — counts
    (Anto, 2026-10-10, KAN-67: "allow CHF 0.00"); only an empty price is
    `missing_price`. The pricing container still says "in progress" for
    it (has_base_price), as a hint, not a gate."""

    return contract.gross_price is not None


def require_complete(contract: SalesContract, *, action: str) -> None:
    """Raises a 409 naming `missing_vehicle` or `missing_price` in
    `details.reason`. `action` completes the English message ("confirmed",
    "printed"); the UI localises by the reason, never the message."""

    if not has_vehicle(contract):
        raise ConflictError(
            f"Contract {contract.contract_number} has no vehicle — cannot be {action}.",
            details={"reason": "missing_vehicle"},
        )
    if not has_price(contract):
        raise ConflictError(
            f"Contract {contract.contract_number} has no price — cannot be {action}.",
            details={"reason": "missing_price"},
        )


@dataclasses.dataclass(frozen=True)
class CarsForStock:
    """The configurations of the cars a signing puts into stock, as the gate below read them; None
    for a car without one, or no such car."""

    ordered: HostConfiguration | None = None
    trade_in: HostConfiguration | None = None


def require_brand_and_model_for_stock(db: Session, contract: SalesContract) -> CarsForStock:
    """KAN-955 (Anto, 2026-12-15): a stock car needs at least brand and model. Signing puts two cars
    into the pipeline, each named by its configuration: the one ordered for the contract (Path B) and
    a trade-in taken in through a valuation. Stock's consumer cannot refuse a fact, so the signing
    does, by the configurations as they stand now: 422, with a reason of its own for each car. An
    offer and a pending contract hold such a configuration freely; neither is a car in stock. A car
    without a configuration is free text and has no brand or model to judge. Returns what it judged,
    for `name_cars_as_configured`."""

    ordered = trade_in = None
    if contract.vehicle_source == "manual" and contract.configuration_id is not None:
        ordered = get_configuration_for_host(
            db, tenant_id=contract.tenant_id, configuration_id=contract.configuration_id
        )
        ordered.require_brand_and_model()
    if contract.trade_in_configuration_id is not None:
        trade_in = get_configuration_for_host(
            db, tenant_id=contract.tenant_id, configuration_id=contract.trade_in_configuration_id
        )
        if trade_in.missing_names:
            raise UnprocessableEntityError(
                f"The trade-in of contract {contract.contract_number} enters stock when the contract is confirmed; "
                "its configuration needs at least brand and model.",
                details={"reason": "trade_in_needs_brand_and_model", "fields": trade_in.missing_names},
            )
    return CarsForStock(ordered=ordered, trade_in=trade_in)


def name_cars_as_configured(contract: SalesContract, cars: CarsForStock) -> None:
    """The contract's own copies of the names (rule 2), as the gate just read them. A configuration
    completed in the configurator changes its name without the contract being told, and Stock names
    both cars by the contract's copy: judged as «Audi A4», they would enter as «Audi». In the
    signing's transaction, before its document, its version and its event are built. Names only:
    price, options and the frozen specification stay as the seller last took them (ADR-041)."""

    now = utcnow()
    if cars.ordered is not None:
        contract.vehicle_label = contract.configuration_label = cars.ordered.label
        contract.configuration_label_refreshed_at = now
        if contract.vehicle_snapshot is not None:
            # The name the signed version keeps, which the history compares with the contract's.
            contract.vehicle_snapshot = {**contract.vehicle_snapshot, "vehicleLabel": cars.ordered.label}
    if cars.trade_in is not None:
        contract.trade_in_label = cars.trade_in.label
        contract.trade_in_configuration_label_refreshed_at = now
