"""The one builder of a `StockItemRead` (every route that returns one goes
through it: the stock-item routes and the pricing PUT)."""

from sqlalchemy.orm import Session

from app.inventory.models.stock_item import StockItem
from app.inventory.schemas.stock_item import StockItemRead
from app.inventory.services import stock_item as stock_item_service
from app.inventory.services.sales_contract import contract_numbers


def stock_item_reads(db: Session, items: list[StockItem]) -> list[StockItemRead]:
    """ageingBucket and daysInStock are computed here (PR-7), never stored — every endpoint
    that returns a StockItemRead goes through this one place so it can't
    be forgotten on a new call site. KAN-920: so is the number of the
    contract holding a reserved car, from Stock's own projection of Sales'
    contracts (one query for the page; ADR-131, Stock never asks Sales).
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
    return [
        StockItemRead.model_validate(item, from_attributes=True).model_copy(
            update={
                **stock_item_service.derived_read_fields(item),
                "reserved_by_contract_number": (
                    numbers.get(item.reserved_by_contract_id) if item.reserved_by_contract_id is not None else None
                ),
            }
        )
        for item in items
    ]


def stock_item_read(db: Session, item: StockItem) -> StockItemRead:
    return stock_item_reads(db, [item])[0]
