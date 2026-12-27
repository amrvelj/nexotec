"""ADR-041 — freeze the vehicle specification once, at generation time,
never re-read from live catalogue/stock data afterward (WP-8 PR-3).
What the car cost is no part of it (KAN-1327): `pricing.py` reads the cost
basis from Stock. A snapshot frozen before KAN-1327 still carries the cost's
parts; nothing reads them (`schemas/version.py` withholds them).

KAN-67 (ADR-083): the same freeze serves a pending contract — `deal` is an
offer or a contract, and a contract's factory-option lines hang off
`contract_id`. A confirmed contract is never re-frozen: its edit routes
refuse before this is reached.
"""

from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.inventory.public import get_stock_item_pricing
from app.sales.models.line_item import LineItemKind, SalesLineItem
from app.sales.services.car_facts import snapshot_car_facts
from app.sales.services.priced_deal import PricedDeal, line_item_owner, line_item_owner_clause
from app.sales.services.pricing import resolve_discount
from app.vehicle.public import HostConfiguration, get_configuration_for_host


@dataclass(frozen=True)
class _SellerEdit:
    """What a seller may have done to a factory-option line (FR-S-07)."""

    included: bool
    discount_type: str | None
    discount_value: Decimal | None
    discount_suppressed_reason: str | None

    @classmethod
    def of(cls, row: SalesLineItem) -> "_SellerEdit":
        return cls(row.included, row.discount_type, row.discount_value, row.discount_suppressed_reason)

    def apply(self, row: SalesLineItem) -> None:
        row.included = self.included
        if self.discount_type is not None and self.discount_value is not None:
            row.discount_type = self.discount_type
            row.discount_value = self.discount_value
            row.discount_suppressed_reason = self.discount_suppressed_reason
            row.discount_resolved_amount = resolve_discount(self.discount_type, self.discount_value, row.unit_price)


def _frozen_labels(labels: dict[str, str]) -> dict[str, str | None]:
    """KAN-595 — a price line's provider texts as the line's four label
    columns, cut to the column like `label`."""

    return {
        f"label_{language}": (labels.get(language) or None) and labels[language][:200]
        for language in ("de", "fr", "it", "en")
    }


def _vehicle_identity(deal: PricedDeal, configuration: HostConfiguration | None) -> str | None:
    """What "the same vehicle" means for re-freeze purposes — a different
    stock item, edited manual details, or (C-F) a different configuration
    or a new version of the same one, are all a genuine vehicle change;
    anything else re-running this function is a no-op.
    """

    if deal.vehicle_source == "stock" and deal.stock_item_id is not None:
        return f"stock:{deal.stock_item_id}"
    if configuration is not None:
        return f"configuration:{configuration.id}:{configuration.version}"
    if deal.vehicle_source == "manual" and deal.vehicle_label is not None:
        return f"manual:{deal.vehicle_label}:{deal.manual_vehicle_condition}"
    return None


