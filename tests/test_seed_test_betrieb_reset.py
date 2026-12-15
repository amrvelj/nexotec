"""KAN-962 PR-7 (ADR-310 as amended; Anto's D1 = A, 2026-12-05): the reset of Nexotec's own test
Betrieb. Its Geschäftsführer asks for it (`POST /v1/platform/test-dealership/reset`); the seed's next
run archives the Betrieb - its users deactivated, renamed «(archiviert, Datum)», nothing deleted - and
makes a new one with the same three sign-ins, on which the ticket's two flows run again. Staff lists
hide the archived ones.

The seed's own tests and fixtures are in tests/test_seed_test_betrieb.py; the flows are its tests, run
again here on the new Betrieb.
"""

import threading
import uuid
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.core.audit_model import AuditEvent
from app.core.deployment_environment import DeploymentEnvironment
from app.core.errors import ConflictError, ForbiddenError
from app.core.outbox_model import OutboxMessage
from app.platform.administration.models.dealership_reset import TestDealershipReset
from app.platform.administration.services import dealership_reset
from app.platform.identity.models.user import User, UserStatus
from app.platform.organisation.models.dealership import DealerGroup, Dealership, DealershipStatus
from scripts import seed_test_betrieb
from tests import race_support
from tests import test_seed_test_betrieb as base
from tests.identity_support import create_dealership, platform_admin_headers

# The seed's fixtures, as its own tests have them.
seed, demo_seed, catalogue = base.seed, base.demo_seed, base.catalogue
RESET = "/v1/platform/test-dealership/reset"
PRODUCTION = DeploymentEnvironment.PRODUCTION
PASSWORDS = base.PASSWORDS
SPECS = base.SPECS


def _ask(client, headers: dict[str, str]):
    return client.post(RESET, headers=headers)


def _gf(client) -> dict[str, str]:
    return base._session(client, SPECS["MANAGER"].email, PASSWORDS["MANAGER"])


def _test_betriebe(db_session) -> list[Dealership]:
    db_session.expire_all()
    return list(
        db_session.scalars(
            select(Dealership).where(Dealership.is_test_dealership.is_(True)).order_by(Dealership.created_at)
        ).all()
    )


# --- asking for it ----------------------------------------------------------------------------------


def test_the_geschaeftsfuehrer_asks_for_a_reset_and_asking_again_answers_the_open_one(seed, db_session, client):
    seed()
    gf = _gf(client)

    asked = _ask(client, gf)

    assert asked.status_code == 202, asked.text
    body = asked.json()
    assert body["dealershipId"] == str(base._betrieb(db_session).id)
    assert body["requestedBy"] == str(base._user(db_session, "MANAGER").id)
    assert body["archivedAt"] is None
    again = _ask(client, gf)
    assert again.status_code == 202 and again.json()["id"] == body["id"]
    assert db_session.scalar(select(func.count()).select_from(TestDealershipReset)) == 1
    audit = db_session.scalars(select(AuditEvent).where(AuditEvent.entity_type == "test_dealership_reset")).all()
    assert [(event.action, event.actor_id) for event in audit] == [("create", base._user(db_session, "MANAGER").id)]
    # Until the seed's next run everything works as before.
    assert client.get("/v1/contacts", headers=gf).status_code == 200


@pytest.mark.parametrize("key", ["SELLER", "TECHNICIAN"])
def test_his_colleagues_may_not_ask_for_a_reset(seed, db_session, client, key):
    seed()

    refused = _ask(client, base._session(client, SPECS[key].email, PASSWORDS[key]))

    assert refused.status_code == 403
    assert refused.json()["error"]["details"]["reason"] == "test_dealership_reset_not_permitted"
    assert db_session.scalar(select(func.count()).select_from(TestDealershipReset)) == 0


def test_the_manager_of_any_other_business_may_not_ask_for_a_reset(demo_seed, db_session, client):
    """The demo Betrieb's manager: a Betrieb not marked as Nexotec's test one."""
    demo_seed()
    demo = base._session(client, base.seed_staging_demo.DEMO_EMAIL, base.DEMO_PASSWORD)

    refused = _ask(client, demo)

    assert refused.status_code == 403
    assert refused.json()["error"]["details"]["reason"] == "test_dealership_reset_not_permitted"


