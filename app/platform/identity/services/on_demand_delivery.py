"""Who may deliver events on demand (KAN-952, ADR-263; KAN-962 PR-6, ADR-310 as amended).

Staging runs no outbox worker, so its pending events are delivered on demand: `POST
/v1/platform/outbox/drain` (`app/api/v1/outbox_drain.py`), offered in the shell's «no worker» notice
as «Ereignisse zustellen». The route and the session (`LoginResponse.mayDeliverEventsOnDemand`,
which tells the SPA whether to offer it) ask this one rule, so the button is offered to exactly
whom the route admits. The session guard's own gates still come first on the route, as on every
route: a manager held by the legal hold (FR-A-39) is shown the button and answered 403
`legalAcceptanceRequired`, which the seed's acceptance of the legal texts keeps from the test
Betrieb.

- A platform admin may, as since KAN-952.
- Since KAN-962 PR-6 (Anto's D2 = A, 2026-12-05): the manager of an active Betrieb marked as
  Nexotec's own test one (`dealership.is_test_dealership`, set by `scripts/seed_test_betrieb.py`
  alone), so a session with no person present delivers what its flow needs. The delivery is the
  same as the platform admin's: every Betrieb's due events and due marketplace feeds, because one
  Betrieb's alone would need the preserved outbox worker changed. Only an active Betrieb: the
  session guard's activation gate answers 404 for the route in a Betrieb still being set up, so
  its manager's session does not offer it either.
- Nobody in production, where the worker delivers by itself. «On staging only» (D2) holds
  through the mark: only the test Betrieb's seed writes it, and the seed runs on staging and in
  local development and tests alone, so outside staging the manager's door opens only on a
  developer's own database and in the tests.

Plain values in, a verdict out: the caller's tenant, roles and manager flag, as the token states
them (a change of the manager flag revokes every session of the user).
"""

import enum
import uuid

from sqlalchemy.orm import Session

from app.core.auth import AccessRole
from app.core.deployment_environment import DeploymentEnvironment, current_deployment_environment
from app.platform.organisation.models.dealership import Dealership, DealershipStatus


class OnDemandDelivery(enum.StrEnum):
    ALLOWED = "allowed"
    NOT_PERMITTED = "not_permitted"  # neither a platform admin nor the test Betrieb's manager
    NOT_IN_PRODUCTION = "not_in_production"  # production's worker delivers by itself


def on_demand_delivery(
    db: Session, *, dealership_id: uuid.UUID, roles: frozenset[AccessRole], is_dealer_manager: bool
) -> OnDemandDelivery:
    """Whether the caller may deliver the pending events now; who first, then where, as the route has
    always answered (a dealer user in production hears «not permitted», not «not here»)."""

    if AccessRole.PLATFORM_ADMIN not in roles and not (
        is_dealer_manager and _is_active_test_dealership(db, dealership_id)
    ):
        return OnDemandDelivery.NOT_PERMITTED
    if current_deployment_environment() is DeploymentEnvironment.PRODUCTION:
        return OnDemandDelivery.NOT_IN_PRODUCTION
    return OnDemandDelivery.ALLOWED


def may_deliver_events_on_demand(
    db: Session, *, dealership_id: uuid.UUID, roles: frozenset[AccessRole], is_dealer_manager: bool
) -> bool:
    return (
        on_demand_delivery(db, dealership_id=dealership_id, roles=roles, is_dealer_manager=is_dealer_manager)
        is OnDemandDelivery.ALLOWED
    )


def _is_active_test_dealership(db: Session, dealership_id: uuid.UUID) -> bool:
    dealership = db.get(Dealership, dealership_id)
    return dealership is not None and dealership.is_test_dealership and dealership.status == DealershipStatus.ACTIVE
