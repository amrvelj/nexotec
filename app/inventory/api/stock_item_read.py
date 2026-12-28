"""The one builder of a `StockItemRead` (every route that returns one goes
through it: the stock-item routes and the pricing PUT)."""

import uuid

from sqlalchemy.orm import Session

from app.inventory.models.stock_item import StockItem
from app.inventory.schemas.stock_item import BookedOnDeleteRead, PurchaseDraftSummaryRead, StockItemRead
from app.inventory.services import stock_item as stock_item_service
from app.inventory.services.margin import car_margins
from app.inventory.services.purchase_draft import drafts_for_items
from app.inventory.services.sales_contract import contract_numbers
from app.inventory.services.stock_car_facts import NO_FACTS, car_facts_for_items
from app.inventory.services.stock_item_deletion import check_deletion
from app.vehicle.public import current_plates


def stock_item_reads(db: Session, items: list[StockItem], *, group_id: uuid.UUID) -> list[StockItemRead]:
    """ageingBucket and daysInStock are computed here (PR-7), never stored — every endpoint
    that returns a StockItemRead goes through this one place so it can't
    be forgotten on a new call site. KAN-920: so is the number of the
    contract holding a reserved car, from Stock's own projection of Sales'
    contracts (one query for the page; ADR-131, Stock never asks Sales).
    KAN-1129 PR-4b (ADR-361): so is each car's current Kontrollschild, Vehicle's answer for the
    page's cars in the caller's group's register (`vehicle.public.current_plates`, one query,
    plain values; rule 2) — never stored on the item.
    KAN-1265 PR 4 (KAN-1327): so are each car's cost basis and margin (`services/margin.py`:
    one query for the page's landed costs, one read of the Betrieb), and since PR 14b-1 those landed costs
    themselves, the «Nebenkosten» of «Einkauf · intern».
    KAN-1265 PR 13a: so is the purchase draft begun on a car (who began it and when), one query.
    KAN-1321: so are each car's «Treibstoff», «Getriebe» and «PS», Vehicle's answer for the page's
    cars (`services/stock_car_facts.py`, one call, plain values) — never stored on the item.
    KAN-926: so is why each car cannot be deleted, from the rule the DELETE itself refuses by
    (`services/stock_item_deletion.py`, one query per fact for the page's pipeline cars), and what is
    booked on it, which «Löschen» names first (KAN-1727).
    """

    numbers = (
        contract_numbers(
            db,
            tenant_id=items[0].tenant_id,
            contract_ids={i.reserved_by_contract_id for i in items if i.reserved_by_contract_id is not None},
        )
        if items
        else {}
    )
    plates = current_plates(db, group_id=group_id, vehicle_ids=[i.vehicle_id for i in items if i.vehicle_id is not None])
    margins = car_margins(db, items)
    facts = car_facts_for_items(db, items)
    drafts = drafts_for_items(db, items)
    deletions = check_deletion(db, items, drafted=drafts.keys())
    return [
        StockItemRead.model_validate(item, from_attributes=True).model_copy(
            update={
                **stock_item_service.derived_read_fields(item),
                "reserved_by_contract_number": (
                    numbers.get(item.reserved_by_contract_id) if item.reserved_by_contract_id is not None else None
                ),
                "plate": plates.get(item.vehicle_id) if item.vehicle_id is not None else None,
                "cost_basis": margins[item.id].cost_basis,
                "margin": margins[item.id].margin,
                "margin_percent": margins[item.id].margin_percent,
                "landed_cost_total": margins[item.id].landed_cost_total,
                "fuel_type": facts.get(item.id, NO_FACTS).fuel_type,
                "transmission": facts.get(item.id, NO_FACTS).transmission,
                "power_ps": facts.get(item.id, NO_FACTS).power_ps,
                "purchase_draft": (
                    PurchaseDraftSummaryRead.model_validate(drafts[item.id], from_attributes=True)
                    if item.id in drafts
                    else None
                ),
                "delete_blocked_by": list(deletions[item.id].held_by),
                "booked_on_delete": (
                    BookedOnDeleteRead.model_validate(booked, from_attributes=True)
                    if (booked := deletions[item.id].booked) is not None
                    else None
                ),
            }
        )
        for item in items
    ]


def stock_item_read(db: Session, item: StockItem, *, group_id: uuid.UUID) -> StockItemRead:
    return stock_item_reads(db, [item], group_id=group_id)[0]