def test_a_test_betrieb_not_trading_may_not_ask_for_a_reset(seed, db_session, client):
    """Only a trading test Betrieb: one still being set up, or one a reset archived, may not."""
    seed()
    gf = _gf(client)
    betrieb = base._betrieb(db_session)
    betrieb.status = DealershipStatus.PENDING_ONBOARDING
    db_session.commit()

    refused = _ask(client, gf)

    assert refused.status_code == 403
    assert refused.json()["error"]["details"]["reason"] == "test_dealership_reset_not_permitted"


def test_a_reset_is_never_asked_for_in_production(seed, db_session, client, monkeypatch):
    seed()
    gf = _gf(client)
    monkeypatch.setattr(dealership_reset, "current_deployment_environment", lambda: PRODUCTION)

    refused = _ask(client, gf)

    assert refused.status_code == 403
    assert refused.json()["error"]["details"]["reason"] == "test_dealership_reset_not_in_production"


# --- the seed's next run ------------------------------------------------------------------------------


def test_the_next_run_archives_the_betrieb_and_makes_a_new_one_with_the_same_sign_ins(
    seed, db_session, client, capsys
):
    seed()
    old = base._betrieb(db_session)
    old_id, old_group_id = old.id, old.dealer_group_id
    old_users = {user.id for user in db_session.scalars(select(User).where(User.tenant_id == old_id))}
    old_session = _gf(client)
    request_id = _ask(client, old_session).json()["id"]
    capsys.readouterr()

    seed()

    out = capsys.readouterr().out
    assert "Reset the test business on its manager's request" in out
    archived, new = _test_betriebe(db_session)
    assert archived.id == old_id and new.id != old_id
    # The archive (D1 = A): offboarded, renamed with the date, the UID released, nothing deleted.
    day = archived.offboarded_at.astimezone(ZoneInfo("Europe/Zurich")).strftime("%d.%m.%Y")
    assert archived.status == DealershipStatus.OFFBOARDED
    assert archived.legal_name == f"Claude Testgarage AG (archiviert, {day})"
    assert archived.uid is None and archived.retention_until is not None
    assert db_session.get(DealerGroup, old_group_id).name == f"Claude Testgarage AG (archiviert, {day})"
    users = db_session.scalars(select(User).where(User.id.in_(old_users))).all()
    assert len(users) == len(old_users) == 10, "every user is kept"
    assert {user.status for user in users} == {UserStatus.DEACTIVATED}
    assert all("+archiviert-" in user.email for user in users)
    reset = db_session.get(TestDealershipReset, uuid.UUID(request_id))
    assert reset is not None and reset.archived_at is not None
    archive = db_session.scalars(
        select(AuditEvent).where(
            AuditEvent.entity_id == old_id, AuditEvent.action == dealership_reset.ARCHIVED_ACTION
        )
    ).all()
    assert [(event.actor_id, event.reason) for event in archive] == [(None, seed_test_betrieb.AUDIT_REASON)]
    offboarded = select(func.count()).select_from(OutboxMessage).where(
        OutboxMessage.event_type == "platform.dealership.offboarded", OutboxMessage.tenant_id == old_id
    )
    assert db_session.scalar(offboarded) == 1
    assert archived.is_test_dealership, "an archived test Betrieb is still Nexotec's"
    # The new Betrieb: its own group, the UID, activated through the procedure, the same sign-ins.
    assert new.uid == seed_test_betrieb.UID and new.dealer_group_id != old_group_id
    assert new.status == DealershipStatus.ACTIVE and new.activated_at is not None
    assert client.get("/v1/contacts", headers=old_session).status_code == 401, "the old sessions ended"
    for key in PASSWORDS:
        signed_in = base._login(client, SPECS[key].email, PASSWORDS[key])
        assert signed_in.status_code == 200, signed_in.text
        assert signed_in.json()["session"]["activeDealership"]["id"] == str(new.id)
    contacts = base._get(client, "/v1/contacts", _gf(client))["items"]
    assert len(contacts) == len(base.samples.SAMPLE_CONTACTS), "its own sample contacts, none of the old"


