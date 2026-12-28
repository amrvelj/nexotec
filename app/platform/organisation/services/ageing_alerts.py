"""The Betrieb's ageing alert thresholds, for Stock's nightly check (KAN-926, PRD-Stock FR-I-14).

`Dealership.ageing_alert_thresholds` is the Betrieb's own list of days on the
lot at which its managers are told a car stands long; null means the default.
It drives the notification only, never the grid's fixed ageing cue
(`AgeingBucket`, app.inventory). Read by other contexts through
`app.platform.public` alone (rule 2).
"""

import uuid
from collections.abc import Collection

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.core.permissions import ModuleCode
from app.platform.organisation.models.dealership import Dealership, DealershipStatus
from app.platform.organisation.models.module_entitlement import ModuleEntitlement
from app.platform.organisation.services.dealer_dealerships import dealer_dealerships_only

DEFAULT_AGEING_ALERT_THRESHOLDS = (30, 60, 90)


def get_ageing_alert_thresholds(db: Session, dealership_ids: Collection[uuid.UUID]) -> dict[uuid.UUID, tuple[int, ...]]:
    """The thresholds, ascending, of each of these Betriebe that is told about
    its stock: an active one holding the `sales` module, which licenses Stock
    (D-A-04). Any other — still being set up, suspended, offboarded, without
    the module, or an id naming nothing — is absent from the answer.

    Only a threshold of at least one day counts: the API refuses any other
    since KAN-1628, and a list stored before it may still hold one. An own
    list without one (`[]`, the screen's «Keine Hinweise») means no alert."""

    if not dealership_ids:
        return {}
    now = utcnow()
    rows = db.execute(
        select(Dealership.id, Dealership.ageing_alert_thresholds)
        .join(ModuleEntitlement, ModuleEntitlement.dealership_id == Dealership.id)
        .where(
            Dealership.id.in_(dealership_ids),
            Dealership.status == DealershipStatus.ACTIVE,
            dealer_dealerships_only(),
            ModuleEntitlement.module == ModuleCode.SALES,
            ModuleEntitlement.valid_from <= now,
            or_(ModuleEntitlement.valid_to.is_(None), ModuleEntitlement.valid_to > now),
        )
    ).all()
    return {
        dealership_id: DEFAULT_AGEING_ALERT_THRESHOLDS
        if own is None
        else tuple(sorted({days for days in own if days > 0}))
        for dealership_id, own in rows
    }
