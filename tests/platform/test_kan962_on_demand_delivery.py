"""KAN-962 PR-6 (Anto's D2 = A, 2026-12-05; ADR-310 as amended): who may deliver the pending events
on demand. A platform admin, as since KAN-952; the manager of an active Betrieb marked as Nexotec's
own test one; nobody in production. The route (`tests/core/test_kan952_outbox_drain.py`) and the
session's `mayDeliverEventsOnDemand` ask this one rule, so the button and the route never disagree."""

import uuid

import pytest
from sqlalchemy import update

from app.core.auth import AccessRole
from app.core.deployment_environment import DeploymentEnvironment
from app.platform.identity.services import on_demand_delivery as rule
from app.platform.organisation.models.dealership import Dealership, DealershipStatus
from app.platform.public import OnDemandDelivery, on_demand_delivery
from tests.identity_support import PasswordLogin, cookie_headers, create_dealership, create_user

MANAGER_ROLES = frozenset({AccessRole.SALES})
NOT_PRODUCTION = [DeploymentEnvironment.STAGING, DeploymentEnvironment.DEVELOPMENT, DeploymentEnvironment.TEST]


def _in(monkeypatch, environment: DeploymentEnvironment) -> None:
    monkeypatch.setattr(rule, "current_deployment_environment", lambda: environment)


def _mark(db, dealership_id, *, marked: bool = True, status: DealershipStatus = DealershipStatus.ACTIVE) -> None:
    db.execute(
        update(Dealership)
        .where(Dealership.id == uuid.UUID(str(dealership_id)))
        .values(is_test_dealership=marked, status=status)
    )
    db.commit()


@pytest.fixture()
def test_betrieb(client, db_session) -> uuid.UUID:
    dealership_id = uuid.UUID(create_dealership(client, legalName="Claude Testgarage AG"))
    _mark(db_session, dealership_id)
    return dealership_id


def _verdict(db, dealership_id, *, roles=MANAGER_ROLES, manager=True) -> OnDemandDelivery:
    return on_demand_delivery(db, dealership_id=dealership_id, roles=roles, is_dealer_manager=manager)


@pytest.mark.parametrize("environment", NOT_PRODUCTION)
def test_the_test_betriebs_manager_may_outside_production(db_session, test_betrieb, monkeypatch, environment):
    _in(monkeypatch, environment)

    assert _verdict(db_session, test_betrieb) is OnDemandDelivery.ALLOWED


@pytest.mark.parametrize("environment", NOT_PRODUCTION)
def test_a_platform_admin_may_outside_production_whatever_his_tenant(db_session, monkeypatch, environment):
    _in(monkeypatch, environment)

    assert _verdict(db_session, uuid.uuid4(), roles=frozenset({AccessRole.PLATFORM_ADMIN}), manager=False) is (
        OnDemandDelivery.ALLOWED
    )


def test_nobody_may_in_production(db_session, test_betrieb, monkeypatch):
    _in(monkeypatch, DeploymentEnvironment.PRODUCTION)

    assert _verdict(db_session, test_betrieb) is OnDemandDelivery.NOT_IN_PRODUCTION
    assert _verdict(db_session, uuid.uuid4(), roles=frozenset({AccessRole.PLATFORM_ADMIN}), manager=False) is (
        OnDemandDelivery.NOT_IN_PRODUCTION
    )
    # Who first, then where, as the route has always answered: a dealer user hears «not permitted».
    assert _verdict(db_session, test_betrieb, manager=False) is OnDemandDelivery.NOT_PERMITTED


def test_a_colleague_of_the_test_betrieb_who_is_not_its_manager_may_not(db_session, test_betrieb, monkeypatch):
    _in(monkeypatch, DeploymentEnvironment.STAGING)

    assert _verdict(db_session, test_betrieb, manager=False) is OnDemandDelivery.NOT_PERMITTED


def test_the_manager_of_a_betrieb_not_marked_may_not(client, db_session, monkeypatch):
    _in(monkeypatch, DeploymentEnvironment.STAGING)
    other = uuid.UUID(create_dealership(client))

    assert _verdict(db_session, other) is OnDemandDelivery.NOT_PERMITTED
    assert _verdict(db_session, uuid.uuid4()) is OnDemandDelivery.NOT_PERMITTED, "a Betrieb that does not exist"


@pytest.mark.parametrize(
    "status", [DealershipStatus.PENDING_ONBOARDING, DealershipStatus.SUSPENDED, DealershipStatus.OFFBOARDED]
)
def test_only_an_active_test_betriebs_manager_may(db_session, test_betrieb, monkeypatch, status):
    _in(monkeypatch, DeploymentEnvironment.STAGING)
    _mark(db_session, test_betrieb, status=status)

    assert _verdict(db_session, test_betrieb) is OnDemandDelivery.NOT_PERMITTED


# --- the session says it -----------------------------------------------------------------------


def test_the_session_tells_the_spa_whether_to_offer_the_delivery(
    client, mailbox, db_session, test_betrieb, monkeypatch
):
    _in(monkeypatch, DeploymentEnvironment.STAGING)
    login = PasswordLogin(client, mailbox)
    manager = create_user(client, str(test_betrieb))
    seller = create_user(client, str(test_betrieb), isDealerManager=False)

    signed_in = login.login(manager)
    assert signed_in.status_code == 200, signed_in.text
    assert signed_in.json()["session"]["mayDeliverEventsOnDemand"] is True
    manager_cookie = signed_in.cookies.get("dms_session")
    assert client.get("/v1/auth/me", headers=cookie_headers(manager_cookie)).json()["mayDeliverEventsOnDemand"] is True

    seller_cookie = login.session_cookie(seller)
    assert client.get("/v1/auth/me", headers=cookie_headers(seller_cookie)).json()["mayDeliverEventsOnDemand"] is False

    _mark(db_session, test_betrieb, marked=False)
    assert client.get("/v1/auth/me", headers=cookie_headers(manager_cookie)).json()["mayDeliverEventsOnDemand"] is False

    _mark(db_session, test_betrieb)
    _in(monkeypatch, DeploymentEnvironment.PRODUCTION)
    assert client.get("/v1/auth/me", headers=cookie_headers(manager_cookie)).json()["mayDeliverEventsOnDemand"] is False