def test_a_run_with_no_open_request_resets_nothing(seed, db_session, client):
    seed()
    reset = _ask(client, _gf(client)).json()
    seed()

    seed()

    assert len(_test_betriebe(db_session)) == 2, "one archived, one in use"
    assert db_session.get(TestDealershipReset, uuid.UUID(reset["id"])).archived_at is not None


def test_the_sale_and_the_workshop_order_run_again_on_the_new_betrieb(seed, catalogue, db_session, client):
    """The exit criterion's two flows, on the Betrieb a reset made: its sample cars reuse the VINs of
    the archived Betrieb's (vehicles are global records, ADR-013), and nothing of the archive is in
    their way."""
    seed()
    _ask(client, _gf(client))
    seed()

    base.test_a_sale_goes_from_the_seeded_offer_to_rechnung_anfordern(seed, catalogue, db_session, client)
    base.test_a_workshop_order_goes_from_reception_to_ready_for_billing_on_what_the_seed_set_up(
        seed, db_session, client
    )


def test_staff_lists_hide_the_archived_betrieb_and_its_group(seed, db_session, client):
    seed()
    _ask(client, _gf(client))
    seed()
    archived, new = _test_betriebe(db_session)
    staff = platform_admin_headers()

    listed = {row["id"] for row in base._get(client, "/v1/dealerships?limit=100", staff)["items"]}
    groups = {row["id"] for row in base._get(client, "/v1/platform/dealer-groups?limit=100", staff)["items"]}

    assert str(new.id) in listed and str(archived.id) not in listed
    assert str(new.dealer_group_id) in groups and str(archived.dealer_group_id) not in groups
    assert client.get(f"/v1/dealerships/{archived.id}", headers=staff).status_code == 200, "read by id, it is there"

    # A group that also holds another Betrieb stays listed (the archive keeps its name too).
    create_dealership(client, legalName="Nachbar Garage AG", dealerGroupId=str(archived.dealer_group_id))
    groups = {row["id"] for row in base._get(client, "/v1/platform/dealer-groups?limit=100", staff)["items"]}
    assert str(archived.dealer_group_id) in groups


def test_of_two_runs_at_once_the_second_waits_and_archives_nothing(seed, engine, db_session, client):
    """The archive reads the Betrieb and its request again under the Betrieb's lock: a second run waits
    for the first's archive and then finds the request carried out, instead of archiving again."""
    seed()
    _ask(client, _gf(client))
    betrieb_id = base._betrieb(db_session).id
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    outcome: dict[str, str] = {}
    with factory() as first, factory() as second:
        dealership_reset.archive_test_dealership(
            first, dealership=first.get(Dealership, betrieb_id), system_reason=seed_test_betrieb.AUDIT_REASON
        )  # holds the Betrieb's lock until it commits
        stale = second.get(Dealership, betrieb_id)  # read before the first commits, as a second run would

        def second_run() -> None:
            try:
                dealership_reset.archive_test_dealership(
                    second, dealership=stale, system_reason=seed_test_betrieb.AUDIT_REASON
                )
                outcome["second"] = "archived again"
            except ConflictError as refused:
                outcome["second"] = refused.details["reason"]

        running = threading.Thread(target=second_run)
        running.start()
        race_support.wait_until_a_backend_waits_on_a_lock(engine, "the second run never waited for the first's lock")
        assert "second" not in outcome, "the second run waits for the first's lock"
        first.commit()
        running.join(race_support.LOCK_WAIT_SECONDS)
        assert not running.is_alive(), "the second run ended once the first committed"
        second.rollback()

    assert outcome == {"second": "no_reset_requested"}
    archived = select(func.count()).select_from(AuditEvent).where(
        AuditEvent.action == dealership_reset.ARCHIVED_ACTION
    )
    assert db_session.scalar(archived) == 1


