"""The vehicle-and-price edit an offer draft and a pending contract share
(KAN-67, ADR-083): FR-S-05's Path A (a stock item), Path B (the
configurator, `build` mode only) and a manually described vehicle, the
seller's base price and discount, the leasing figures (KAN-943), a contract's
deposit (KAN-1376) — then the snapshot freeze and the price build-up, re-run
on every touch. `update_offer` and `update_contract` each
check their own host's rules (editable state, contact) and hand the rest
to this one function, so the two can never price the same input
differently.
"""

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.sales.models.contract import FinancingKind, SalesContract
from app.sales.models.line_item import LineItemKind, SalesLineItem
from app.sales.services.configuration_reference import SLOT_VEHICLE, publish_configuration_attached
from app.sales.services.contract_deposit import (
    DEPOSIT_FIELDS,
    complete_deposit_changes,
    require_deposit_within_payable,
    require_valid_deposit,
)
from app.sales.services.priced_deal import PricedDeal, line_item_owner_clause
from app.sales.services.pricing import apply_build_up, require_discount_within
from app.sales.services.snapshot import freeze_vehicle_snapshot
from app.vehicle.public import CONFIGURATION_MODE_BUILD, get_configuration_for_host


def apply_vehicle_and_pricing_changes(
    db: Session, *, deal: PricedDeal, changes: dict[str, Any], actor_id: uuid.UUID | None, host: str
) -> None:
    """`changes` is the request's `model_dump(exclude_unset=True)` with any
    host-specific keys already taken out; every remaining key is a plain
    column on both SalesOffer and SalesContract. A discount this write sets is
    refused when larger than the price the same write leaves (KAN-1328) — so
    an amount is refused on a deal without a car, which has no price yet; a
    discount sent as it stands is not. `host` names the caller in
    a configuration-mode refusal ("offer workspace", "contract"). Bumps the
    version and flushes; does not commit — the caller owns the transaction.
    """

    stock_item_before = deal.stock_item_id
    discount_before = (deal.discount_type, deal.discount_value)
    if "vehicle_source" in changes and changes["vehicle_source"] is None:
        # KAN-948: `vehicleSource: null` takes the car off the deal — the
        # vehicle fields, the configuration, the price the car brought and
        # everything frozen from it. The seller's own inputs that belong to
        # the deal (discount, accessories) stay.
        for field in (*_VEHICLE_FIELDS, "configuration_id", "manual_base_price"):
            changes.pop(field, None)
        _remove_vehicle(db, deal=deal)
    elif "configuration_id" in changes:
        _attach_configuration(
            db, deal=deal, configuration_id=changes.pop("configuration_id"), changes=changes, host=host
        )
    elif changes.get("vehicle_source") == "stock":
        # Path A replaces Path B — a stock car carries no configuration.
        _clear_configuration(deal)
    if changes.get("vehicle_source") == "manual":
        # A manual car is none of Stock's: the id of the stock car it replaces would name the
        # wrong one once the contract is signed (its pipeline car, its cost: KAN-144, KAN-1067).
        changes["stock_item_id"] = None
    if changes.get("vehicle_source", deal.vehicle_source) == "stock":
        # KAN-1167: a stock car's name is Stock's fact; the snapshot freeze below copies it
        # through inventory.public. A `vehicleLabel` sent for a stock car is ignored, so a
        # client can neither leave the deal nameless nor name another car.
        changes.pop("vehicle_label", None)

    complete_deposit_changes(changes)
    for field, value in changes.items():
        setattr(deal, field, value)
    if isinstance(deal, SalesContract) and not _LEASING_FIELDS.isdisjoint(changes):
        # KAN-943: the contract states its financing; it follows the figures.
        deal.financing = financing_of(deal)
    if deal.stock_item_id != stock_item_before:
        # KAN-157: the stock number names the car it was copied for; the
        # freeze below copies the new car's.
        deal.stock_item_label = None
        deal.stock_item_denorm_refreshed_at = None

    deal.updated_by = actor_id
    deal.version += 1
    db.flush()

    # WP-8 PR-3 — re-derive pricing on every touch, not behind a separate
    # "build" button: FR-S-05's autosave is live, and freeze_vehicle_snapshot
    # is itself idempotent per vehicle identity, so this is cheap and safe
    # to call unconditionally once a vehicle exists.
    if freeze_vehicle_snapshot(db, deal=deal):
        db.flush()
    discount_is_new = (deal.discount_type, deal.discount_value) != discount_before
    if deal.vehicle_snapshot is not None:
        apply_build_up(db, deal=deal, judge_discount=discount_is_new)
        db.flush()
    elif discount_is_new:
        # No car, no price: judged as 0, since the write that adds the car would not judge it.
        require_discount_within(deal.discount_type, deal.discount_value, deal.total_before_discount or Decimal(0))
    # KAN-1376: judged once the price is the edit's own, so a price and a deposit sent together
    # are judged together. The day only when the deposit is edited.
    if isinstance(deal, SalesContract) and not DEPOSIT_FIELDS.isdisjoint(changes):
        require_valid_deposit(deal)
    else:
        require_deposit_within_payable(deal)


