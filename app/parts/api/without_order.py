"""T11 «Teile ohne Auftrag» (KAN-1006 PR-2; slice 2, sections 3.6 and 3.19; ruling 193).

Every Betrieb with Aftersales has the list, with or without the switch «Parts» (section 3.19), so
the router carries `aftersales` alone. Reading is the matrix row `parts` (the desk, the parts store
and the auditor; the technician is on no row), writing off its write side: the role Parts and the
manager (ruling 193). The purchase price and its value travel in one block, null without «see
purchase prices and cost» (check 153).

«Für anderen Auftrag» is a call of the order (ADR-273): it is not served here but from the order's
side, through `parts.public.assign_to_purpose` (KAN-1006 PR-3 builds the order's dialog).
"""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.idempotent_route import IdempotentRoute
from app.core.permissions import (
    ModuleCode,
    ReadModule,
    may_read,
    read_settings_of,
    require_entitlement,
    require_module_read,
    require_read,
    require_write,
)
from app.db import get_db
from app.parts.api.master_data import guard
from app.parts.models.article import Article
from app.parts.models.master_data import PartsReasonKind, Reason, Unit
from app.parts.schemas.without_order import (
    PartsWithoutOrderList,
    PartWithoutOrderCostRead,
    PartWithoutOrderRead,
    PartWriteOffCreate,
    PartWriteOffRead,
)
from app.parts.services import without_order
from app.parts.services.purchase_values import PartWithoutOrderView

router = APIRouter(
    tags=["parts-without-order"],
    route_class=IdempotentRoute,
    dependencies=[Depends(require_entitlement(ModuleCode.AFTERSALES)), Depends(require_module_read(ReadModule.WORKSHOP))],
)

_BASE = "/dealerships/{dealership_id}/parts/without-order"
_READ = require_read("parts")
_WRITE = require_write("parts")


def _sees_cost(db: Session, principal: Principal) -> bool:
    return may_read(
        "parts_purchase_prices",
        roles=principal.roles,
        is_dealer_manager=principal.is_dealer_manager,
        settings=read_settings_of(db, principal),
    )


def _reads(db: Session, views: list[PartWithoutOrderView], *, sees_cost: bool) -> list[PartWithoutOrderRead]:
    articles = {
        row.id: row for row in db.scalars(select(Article).where(Article.id.in_({view.article_id for view in views})))
    }
    units = {
        row.id: row.name
        for row in db.scalars(select(Unit).where(Unit.id.in_({article.unit_id for article in articles.values()})))
    }
    return [
        PartWithoutOrderRead(
            id=view.part_without_order_id,
            cause=view.cause,
            article_id=view.article_id,
            article_number=articles[view.article_id].number,
            article_name=articles[view.article_id].name,
            unit=units.get(articles[view.article_id].unit_id),
            location_id=view.location_id,
            location_name=view.location_label,
            purchase_order_id=view.purchase_order_id,
            purchase_order_number=view.purchase_order_number,
            supplier_contact_id=view.supplier_contact_id,
            supplier_name=view.supplier_label,
            came_with_order_number=view.came_with_order_number,
            quantity=view.quantity,
            since=view.since,
            cost=PartWithoutOrderCostRead(unit_value=view.unit_value, value=view.value) if sees_cost else None,
        )
        for view in views
    ]


@router.get(_BASE, response_model=PartsWithoutOrderList, description="What lies on the list «Teile ohne Auftrag» now.")
def list_parts_without_order(
    dealership_id: uuid.UUID, principal: Principal = Depends(_READ), db: Session = Depends(get_db)
):
    guard(db, dealership_id, principal)
    views = without_order.parts_without_order(db, dealership_id=dealership_id)
    listed = db.scalar(
        select(Reason.id)
        .where(Reason.tenant_id == dealership_id, Reason.kind == PartsReasonKind.WRITE_OFF)
        .limit(1)
    )
    return PartsWithoutOrderList(
        items=_reads(db, views, sees_cost=_sees_cost(db, principal)), write_off_reasons_listed=listed is not None
    )


@router.post(
    f"{_BASE}/{{part_without_order_id}}/write-off",
    response_model=PartWriteOffRead,
    status_code=201,
    description="«Abschreiben»: pieces of one row leave the list, numbered, with a reason (ruling 193).",
)
def write_off_part(
    dealership_id: uuid.UUID,
    part_without_order_id: uuid.UUID,
    body: PartWriteOffCreate,
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    guard(db, dealership_id, principal)
    done = without_order.write_off(
        db,
        dealership_id=dealership_id,
        actor_id=principal.user_id,
        part_without_order_id=part_without_order_id,
        quantity=body.quantity,
        reason_id=body.reason_id,
        reason_text=body.reason_text,
    )
    answer = PartWriteOffRead(
        id=done.write_off_id,
        document_number=done.document_number,
        quantity=done.quantity,
        reason=done.reason,
        remaining=_reads(db, [done.remaining], sees_cost=_sees_cost(db, principal))[0],
    )
    db.commit()
    return answer