def test_the_request_reads_the_betrieb_afresh_under_its_lock(seed, engine, db_session):
    """KAN-962 PR-8 review: a Betrieb the asking session loaded before another session stopped it
    trading is read again under the lock, so the request is refused instead of judged on the old row.
    The lock alone does not refresh a row the session holds (`with_for_update` skips the identity map's
    lookup, not its copy): `populate_existing` does."""
    seed()
    betrieb_id = base._betrieb(db_session).id
    manager = base._user(db_session, "MANAGER")
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as asking, factory() as other:
        held = asking.get(Dealership, betrieb_id)  # loaded first and held, as a caller's dependency might
        assert held.status == DealershipStatus.ACTIVE
        other.get(Dealership, betrieb_id).status = DealershipStatus.SUSPENDED
        other.commit()

        with pytest.raises(ForbiddenError) as refused:
            dealership_reset.request_reset(asking, dealership_id=betrieb_id, user_id=manager.id, is_dealer_manager=True)
        asking.rollback()

    assert refused.value.details["reason"] == "test_dealership_reset_not_permitted"


def test_a_run_that_stopped_after_the_archive_is_finished_by_the_next(seed, db_session, client, monkeypatch):
    """The archive commits before the new Betrieb is made: should the run stop in between, the next one
    finds no Betrieb by the UID and makes the new one."""
    seed()
    _ask(client, _gf(client))
    real = seed_test_betrieb.dealership_service.create_dealership

    def stop(*args, **kwargs):
        raise RuntimeError("the deploy stopped here")

    monkeypatch.setattr(seed_test_betrieb.dealership_service, "create_dealership", stop)
    with pytest.raises(RuntimeError):
        seed()
    assert [d.status for d in _test_betriebe(db_session)] == [DealershipStatus.OFFBOARDED]

    monkeypatch.setattr(seed_test_betrieb.dealership_service, "create_dealership", real)
    seed()

    archived, new = _test_betriebe(db_session)
    assert (archived.status, new.status) == (DealershipStatus.OFFBOARDED, DealershipStatus.ACTIVE)
    assert base._login(client, SPECS["SELLER"].email, PASSWORDS["SELLER"]).status_code == 200


# --- the archive itself ---------------------------------------------------------------------------------


def test_the_archive_refuses_a_betrieb_not_marked_or_without_a_request_or_in_production(
    seed, db_session, client, monkeypatch
):
    seed()
    other = db_session.get(Dealership, uuid.UUID(create_dealership(client, legalName="Andere Garage AG")))
    ours = base._betrieb(db_session)

    def refused(dealership: Dealership) -> str:
        with pytest.raises(ConflictError) as raised:
            dealership_reset.archive_test_dealership(db_session, dealership=dealership, system_reason="probe")
        db_session.rollback()
        return raised.value.details["reason"]

    assert refused(other) == "not_a_test_dealership"
    assert refused(ours) == "no_reset_requested"
    _ask(client, _gf(client))
    monkeypatch.setattr(dealership_reset, "current_deployment_environment", lambda: PRODUCTION)
    assert refused(ours) == "test_dealership_reset_not_in_production"
    with pytest.raises(ValueError, match="system_reason"):
        dealership_reset.archive_test_dealership(db_session, dealership=ours, system_reason="")
    db_session.expire_all()
    assert ours.status == DealershipStatus.ACTIVE


def test_a_released_address_stays_an_address_with_a_local_part_of_at_most_64_characters():
    user_id = uuid.UUID("01a1eefe-1396-7ae1-83af-8d53b7546b3c")

    short = dealership_reset.released_address("claude-verkauf@testgarage.example", on="20261215", user_id=user_id)
    long = dealership_reset.released_address(f"{'a' * 60}@testgarage.example", on="20261215", user_id=user_id)

    assert short == "claude-verkauf+archiviert-20261215-b7546b3c@testgarage.example"
    assert long.endswith("+archiviert-20261215-b7546b3c@testgarage.example")
    assert len(long.split("@")[0]) == 64