def freeze_vehicle_snapshot(db: Session, *, deal: PricedDeal, force: bool = False) -> bool:
    """Idempotent per vehicle identity: freezing twice for the SAME
    vehicle is a no-op (the confirmed reference prototype's own footer,
    verbatim: "a later catalogue correction never changes an existing
    offer"). Re-freezes — dropping and rebuilding the frozen factory-option
    line items — only when the vehicle identity itself changed since the
    last freeze. Returns True iff it froze/re-froze.

    `force` (KAN-553, ADR-115): the seller's «Aktualisieren» after Stock
    changed the same car — re-freeze although the identity is unchanged.
    The seller's edits to the factory-option lines (a deselection, a
    per-line discount) are kept, matched by code and label, as for a new
    version of the same configuration. Only that explicit action passes it;
    ADR-041's freeze at generation stands for every other caller.
    """

    configuration = None
    if deal.vehicle_source == "manual" and deal.configuration_id is not None:
        configuration = get_configuration_for_host(db, tenant_id=deal.tenant_id, configuration_id=deal.configuration_id)
    identity = _vehicle_identity(deal, configuration)
    if identity is None:
        return False

    existing = deal.vehicle_snapshot or {}
    same_vehicle = deal.vehicle_snapshot_frozen_at is not None and existing.get("_identity") == identity
    if same_vehicle and not force:
        return False

    # C-F (KAN-10): a new version of the SAME configuration (the advisor
    # reopened and saved it) keeps what the seller did to its lines — a
    # deselection or a per-line discount — matched by code. A different
    # configuration or vehicle starts clean.
    kept: dict[tuple[str, str], _SellerEdit] = {}
    if (configuration is not None and existing.get("configurationId") == str(configuration.id)) or (
        force and same_vehicle
    ):
        kept = {
            (row.code, row.label): _SellerEdit.of(row)
            for row in db.scalars(
                select(SalesLineItem).where(
                    line_item_owner_clause(deal), SalesLineItem.kind == LineItemKind.FACTORY_OPTION
                )
            ).all()
        }

    db.execute(
        delete(SalesLineItem).where(line_item_owner_clause(deal), SalesLineItem.kind == LineItemKind.FACTORY_OPTION)
    )

    if deal.vehicle_source == "stock" and deal.stock_item_id is not None:
        pricing = get_stock_item_pricing(db, tenant_id=deal.tenant_id, stock_item_id=deal.stock_item_id)
        if deal.stock_item_label is None:
            # KAN-157 (rule 2): the stock number, copied once with the price
            # this read already brings (Anto, 2026-11-03, option A).
            deal.stock_item_label = pricing["stockNumber"]
        # KAN-1167 (rule 1): a stock car's name is Stock's fact, read with the price on every
        # freeze — the car chosen, or the seller's «Aktualisieren» after Stock renamed it — and
        # never the text a client sent (deal_editing drops it). The stock number never changes,
        # so stock_item_denorm_refreshed_at is when the pair (number, name) was last read.
        deal.vehicle_label = pricing["vehicleLabel"]
        deal.stock_item_denorm_refreshed_at = utcnow()
        snapshot = {
            "_identity": identity,
            "vehicleLabel": deal.vehicle_label,
            "condition": pricing["condition"],
            "basePrice": str(pricing["basePrice"]) if pricing["basePrice"] is not None else None,
            # KAN-62 — not read by build_up() (which only ever consumes
            # basePrice, already resolved above with the correct fallback
            # for the no-options case); frozen purely so a later reader can
            # see what the stock item's own list/effective price actually
            # were at generation time, distinct from whichever one ended up
            # supplying basePrice.
            "listPrice": str(pricing["listPrice"]) if pricing["listPrice"] is not None else None,
            "effectivePrice": str(pricing["effectivePrice"]) if pricing["effectivePrice"] is not None else None,
        }
        for position, option in enumerate(pricing["options"]):
            row = SalesLineItem(
                tenant_id=deal.tenant_id,
                **line_item_owner(deal),
                kind=LineItemKind.FACTORY_OPTION,
                code=option["code"],
                label=option["label"],
                unit_price=Decimal(option["price"]),
                quantity=1,
                included=True,
                position=position,
                # KAN-665: the configuration's four texts, as Path B (KAN-595).
                **_frozen_labels(option.get("labels") or {}),
            )
            # KAN-553: a forced re-freeze of the same car keeps the seller's
            # edits to its lines (empty otherwise).
            kept_edit = kept.get((row.code, row.label))
            if kept_edit is not None:
                kept_edit.apply(row)
            db.add(row)
    elif configuration is not None:
        # C-F (KAN-10, FR-C-12) — Path B through the configurator. The
        # configuration's price lines (selected options, colour and wheels
        # surcharges; FR-C-03) become this offer's factory-option lines,
        # which build_up() sums and the document itemises; the base price
        # was prefilled into manual_base_price when it was attached. The
        # ADR-071 specification block is frozen here — its third carrier.
        # Still no stock item and no known cost (S-D09/ADR-045).
        snapshot = {
            "_identity": identity,
            "vehicleLabel": deal.vehicle_label,
            "condition": deal.manual_vehicle_condition,
            "configurationId": str(configuration.id),
            "configurationVersion": configuration.version,
            "basePrice": None,
            "basePriceYear": configuration.base_price_year,
            "spec": configuration.spec,
        }
        for position, line in enumerate(configuration.price_lines):
            code, label = line.code or line.kind, line.label[:200]
            row = SalesLineItem(
                tenant_id=deal.tenant_id,
                **line_item_owner(deal),
                kind=LineItemKind.FACTORY_OPTION,
                code=code,
                label=label,
                unit_price=line.price,
                quantity=1,
                included=True,
                position=position,
                **_frozen_labels(line.labels),
            )
            edit = kept.get((code, label))
            if edit is not None:
                edit.apply(row)
            db.add(row)
    else:
        # Manual configuration — no stock item, no known cost, no options
        # to itemize (S-D09/ADR-045: this never touches inventory).
        snapshot = {
            "_identity": identity,
            "vehicleLabel": deal.vehicle_label,
            "condition": deal.manual_vehicle_condition,
            "basePrice": None,
        }

    # KAN-1329 (ADR-436): which car it is, for the printed offer and Kaufvertrag.
    deal.vehicle_snapshot = {**snapshot, **snapshot_car_facts(db, deal=deal)}
    deal.vehicle_snapshot_frozen_at = utcnow()
    # KAN-553: whatever Stock changed concerned the car frozen before; a
    # fresh freeze (another car, or «Aktualisieren») starts clean.
    deal.vehicle_changed_at = None
    deal.vehicle_changed_fields = None
    deal.vehicle_removed_from_stock_at = None  # KAN-926: Stock answered for this car just now
    deal.vehicle_change_dismissed_at = None
    deal.vehicle_change_dismissed_prices = None
    db.flush()
    return True


def carry_seller_lines(db: Session, *, source: PricedDeal, target: PricedDeal) -> bool:
    """KAN-1564 (FR-S-23): a copy offers every line its source offered. The seller's accessory lines
    are copied as new rows of the target; the target's factory-option lines, frozen anew from its car,
    take the seller's deselection and per-line discount of the source's line of the same code and
    label (as a re-freeze of the same car keeps them, KAN-553). A line the source's car no longer
    has is not invented; a per-line discount is resolved again against the target's own price.
    Returns whether an accessory was copied: the target then has a price to build even without a car."""

    source_rows = db.scalars(
        select(SalesLineItem)
        .where(SalesLineItem.tenant_id == source.tenant_id, line_item_owner_clause(source))
        .order_by(SalesLineItem.position)
    ).all()
    edits = {
        (row.code, row.label): _SellerEdit.of(row) for row in source_rows if row.kind == LineItemKind.FACTORY_OPTION
    }
    for row in db.scalars(
        select(SalesLineItem).where(line_item_owner_clause(target), SalesLineItem.kind == LineItemKind.FACTORY_OPTION)
    ).all():
        edit = edits.get((row.code, row.label))
        if edit is not None:
            edit.apply(row)
    copied = False
    for row in source_rows:
        if row.kind != LineItemKind.ACCESSORY:
            continue
        copied = True
        db.add(
            SalesLineItem(
                tenant_id=target.tenant_id,
                **line_item_owner(target),
                kind=LineItemKind.ACCESSORY,
                code=row.code,
                label=row.label,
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
    return copied