def financing_of(deal: PricedDeal) -> FinancingKind:
    """KAN-943 — how a deal is financed, from its leasing figures: a deal with
    a leasing term is a leasing deal, any other a cash sale. One rule for a
    contract made from an offer (`create_contract`) and a pending contract's
    edit. Leasing figures are free inputs (S-D03): they never touch the price
    build-up."""

    return FinancingKind.LEASING if deal.leasing_term_months is not None else FinancingKind.CASH


# KAN-943: the leasing figures, columns of both hosts (LeasingFiguresUpdate).
_LEASING_FIELDS = frozenset({"leasing_down_payment", "leasing_term_months", "leasing_km_per_year"})

_VEHICLE_FIELDS = ("vehicle_source", "stock_item_id", "vehicle_label", "manual_vehicle_condition")

# What build_up() materialises: a deal without a car has no price yet.
_BUILD_UP_FIELDS = (
    "base_price",
    "options_total",
    "list_price",
    "accessories_total",
    "total_before_discount",
    "discount_amount",
    "gross_price",
    "cost_basis",
    "margin",
    "payable",
)


def _remove_vehicle(db: Session, *, deal: PricedDeal) -> None:
    """KAN-948 — the deal back to "no car": the snapshot frozen for the old
    car and its factory-option lines go with it (ADR-041 freezes per car;
    the next car freezes its own), so no figure of the removed car survives
    on the deal. Stock's change flag concerned that car too."""

    for field in _VEHICLE_FIELDS:
        setattr(deal, field, None)
    deal.manual_base_price = None
    _clear_configuration(deal)
    db.execute(
        delete(SalesLineItem).where(line_item_owner_clause(deal), SalesLineItem.kind == LineItemKind.FACTORY_OPTION)
    )
    deal.vehicle_snapshot = None
    deal.vehicle_snapshot_frozen_at = None
    for field in _BUILD_UP_FIELDS:
        setattr(deal, field, None)
    deal.vehicle_changed_at = None
    deal.vehicle_changed_fields = None
    deal.vehicle_removed_from_stock_at = None
    deal.vehicle_change_dismissed_at = None
    deal.vehicle_change_dismissed_prices = None


def _clear_configuration(deal: PricedDeal) -> None:
    deal.configuration_id = None
    deal.configuration_label = None
    deal.configuration_label_refreshed_at = None


def _attach_configuration(
    db: Session, *, deal: PricedDeal, configuration_id: uuid.UUID | None, changes: dict, host: str
) -> None:
    """FR-C-12 — Path B's configurator hands back a configuration id. The
    offer workspace and the contract accept **`build` mode only** (PRD
    v1.4): a used car being sold comes from stock through Path A, and a
    trade-in goes through the valuation path. A `record` configuration here
    is a 422, so the mode matrix holds at the API, not only in the overlay.

    Attaching makes the vehicle container a configuration (`manual`, no
    stock item), labels it, and prefills the base price from the
    configuration unless this PATCH sets one or the same configuration was
    already attached (the seller's own figure stands). The option and surcharge
    price lines arrive with the snapshot freeze that follows.
    """

    if configuration_id is None:
        _clear_configuration(deal)
        return
    configuration = get_configuration_for_host(db, tenant_id=deal.tenant_id, configuration_id=configuration_id)
    configuration.require_mode(host=host, allowed=(CONFIGURATION_MODE_BUILD,))
    is_new_configuration = deal.configuration_id != configuration.id
    deal.configuration_id = configuration.id
    deal.configuration_label = configuration.label
    deal.configuration_label_refreshed_at = utcnow()
    deal.vehicle_source = "manual"
    deal.stock_item_id = None
    deal.vehicle_label = configuration.label
    deal.manual_vehicle_condition = "new"
    for field in ("vehicle_source", "stock_item_id", "vehicle_label", "manual_vehicle_condition"):
        changes.pop(field, None)
    # Re-attaching the same configuration (the advisor reopened and saved
    # it) never overwrites a base price the seller set.
    if "manual_base_price" not in changes and (is_new_configuration or deal.manual_base_price is None):
        deal.manual_base_price = configuration.base_price
    if is_new_configuration:
        # KAN-270: vehicle keeps a configuration a host took for good.
        publish_configuration_attached(db, deal=deal, configuration_id=configuration.id, slot=SLOT_VEHICLE)
