"""What another context's nightly reconciliation checks against Aftersales' `service_order` table
(rule 10; ADR-107), built here so the mapped `ServiceOrder` class never leaves aftersales (ADR-162).

- `service_order_vehicle_check` (KAN-1339): a workshop order naming a vehicle-mdm record that the
  caller's own condition says is missing, for Vehicle's projection of the cars a dealer group knows.

Builders only: each reads nothing itself, the reconciliation run executes it. An order is
Betrieb-owned, so they are confined to the reconciliation modules
(`tests/architecture/test_named_vehicle_checks_only_in_reconciliation.py`).
"""

import datetime as dt
from collections.abc import Callable
from typing import Any

from sqlalchemy import ColumnElement

from app.aftersales.models.service_order import ServiceOrder
from app.core.base import utcnow
from app.core.reconciliation import StateCheck

# (vehicle record, the row's Betrieb or dealer group) -> the caller does not know it (KAN-1339).
_Missing = Callable[[Any, Any], ColumnElement[bool]]


def service_order_vehicle_check(*, label: str, grace: dt.timedelta, missing: _Missing) -> StateCheck:
    """KAN-1339 (rule 10): a workshop order naming a vehicle-mdm record, last changed more than
    `grace` ago, for which `missing(vehicle_id, tenant_id)`, the caller's condition over its own
    tables, holds. The finding names the order."""

    return StateCheck(
        label=label,
        source_model=ServiceOrder,
        source_row_id_column=ServiceOrder.id,
        where=lambda: ServiceOrder.vehicle_id.is_not(None)
        & (ServiceOrder.updated_at < utcnow() - grace)
        & missing(ServiceOrder.vehicle_id, ServiceOrder.tenant_id),
    )
