"""Nexotec's own test Betrieb, as its mark says (KAN-962; ADR-310 as amended).

`dealership.is_test_dealership` marks the Betrieb `scripts/seed_test_betrieb.py` makes on staging and
in local development (its one writer, `tests/architecture/test_test_dealership_marker_has_one_writer.py`).
Two narrow exceptions for a session with no person present ask the same question of it: may its
manager deliver the pending events on demand (PR-6, Anto's D2 = A; `identity/services/on_demand_delivery.py`),
and may he ask for a reset (PR-7, D1 = A; `administration/services/dealership_reset.py`). Both are
refused in production by their own rules; this module answers only whether the Betrieb is the test
one and trading.
"""

import uuid

from sqlalchemy.orm import Session

from app.platform.organisation.models.dealership import Dealership, DealershipStatus


def is_active_test_dealership(db: Session, dealership_id: uuid.UUID) -> bool:
    """Whether `dealership_id` names a Betrieb marked as Nexotec's test one that trades: not one still
    being set up, nor one archived by a reset (offboarded)."""
    dealership = db.get(Dealership, dealership_id)
    return dealership is not None and dealership.is_test_dealership and (dealership.status == DealershipStatus.ACTIVE)
