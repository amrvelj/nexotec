"""KAN-862 (ADR-242, KAN-270) — vehicle's daily purge of configurations no host ever took asks
the workshop which of them an order or a stay names now: the safety net beside
`aftersales.service_order.configuration_attached`, which carries `configurationId`
(`app/vehicle/services/configuration_retention.py`). Every order and stay counts, in every
Betrieb, whatever its state — a reference is never deleted under its host. SELECTs only; the
caller batches the ids. The workshop's configurations are never fenced from record writers
(`app/configuration_host_registry.py`)."""

import uuid
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.aftersales.models.service_order import ServiceOrder
from app.aftersales.models.service_stay import ServiceStay


def referenced_configuration_ids(db: Session, configuration_ids: Iterable[uuid.UUID]) -> set[uuid.UUID]:
    ids = list(dict.fromkeys(configuration_ids))
    if not ids:
        return set()
    held: set[uuid.UUID] = set()
    for column in (ServiceOrder.vehicle_configuration_id, ServiceStay.vehicle_configuration_id):
        held.update(value for value in db.scalars(select(column).where(column.in_(ids))) if value is not None)
    return held


def vehicles_named_by_service_orders(
    db: Session, *, after: uuid.UUID | None, limit: int
) -> list[tuple[uuid.UUID, uuid.UUID, uuid.UUID]]:
    """KAN-1339: (order, Betrieb, vehicle-mdm record) of every Betrieb's workshop orders that name
    one, whatever their state, by id, a page of `limit` after `after`: for the daily fill of the
    cars a dealer group knows (`app/group_vehicle_fill.py`). Ids only, a SELECT only."""

    stmt = (
        select(ServiceOrder.id, ServiceOrder.tenant_id, ServiceOrder.vehicle_id)
        .where(ServiceOrder.vehicle_id.is_not(None))
        .order_by(ServiceOrder.id)
        .limit(limit)
    )
    if after is not None:
        stmt = stmt.where(ServiceOrder.id > after)
    return [(row_id, tenant_id, vehicle_id) for row_id, tenant_id, vehicle_id in db.execute(stmt) if vehicle_id]
