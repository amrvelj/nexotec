"""KAN-962 PR-1 (ADR-310): scripts/seed_test_betrieb.py - Claude Code's test Betrieb «Claude
Testgarage AG» and its three users, who sign in with a password and no second factor. The tests run
the real main() against the test database, as tests/test_seed_staging_demo.py does for the demo
seed: create, no-op, reconcile, refuse; then the boundary between the test Betrieb and the demo one.
KAN-962 D4 (Anto, 2026-12-10): the seed accepts the current legal texts as a system entry.
KAN-962 PR-3: it sets the Betrieb up through the application as its Geschäftsführer, and adds the
rest of the staff; the set-up section's tests read that set-up and run a workshop order on it.
KAN-962 PR-4: it adds the sample records; their section's tests read them, take the seeded offer to
«Rechnung anfordern», and show a run hands only the rows it writes to the Geschäftsführer.
KAN-962 PR-6: it marks the Betrieb as Nexotec's own test one, so its Geschäftsführer delivers the
pending events on demand (D2 = A); the tests that need a delivery ask him for it, over the API.
"""

import datetime as dt
import gc
import importlib.util
import pathlib
import sys
import time
import uuid
import weakref
from decimal import ROUND_HALF_UP, Decimal
from types import ModuleType

import httpx
import pytest
import yaml
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole
from app.core.outbox_model import OutboxMessage, OutboxStatus
from app.core.permissions import ModuleCode
from app.core.relative_dates import today_in_session_zone
from app.integration.models.connection import IntegrationConnection
from app.inventory.models.stock_item import StockItemCondition
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services.stock_item import create_stock_item
from app.main import app as fastapi_app
from app.platform import reconciliation as platform_reconciliation
from app.platform.identity.models.auth_event import AuthEvent, AuthEventKind
from app.platform.identity.models.credential import Credential
from app.platform.identity.models.dealership_auth_config import DealershipAuthConfig
from app.platform.identity.models.legal import LegalAcceptance, LegalDocument, LegalDocumentType
from app.platform.identity.models.user import User, UserRole, UserStatus
from app.platform.identity.services import legal_documents
from app.platform.organisation.models.dealership import Dealership, DealershipStatus, Location
from app.platform.organisation.models.module_entitlement import ModuleEntitlement
from app.platform.organisation.models.number_range import NumberRange
from app.worktime.models.break_history import WorktimeBreakState
from scripts import seed_staging_demo, seed_test_betrieb, staging_start
from scripts.staging_start import Step
from tests import setup_checklist_support as checklist
from tests.configuration_test_support import seed_reference_list
from tests.conftest import _create_all, _make_engine, release_engine
from tests.identity_support import create_dealership
from tests.vin_support import unique_vin

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _sibling(name: str) -> ModuleType:
    """A module beside the seed, under the name the seed imports it by: run by path
    (`python scripts/seed_test_betrieb.py`, or scripts/staging_start.py on staging) the seed finds it as a sibling, not as
    `scripts.…`, so the tests load it under that name, once, and the seed's import then finds it."""

    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            del sys.modules[name]
            raise
    return sys.modules[name]


samples = _sibling("seed_test_betrieb_samples")
seed_setup = _sibling("seed_test_betrieb_setup")
PASSWORDS = {
    "MANAGER": "garage-lantern-orbit-2026",
    "SELLER": "garage-pebble-violin-2026",
    "TECHNICIAN": "garage-copper-meadow-2026",
}
DEMO_PASSWORD = "staging-horse-secret-2026"
SPECS = {spec.key: spec for spec in seed_test_betrieb.USERS}


# The five coded lists a configuration names, with the values the sample cars named by hand use: a
# migration ships them on every real database (c9654d846ac9, 6ba0a99ed5c4); the test database starts
# without reference lists.
CODED_LISTS = {
    "vehicle_kind": ("passenger_car", "light_commercial", "motorcycle"),
    "fuel_type": ("petrol", "diesel", "electric", "hybrid", "plugin_hybrid", "hydrogen"),
    "body_style": ("sedan", "hatchback", "suv", "estate", "convertible", "coupe", "van", "pickup"),
    "drivetrain": ("fwd", "rwd", "awd"),
    "transmission": ("manual", "automatic", "semi_automatic", "cvt"),
}


@pytest.fixture(autouse=True)
def _sessions_clear_of_midnight(monkeypatch):
    """KAN-1642: a session ends at the next midnight in the platform zone. These tests sign in
    (`_session`, the seed's set-up) and then send requests, so a run crossing midnight in between
    would get 401 for a reason that is not the test's. Here a session lasts a day from its start,
    whatever the hour; the session's real end stays as it is (`platform-sessions.md`), and the one
    test about midnight sets its own."""

    from app.platform.identity.services import auth_sessions

    monkeypatch.setattr(
        auth_sessions, "absolute_expiry", lambda now=None: (now or auth_sessions.utcnow()) + dt.timedelta(days=1)
    )


@pytest.fixture()
def seed(engine, monkeypatch, contract_fixed_texts):
    """main() opens its own app.db.SessionLocal; point it at the test engine. `environment` and the
    passwords are per run, so a test can rotate one or take one away."""

    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    monkeypatch.setattr(seed_test_betrieb, "SessionLocal", factory)
    with factory() as db:
        for list_code, values in CODED_LISTS.items():
            seed_reference_list(db, list_code, *values)
        db.commit()
        # The ToS and the DPA a migration publishes on every real database (7fc41a67e7ed, drafts 0.9):
        # the activation needs them accepted (KAN-962 PR-7).
        checklist.publish_both(db, "0.9", effective_date=dt.date(2026, 1, 1))

    def run(environment: str = "staging", **passwords: str | None) -> None:
        monkeypatch.setattr(seed_test_betrieb, "_environment", lambda: environment)
        for key, default in PASSWORDS.items():
            value = passwords.get(key.lower(), default)
            if value is None:
                monkeypatch.delenv(f"DMS_TEST_BETRIEB_{key}_PASSWORD", raising=False)
            else:
                monkeypatch.setenv(f"DMS_TEST_BETRIEB_{key}_PASSWORD", value)
        seed_test_betrieb.main()

    return run


@pytest.fixture()
def demo_seed(engine, monkeypatch):
    """The demo Betrieb beside it, through the demo seed's local path (a password user)."""

    monkeypatch.setattr(
        seed_staging_demo,
        "SessionLocal",
        sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False),
    )
    monkeypatch.setattr(seed_staging_demo, "_environment", lambda: "development")
    monkeypatch.setenv("DMS_SEED_DEMO_PASSWORD", DEMO_PASSWORD)
    return seed_staging_demo.main


def _login(client, email: str, password: str):
    return client.post("/v1/auth/login", json={"email": email, "password": password})


def _session(client, email: str, password: str) -> dict[str, str]:
    response = _login(client, email, password)
    assert response.status_code == 200, response.text
    return {"Cookie": f"dms_session={response.cookies.get('dms_session')}"}


def _betrieb(db_session) -> Dealership:
    dealership = db_session.scalar(select(Dealership).where(Dealership.legal_name == seed_test_betrieb.LEGAL_NAME))
    assert dealership is not None
    return dealership


def _user(db_session, key: str) -> User:
    user = db_session.scalar(select(User).where(User.email == SPECS[key].email))
    assert user is not None
    return user


def _counts(db_session) -> tuple[int, ...]:
    return tuple(
        db_session.scalar(select(func.count()).select_from(model))
        for model in (Dealership, User, Credential, AuditEvent, OutboxMessage, AuthEvent)
    )


def _collected(ref: weakref.ref, seconds: float = 2.0) -> bool:
    """Whether `ref`'s object is collected within `seconds` (a TestClient's portal thread can hold
    a frame a moment after the last request; a kept reference never clears)."""

    deadline = time.monotonic() + seconds
    while True:
        gc.collect()
        if ref() is None:
            return True
        if time.monotonic() > deadline:
            return False
        time.sleep(0.05)


def _mfa_enforced(db_session, dealership: Dealership) -> bool:
    db_session.expire_all()
    config = db_session.scalar(select(DealershipAuthConfig).where(DealershipAuthConfig.dealership_id == dealership.id))
    assert config is not None
    return config.mfa_enforced


# --- what a first run makes -------------------------------------------------------------------


def test_a_first_run_makes_the_betrieb_and_three_users_who_sign_in_without_a_second_factor(seed, db_session, client):
    seed()

    dealership = _betrieb(db_session)
    assert dealership.status == DealershipStatus.ACTIVE
    assert dealership.uid == seed_test_betrieb.UID
    assert not _mfa_enforced(db_session, dealership)
    assert db_session.scalar(select(func.count()).select_from(Location).where(Location.tenant_id == dealership.id)) == 1
    for key, password in PASSWORDS.items():
        user = _user(db_session, key)
        assert user.tenant_id == dealership.id
        assert user.status == UserStatus.ACTIVE
        response = _login(client, user.email, password)
        assert response.status_code == 200, response.text
        assert response.json()["mfaRequired"] is False
        assert response.json()["session"]["mfaEnrolmentRequired"] is False


def test_the_three_users_hold_the_roles_anto_named(seed, db_session):
    seed()

    manager, seller, technician = (_user(db_session, key) for key in ("MANAGER", "SELLER", "TECHNICIAN"))
    assert (manager.role, manager.is_dealer_manager) == (UserRole.GM, True)
    assert {AccessRole.SALES, AccessRole.AFTERSALES, AccessRole.INVENTORY} <= set(manager.access_roles)
    assert (seller.role, seller.is_dealer_manager) == (UserRole.SALES, False)
    assert AccessRole.SALES in set(seller.access_roles)
    assert (technician.role, technician.is_dealer_manager) == (UserRole.TECHNICIAN, False)
    assert set(technician.access_roles) == {AccessRole.TECHNICIAN}


def test_the_betrieb_holds_every_module_and_no_provider_connection(seed, db_session):
    seed()

    dealership = _betrieb(db_session)
    licensed = set(
        db_session.scalars(
            select(ModuleEntitlement.module).where(
                ModuleEntitlement.dealership_id == dealership.id, ModuleEntitlement.valid_to.is_(None)
            )
        )
    )
    assert licensed == {module.value for module in ModuleCode}
    # No identAPI (nor any other) connection: nothing this Betrieb does can call auto-i-dat.
    connections = select(func.count()).select_from(IntegrationConnection)
    assert db_session.scalar(connections.where(IntegrationConnection.tenant_id == dealership.id)) == 0


def test_the_seeds_creates_are_system_writes_and_its_rows_name_the_geschaeftsfuehrer(seed, db_session):
    seed()

    dealership = _betrieb(db_session)
    manager = _user(db_session, "MANAGER")
    creates = db_session.scalars(
        select(AuditEvent).where(AuditEvent.action == "create", AuditEvent.reason == seed_test_betrieb.AUDIT_REASON)
    ).all()
    assert {event.entity_type for event in creates} >= {"dealership", "user"}
    assert all(event.actor_id is None for event in creates)
    db_session.expire_all()
    assert (dealership.created_by, dealership.updated_by) == (manager.id, manager.id)
    for key in PASSWORDS:
        assert _user(db_session, key).created_by == manager.id
    assert platform_reconciliation.run(db_session).orphans_found == 0


# --- the mark and the delivery on demand (KAN-962 PR-6, D2 = A) --------------------------------


def _marks(db_session, dealership: Dealership) -> list[AuditEvent]:
    return list(
        db_session.scalars(
            select(AuditEvent).where(
                AuditEvent.action == "test_dealership_marked", AuditEvent.entity_id == dealership.id
            )
        )
    )


def test_a_run_marks_the_betrieb_as_the_test_one_audited_as_a_system_write(seed, db_session, capsys):
    seed()

    dealership = _betrieb(db_session)
    assert dealership.is_test_dealership
    (mark,) = _marks(db_session, dealership)
    assert (mark.actor_id, mark.reason, mark.tenant_id) == (None, seed_test_betrieb.AUDIT_REASON, dealership.id)
    assert (mark.before, mark.after) == ({"is_test_dealership": False}, {"is_test_dealership": True})
    assert "Marked the test business as Nexotec's own test business" in capsys.readouterr().out

    seed()

    assert len(_marks(db_session, dealership)) == 1, "a marked Betrieb is left as it is"


def test_a_betrieb_found_unmarked_is_marked_again_by_the_next_run(seed, db_session):
    seed()
    dealership = _betrieb(db_session)
    dealership.is_test_dealership = False  # cleared by hand, or created before the mark
    db_session.commit()

    seed()

    db_session.expire_all()
    assert dealership.is_test_dealership
    assert len(_marks(db_session, dealership)) == 2


def test_the_geschaeftsfuehrer_delivers_the_events_on_demand_and_his_colleagues_may_not(seed, db_session, client):
    """D2 = A: the test Betrieb's Geschäftsführer may drain, on staging only (the rule's environments:
    tests/platform/test_kan962_on_demand_delivery.py). The seller and the technician may not, and their
    sessions do not offer it."""

    seed()
    _, gf = _manager(client, db_session)
    assert _get(client, "/v1/auth/me", gf)["mayDeliverEventsOnDemand"] is True
    for spec in seed_test_betrieb.USERS[1:]:
        colleague = _session(client, spec.email, PASSWORDS[spec.key])
        assert _get(client, "/v1/auth/me", colleague)["mayDeliverEventsOnDemand"] is False, spec.key
        refused = client.post("/v1/platform/outbox/drain", headers=colleague)
        assert refused.status_code == 403, (spec.key, refused.text)
    pending = select(func.count()).select_from(OutboxMessage).where(OutboxMessage.status == OutboxStatus.PENDING)
    assert db_session.scalar(pending) > 0, "the seed delivers nothing itself"

    delivered = _deliver(client, gf)

    assert delivered["claimed"] > 0 and delivered["deadLettered"] == 0
    db_session.expire_all()
    assert db_session.scalar(pending) == 0


# --- the legal texts (KAN-962 D4) --------------------------------------------------------------


def _acceptances(db_session, dealership: Dealership) -> set[tuple]:
    rows = db_session.scalars(select(LegalAcceptance).where(LegalAcceptance.dealership_id == dealership.id)).all()
    return {(row.document_type, row.version, row.user_id, row.system_reason) for row in rows}


def test_the_seed_accepts_the_current_legal_texts_as_a_system_entry(seed, db_session, client):

    seed()

    dealership = _betrieb(db_session)
    reason = seed_test_betrieb.LEGAL_ACCEPTANCE_REASON
    assert _acceptances(db_session, dealership) == {(kind, "0.9", None, reason) for kind in LegalDocumentType}
    assert not legal_documents.acceptance_state(db_session, dealership).is_due
    # Its Geschäftsführer signs in to no prompt, and nothing was done in his name.
    signed_in = _login(client, SPECS["MANAGER"].email, PASSWORDS["MANAGER"])
    assert signed_in.status_code == 200, signed_in.text
    assert signed_in.json()["session"]["legalAcceptanceDue"] is None
    manager = _user(db_session, "MANAGER")
    accepts = db_session.scalars(select(AuditEvent).where(AuditEvent.entity_type == "legal_acceptance")).all()
    assert len(accepts) == 2
    assert all(event.actor_id is None and event.reason == reason for event in accepts)
    assert all(event.actor_id != manager.id for event in accepts)


def test_a_version_published_later_is_accepted_by_the_next_run(seed, db_session):
    seed()
    checklist.publish_document(db_session, LegalDocumentType.DPA, "1.0", effective_date=dt.date(2026, 2, 1))
    dealership = _betrieb(db_session)
    assert legal_documents.acceptance_state(db_session, dealership).is_due

    seed()

    assert (LegalDocumentType.DPA, "1.0", None, seed_test_betrieb.LEGAL_ACCEPTANCE_REASON) in _acceptances(
        db_session, dealership
    )
    assert not legal_documents.acceptance_state(db_session, dealership).is_due


def test_a_betrieb_that_only_shares_the_name_is_never_touched(seed, db_session, client):
    """KAN-962 D4 «never for another Betrieb»: the seed finds its Betrieb by the UID, not the name."""
    namesake_id = uuid.UUID(create_dealership(client, legalName=seed_test_betrieb.LEGAL_NAME, mfa_enforced=True))
    auth_config = select(DealershipAuthConfig).where(DealershipAuthConfig.dealership_id == namesake_id)
    assert db_session.scalar(auth_config) is None  # the platform default holds: MFA on
    namesake = db_session.get(Dealership, namesake_id)
    assert namesake is not None

    seed()

    own = db_session.scalar(select(Dealership).where(Dealership.uid == seed_test_betrieb.UID))
    assert own is not None and own.id != namesake_id
    assert _acceptances(db_session, namesake) == set()
    assert legal_documents.acceptance_state(db_session, namesake).is_due
    assert db_session.scalar(auth_config) is None  # the seed switched nothing off there
    assert db_session.scalar(select(func.count()).select_from(User).where(User.tenant_id == namesake_id)) == 0
    db_session.expire_all()
    assert own.is_test_dealership and not namesake.is_test_dealership  # KAN-962 PR-6: the mark too


def test_a_betrieb_holding_the_uid_that_the_seed_did_not_create_stops_the_run(seed, db_session, client, capsys):
    other_id = uuid.UUID(create_dealership(client, legalName="Andere Garage AG", uid=seed_test_betrieb.UID))
    before = _counts(db_session)

    with pytest.raises(SystemExit) as stopped:
        seed()

    assert stopped.value.code == 1
    assert "was not created by this seed; nothing written" in capsys.readouterr().out
    assert _counts(db_session) == before
    assert db_session.scalar(select(func.count()).select_from(LegalAcceptance)) == 0
    db_session.expire_all()
    other = db_session.get(Dealership, other_id)
    assert other is not None and not other.is_test_dealership  # KAN-962 PR-6: never marked


# --- later runs -------------------------------------------------------------------------------


def test_a_second_run_writes_nothing_but_the_geschaeftsfuehrers_sign_in_and_out(seed, db_session):
    """The set-up (PR-3) signs in as the Geschäftsführer on every run and out again: those two auth
    events are all a second run writes."""

    seed()
    before = _counts(db_session)
    seen = {event.id for event in db_session.scalars(select(AuthEvent))}

    seed()

    assert _counts(db_session)[:-1] == before[:-1]
    manager = _user(db_session, "MANAGER").id
    new = [
        (e.kind, e.user_id)
        for e in db_session.scalars(select(AuthEvent).order_by(AuthEvent.occurred_at))
        if e.id not in seen
    ]
    assert new == [(AuthEventKind.LOGIN_SUCCEEDED, manager), (AuthEventKind.SESSION_REVOKED, manager)]


def test_a_rotated_password_takes_effect_on_the_next_run_and_the_old_one_stops(seed, db_session, client):
    seed()
    rotated = "garage-thistle-harbour-2026"

    seed(seller=rotated)

    email = SPECS["SELLER"].email
    assert _login(client, email, rotated).status_code == 200
    assert _login(client, email, PASSWORDS["SELLER"]).status_code == 401
    assert _login(client, SPECS["MANAGER"].email, PASSWORDS["MANAGER"]).status_code == 200


def test_a_run_switches_mfa_enforcement_back_off_audited(seed, db_session):
    seed()
    dealership = _betrieb(db_session)
    config = db_session.scalar(select(DealershipAuthConfig).where(DealershipAuthConfig.dealership_id == dealership.id))
    config.mfa_enforced = True
    db_session.commit()

    seed()

    assert not _mfa_enforced(db_session, dealership)
    event = db_session.scalar(
        select(AuditEvent).where(AuditEvent.action == "auth_config_set", AuditEvent.entity_id == dealership.id)
    )
    assert event is not None
    assert (event.before, event.after, event.actor_id) == ({"mfa_enforced": True}, {"mfa_enforced": False}, None)


def test_a_manager_who_suspended_a_test_user_is_not_overruled(seed, db_session, client):
    """The seed creates a user active once; a later status is the Geschäftsführer's, not the deploy's."""

    seed()
    seller = _user(db_session, "SELLER")
    seller.status = UserStatus.SUSPENDED
    db_session.commit()

    seed()

    db_session.expire_all()
    assert _user(db_session, "SELLER").status == UserStatus.SUSPENDED


# --- refusals ---------------------------------------------------------------------------------


@pytest.mark.parametrize("missing", ["manager", "seller", "technician"])
def test_a_missing_password_exits_1_and_writes_nothing(seed, db_session, capsys, missing):
    before = _counts(db_session)

    with pytest.raises(SystemExit) as exited:
        seed(**{missing: None})

    assert exited.value.code == 1
    assert _counts(db_session) == before
    assert f"DMS_TEST_BETRIEB_{missing.upper()}_PASSWORD is not set" in capsys.readouterr().out


@pytest.mark.parametrize(
    "password",
    ["short-2026", "claude-testgarage-2026-x", "claude-werkstatt-2026-x"],
    ids=["too-short", "betrieb-name", "email-local-part"],
)
def test_a_password_the_policy_refuses_exits_1_before_anything_is_written(seed, db_session, capsys, password):
    before = _counts(db_session)

    with pytest.raises(SystemExit) as exited:
        seed(technician=password)

    assert exited.value.code == 1
    assert _counts(db_session) == before
    out = capsys.readouterr().out
    assert "fails the password policy" in out
    assert password not in out


@pytest.mark.parametrize("error", ["BadRequestError", "UnprocessableEntityError"])
def test_a_password_the_change_refuses_exits_1_and_keeps_what_was_written(seed, db_session, capsys, monkeypatch, error):
    """A refusal inside identity.set_password (a reused password; the Betrieb's trade name added since
    the policy check) comes after earlier writes: the run stops, names the variable, never the
    password, and leaves no traceback (KAN-962 review)."""
    from app.core import errors

    real = seed_test_betrieb.identity.set_password

    def refuse_the_technician(db, *, user, **kwargs):
        if user.email == SPECS["TECHNICIAN"].email:
            raise getattr(errors, error)("This password was used before.")
        return real(db, user=user, **kwargs)

    monkeypatch.setattr(seed_test_betrieb.identity, "set_password", refuse_the_technician)
    with pytest.raises(SystemExit) as exited:
        seed()

    assert exited.value.code == 1
    out = capsys.readouterr().out
    assert "DMS_TEST_BETRIEB_TECHNICIAN_PASSWORD was not applied: This password was used before." in out
    assert PASSWORDS["TECHNICIAN"] not in out
    # what was written before the refusal stays: the Betrieb and the manager's password
    manager = db_session.scalar(select(User).where(User.email == SPECS["MANAGER"].email))
    assert manager is not None
    assert db_session.scalar(select(Credential).where(Credential.user_id == manager.id)) is not None


@pytest.mark.parametrize("environment", ["production", "prod", ""])
def test_every_environment_but_staging_and_the_local_ones_is_refused(seed, db_session, environment):
    before = _counts(db_session)

    with pytest.raises(SystemExit) as exited:
        seed(environment=environment)

    assert exited.value.code == 1
    assert _counts(db_session) == before


@pytest.mark.parametrize("environment", ["development", "test"])
def test_the_local_environments_get_the_test_betrieb_too(seed, db_session, environment):
    seed(environment=environment)

    assert _betrieb(db_session).status == DealershipStatus.ACTIVE


def test_an_address_another_betriebs_user_holds_is_never_taken_over(seed, demo_seed, db_session, client):
    demo_seed()
    demo = db_session.scalar(select(Dealership).where(Dealership.legal_name == seed_staging_demo.DEMO_LEGAL_NAME))
    other = db_session.scalar(select(User).where(User.email == seed_staging_demo.DEMO_EMAIL))
    other.email = SPECS["SELLER"].email
    db_session.commit()
    hash_before = db_session.scalar(select(Credential.password_hash).where(Credential.user_id == other.id))

    with pytest.raises(SystemExit) as exited:
        seed()

    assert exited.value.code == 1
    db_session.expire_all()
    assert other.tenant_id == demo.id
    assert db_session.scalar(select(Credential.password_hash).where(Credential.user_id == other.id)) == hash_before


# --- the boundary with the demo Betrieb -------------------------------------------------------


def _records(client, db, tenant_id: uuid.UUID, headers: dict[str, str]) -> dict[str, str]:
    """A contact, an offer, a valuation and a stock item of the Betrieb whose session this is."""

    contact = client.post(
        "/v1/contacts",
        json={
            "firstName": "Anna",
            "lastName": "Muster",
            "language": "de",
            "emails": [{"emailType": "personal", "emailAddress": "anna@example.ch"}],
        },
        headers=headers,
    )
    assert contact.status_code == 201, contact.text
    offer = client.post("/v1/sales/offers", headers=headers)
    assert offer.status_code == 201, offer.text
    valuation = client.post(
        "/v1/valuations",
        json={
            "vin": unique_vin(),
            "vehicleMake": "VW",
            "vehicleModel": "Golf",
            "finalOffer": "1000.00",
            "source": "manual",
            "validForDays": 30,
        },
        headers=headers,
    )
    assert valuation.status_code == 201, valuation.text
    # A stock vehicle a user adds comes through the configurator (KAN-463): the boundary needs only
    # an item, so it is created in the service, as the inventory tests do.
    stock = create_stock_item(
        db,
        tenant_id=tenant_id,
        data=StockItemCreate(vehicle_label="Škoda Octavia", condition=StockItemCondition.NEW),
        actor_id=None,
    )
    return {
        "contact": f"/v1/contacts/{contact.json()['id']}",
        "offer": f"/v1/sales/offers/{offer.json()['id']}",
        "valuation": f"/v1/valuations/{valuation.json()['id']}",
        "stock": f"/v1/inventory/stock-items/{stock.id}",
    }


def test_the_test_betrieb_and_the_demo_betrieb_cannot_read_each_others_records(seed, demo_seed, db_session, client):
    """Its own Betrieb in its own group (Anto, 2026-12-03): every read across is a 404, both ways -
    contacts are group-scoped, and the two Betriebe share no group."""

    demo_seed()
    seed()
    demo = db_session.scalar(select(Dealership).where(Dealership.legal_name == seed_staging_demo.DEMO_LEGAL_NAME))
    assert _betrieb(db_session).dealer_group_id != demo.dealer_group_id

    demo_session = _session(client, seed_staging_demo.DEMO_EMAIL, DEMO_PASSWORD)
    # The demo Betrieb's manager accepts the legal texts at his first sign-in, as on staging.
    documents = {document.document_type: document for document in db_session.scalars(select(LegalDocument))}
    checklist.accept_both(client, demo.id, documents, demo_session)
    manager_session = _session(client, SPECS["MANAGER"].email, PASSWORDS["MANAGER"])
    demo_records = _records(client, db_session, demo.id, demo_session)
    test_records = _records(client, db_session, _betrieb(db_session).id, manager_session)

    for name, path in demo_records.items():
        assert client.get(path, headers=demo_session).status_code == 200, name
        assert client.get(path, headers=manager_session).status_code == 404, name
    for name, path in test_records.items():
        assert client.get(path, headers=manager_session).status_code == 200, name
        assert client.get(path, headers=demo_session).status_code == 404, name
    listed = {item["id"] for item in client.get("/v1/contacts", headers=manager_session).json()["items"]}
    assert test_records["contact"].rsplit("/", 1)[1] in listed
    assert demo_records["contact"].rsplit("/", 1)[1] not in listed
    assert len(listed) == len(samples.SAMPLE_CONTACTS) + 1, "its sample contacts and the one made here"


def test_switching_into_the_demo_betrieb_is_refused(seed, demo_seed, db_session, client):
    """No membership joins them: the test users cannot act in «Demo Garage AG»."""

    demo_seed()
    seed()
    demo = db_session.scalar(select(Dealership).where(Dealership.legal_name == seed_staging_demo.DEMO_LEGAL_NAME))
    manager_session = _session(client, SPECS["MANAGER"].email, PASSWORDS["MANAGER"])

    response = client.post("/v1/auth/switch-dealership", json={"dealershipId": str(demo.id)}, headers=manager_session)

    assert response.status_code in (403, 404), response.text


# --- the deploy -------------------------------------------------------------------------------


def test_every_staging_deploy_runs_the_seed_without_stopping_the_start():
    service = next(
        s for s in yaml.safe_load((ROOT / "render.yaml").read_text())["services"] if s["name"] == "dms-staging"
    )
    start = service["startCommand"]
    # KAN-1119: the start-up scripts run through scripts/staging_start.py, one interpreter; a script
    # that fails never stops the next one or uvicorn (tests/test_kan1119_staging_start.py).
    assert "(python scripts/staging_start.py || true)" in start
    assert start.index("staging_start.py") < start.index("uvicorn")
    assert Step("seed_test_betrieb.py") in staging_start.STEPS
    declared = {var["key"]: var for var in service["envVars"]}
    for key in PASSWORDS:
        # A secret: declared, never valued in the repository.
        assert declared[f"DMS_TEST_BETRIEB_{key}_PASSWORD"] == {
            "key": f"DMS_TEST_BETRIEB_{key}_PASSWORD",
            "sync": False,
        }


# --- the set-up (PR-3): through the application, as the Geschäftsführer ---------------------------
#
# The seed signs in as the test Geschäftsführer, in its own process, and makes the requests Dealer
# Administration's screens make. These tests read the result the way the screens do; the last one
# takes a workshop order from reception to «Rechnungsbereit» on what the seed set up, as the exit
# criterion's unattended run will.

EXPECTED_TECHNICIANS = 1 + sum(member.in_planner for member in seed_test_betrieb.STAFF)


def _manager(client, db_session) -> tuple[str, dict[str, str]]:
    """The Betrieb's path and the Geschäftsführer's signed-in headers."""
    headers = _session(client, seed_test_betrieb.USERS[0].email, PASSWORDS["MANAGER"])
    return f"/v1/dealerships/{_betrieb(db_session).id}", headers


def _get(client, path: str, headers: dict[str, str]) -> dict:
    response = client.get(path, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _deliver(client, headers: dict[str, str]) -> dict:
    """The pending events, delivered on demand by the signed-in session (KAN-962 PR-6)."""
    response = client.post("/v1/platform/outbox/drain", headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["morePending"] is False
    return response.json()


def _missing(client, betrieb: str, headers: dict[str, str]) -> set[str]:
    items = _get(client, betrieb + "/setup-checklist", headers)["items"]
    return {item["code"] for item in items if not item["complete"]}


def test_the_set_up_completes_the_setup_checklist_with_an_article_group_of_its_own(seed, db_session, client):
    """KAN-962 PR-7: the checklist asks for an article group, and Nexotec's starting set of them comes
    only with a delivery of events, which the seed never makes. So the Geschäftsführer adds one of his
    own, not made the default; the starting set joins it at the first delivery, and «Ersatzteile»
    becomes the default (ruling 219)."""
    seed()
    betrieb, headers = _manager(client, db_session)

    assert _missing(client, betrieb, headers) == set(), "complete, with no delivery of events"
    groups = _get(client, betrieb + "/parts/article-groups", headers)["items"]
    assert [(g["name"], g["seedCode"]) for g in groups] == [(seed_setup.OWN_ARTICLE_GROUP["name"], None)]

    # Nexotec's starting sets arrive with a delivery of events, as for every Betrieb: the
    # Geschäftsführer delivers them on demand (KAN-962 PR-6), as an unattended session will.
    _deliver(client, headers)
    groups = _get(client, betrieb + "/parts/article-groups", headers)["items"]
    assert len(groups) == 8, "the seven of the starting set beside the Betrieb's own"
    assert [g["name"] for g in groups if g["isDefault"]] == ["Ersatzteile"]


def test_the_betrieb_is_activated_through_the_procedure_by_its_geschaeftsfuehrer(seed, db_session, client):
    """KAN-962 PR-7: «Betrieb aktivieren» (FR-A-34), as the Geschäftsführer presses it, never a status
    set on the row: the number ranges freeze, he is recorded as the one who activated it, the audit
    row and the fact `platform.dealership.activated` are written. A second run activates nothing."""
    seed()

    dealership = _betrieb(db_session)
    manager = _user(db_session, "MANAGER")
    db_session.expire_all()
    assert dealership.status == DealershipStatus.ACTIVE
    assert dealership.activated_at is not None and dealership.activated_by == manager.id
    activations = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_id == dealership.id, AuditEvent.action == "activate")
    ).all()
    assert [(event.actor_id, event.reason) for event in activations] == [(manager.id, "dealership_activated")]
    ranges = db_session.scalars(select(NumberRange).where(NumberRange.tenant_id == dealership.id)).all()
    assert ranges and all(row.frozen_at is not None for row in ranges)
    activated = select(func.count()).select_from(OutboxMessage).where(
        OutboxMessage.event_type == "platform.dealership.activated", OutboxMessage.tenant_id == dealership.id
    )
    assert db_session.scalar(activated) == 1

    seed()

    assert db_session.scalar(activated) == 1, "a Betrieb that trades is not activated again"


def test_a_betrieb_an_earlier_seed_set_trading_on_the_row_is_left_as_it_is(seed, db_session, capsys):
    """The Betrieb on staging before KAN-962 PR-7 trades with no activation date (the seed set the
    status on the row): the procedure takes only a Betrieb being set up, so a run leaves it so."""
    seed()
    dealership = _betrieb(db_session)
    dealership.activated_at = dealership.activated_by = None  # as the earlier seed left it
    db_session.commit()
    capsys.readouterr()

    seed()

    db_session.expire_all()
    assert (dealership.status, dealership.activated_at) == (DealershipStatus.ACTIVE, None)
    assert "Activated" not in capsys.readouterr().out


def test_without_the_legal_texts_the_activation_stops_the_run_and_says_why(seed, db_session, capsys):
    """The activation needs the current ToS and DPA accepted; with none published (a database no
    migration seeded) it is refused: the run says so, and the Betrieb stays being set up, without the
    sample records."""
    db_session.execute(LegalDocument.__table__.delete())
    db_session.commit()

    with pytest.raises(SystemExit) as exited:
        seed()

    assert exited.value.code == 1
    out = capsys.readouterr().out
    assert "The activation stopped at Activating the business: 409" in out
    assert _betrieb(db_session).status == DealershipStatus.PENDING_ONBOARDING


def test_the_set_up_writes_the_lists_a_garage_works_with(seed, db_session, client):
    seed()
    betrieb, headers = _manager(client, db_session)

    categories = _get(client, betrieb + "/labour-rate-categories", headers)["items"]
    assert {(c["name"], len(c["rates"])) for c in categories} == {(name, 1) for name, _ in seed_setup.LABOUR_RATES}
    packages = _get(client, betrieb + "/aftersales/service-packages", headers)["items"]
    assert {p["name"] for p in packages} == {p["name"] for p in seed_setup.SERVICE_PACKAGES}
    resources = _get(client, betrieb + "/planning/resources", headers)["items"]
    people = [r for r in resources if r["kind"] == "person"]
    assert len(people) == EXPECTED_TECHNICIANS
    breaks = _get(client, betrieb + "/worktime/breaks", headers)["items"]
    assert [(b["name"], b["minutes"]) for b in breaks] == [("Znüni", 20)]
    assert {r["name"] for r in resources if r["kind"] == "workplace"} == set(seed_setup.WORKPLACES)
    details = _get(client, betrieb, headers)
    assert (details["vatLiable"], details["vatRate"], details["vatNumber"]) == (
        True,
        "8.10",
        seed_test_betrieb.VAT_NUMBER,
    )


def test_the_location_has_one_yearly_free_day_however_often_the_seed_runs(seed, db_session, client):
    """KAN-1882."""
    seed()
    seed()
    betrieb, headers = _manager(client, db_session)
    location = _get(client, betrieb + "/locations", headers)["items"][0]
    [day] = _get(client, f"{betrieb}/locations/{location['id']}/closures", headers)["items"]
    christmas_eve = f"{today_in_session_zone()[0].year}-12-24"
    assert (day["reason"], day["kind"], day["dayPart"], day["everyYear"]) == (
        "Heiligabend", "extra_free_day", "afternoon", True
    )
    assert (day["startsOn"], day["endsOn"]) == (christmas_eve, christmas_eve)


def test_each_technician_has_a_full_week_which_the_planner_shows_after_a_delivery(seed, db_session, client):
    """KAN-1872: the seed writes the hours where they are kept (worktime) and asks there whether they are
    there already; the planner's copy is empty until events are delivered, which the seed never does."""
    seed()
    seed()
    betrieb, headers = _manager(client, db_session)

    def people() -> list[dict]:
        resources = _get(client, betrieb + "/planning/resources", headers)["items"]
        return [resource for resource in resources if resource["kind"] == "person"]

    assert len(people()) == EXPECTED_TECHNICIANS
    for person in people():
        hours = _get(client, f"{betrieb}/worktime/people/{person['userId']}/patterns", headers)
        assert (hours["version"], hours["upcoming"], hours["earlier"]) == (1, [], []), "the second run adds none"
        current = hours["current"]
        assert (current["templateName"], current["templateAdapted"], current["percent"]) == ("Vollzeit", False, 100)
        assert [day["weekday"] for day in current["days"]] == [1, 2, 3, 4, 5]
        assert person["workingHours"] == []

    _deliver(client, headers)
    assert all(len(person["workingHours"]) == 5 for person in people()), "Monday to Friday"


def _technicians_days(client, betrieb, headers) -> tuple[str, list[dict]]:
    users = _get(client, betrieb + "/users?limit=100", headers)["items"]
    his = next(user["id"] for user in users if user["email"] == seed_test_betrieb.USERS[2].email)
    today = today_in_session_zone()[0]
    first = today - dt.timedelta(days=7 + today.weekday())
    return his, _get(client, f"{betrieb}/worktime/people/{his}/days?from={first}&to={today}", headers)["items"]


def test_the_technicians_last_week_is_stamped_with_one_correction_and_never_twice(seed, db_session, client):
    """KAN-1876: closed presences on the days he worked, one corrected with both times; a run finds them, what
    somebody did with them, and never leaves one open."""
    seed()
    betrieb, headers = _manager(client, db_session)
    his, days = _technicians_days(client, betrieb, headers)
    worked = [day for day in days if day["presences"]]
    assert worked == [d for d in days[:5] if not d["nonWorking"]], "last week's working days and no other"
    assert all(len(day["presences"]) == 2 and day["actualMinutes"] > 0 for day in worked)
    presences = [presence for day in worked for presence in day["presences"]]
    assert all(presence["endedAt"] and not presence["endMissing"] for presence in presences)
    [corrected] = [presence for presence in presences if len(presence["corrections"]) > 1]
    entered, later = corrected["corrections"]
    assert (entered["oldStartedAt"], later["oldEndedAt"]) == (None, entered["newEndedAt"])
    assert later["newEndedAt"] != later["oldEndedAt"] and later["byName"] == "Claude Geschäftsführer"

    seed()
    _, headers = _manager(client, db_session)
    assert _technicians_days(client, betrieb, headers) == (his, days)


def test_one_break_of_the_sample_week_is_not_taken_and_what_somebody_says_stands(seed, db_session, client):
    """KAN-1878: one «Pause nicht gemacht»; taken back, it stays so. A break holds from the day it is entered, so the
    week before a new Betrieb's break has none to mark; staging's holds on every day before (its migration)."""
    seed()
    betrieb, headers = _manager(client, db_session)
    his, days = _technicians_days(client, betrieb, headers)
    monday = days[0]["day"]
    assert not any(rest["mark"] for day in days for rest in day["breaks"])
    assert all(day["breaks"] == [] for day in days if day["presences"])
    entered = db_session.scalars(select(WorktimeBreakState)).one()
    db_session.add(
        WorktimeBreakState(
            tenant_id=entered.tenant_id, break_id=entered.break_id, version=0, valid_from=dt.date.fromisoformat(monday),
            removed=False, name=entered.name, starts_at=entered.starts_at, ends_at=entered.ends_at,
            weekdays=entered.weekdays, location_id=None, counts_as_working_time=False,
        )
    )
    db_session.commit()
    his, days = _technicians_days(client, betrieb, headers)
    worked = [day for day in days if day["presences"]]
    assert all([(rest["taken"], rest["minutes"]) for rest in day["breaks"]] == [(True, 20)] for day in worked)

    seed()
    _, headers = _manager(client, db_session)
    marked = [day for day in _technicians_days(client, betrieb, headers)[1] if any(rest["mark"] for rest in day["breaks"])]
    assert [day["day"] for day in marked] == [worked[:2][-1]["day"]]
    [rest] = marked[0]["breaks"]
    before = next(day for day in worked if day["day"] == marked[0]["day"])
    assert (rest["taken"], marked[0]["actualMinutes"] - before["actualMinutes"]) == (False, 20)

    url = f"{betrieb}/worktime/people/{his}/days/{marked[0]['day']}/breaks/{rest['breakId']}"
    assert client.put(url, headers=headers, json={"taken": True}).status_code == 200
    seed()
    _, headers = _manager(client, db_session)
    breaks = [rest for day in _technicians_days(client, betrieb, headers)[1] for rest in day["breaks"]]
    assert all(rest["taken"] for rest in breaks)


def test_a_week_a_run_was_cut_off_in_is_completed(seed, db_session, client, monkeypatch):
    """KAN-1876: nothing but the seed's own entries is there, so the next run goes on from them."""
    call, entered = seed_setup._Api.call, []

    def cut_off(self, step, method, path, **request):
        if path.endswith("/presences"):
            entered.append(path)
            if len(entered) == 2:
                raise KeyboardInterrupt
        return call(self, step, method, path, **request)

    with monkeypatch.context() as patched, pytest.raises(KeyboardInterrupt):
        patched.setattr(seed_setup._Api, "call", cut_off)
        seed()
    seed()
    betrieb, headers = _manager(client, db_session)
    worked = [day for day in _technicians_days(client, betrieb, headers)[1] if day["presences"]]
    assert worked and all(len(day["presences"]) == 2 for day in worked)
    assert sorted(len(p["corrections"]) for day in worked for p in day["presences"])[-2:] == [1, 2]


def test_three_absences_stand_in_a_week_to_come_one_of_them_asked_for_by_the_technician(seed, db_session, client):
    """KAN-1873, KAN-1874: approved holidays, an open request and two days entered over a booked job, once,
    however often the seed runs."""
    seed()
    betrieb, headers = _manager(client, db_session)

    def absences() -> dict[str, list[dict]]:
        people = _get(client, betrieb + "/users?limit=100", headers)["items"]
        found = {p["email"]: _get(client, f"{betrieb}/worktime/people/{p['id']}/absences", headers)["items"] for p in people}
        return {email: items for email, items in found.items() if items}

    technician, colleague, booked = seed_test_betrieb.USERS[2], *seed_test_betrieb.STAFF[:2]
    first = absences()
    assert first.keys() == {technician.email, colleague.email, booked.email}
    [asked], [entered], [later] = (first[who.email] for who in (technician, colleague, booked))
    boss = "Claude Geschäftsführer"
    assert (asked["state"], asked["enteredByName"], asked["decidedByName"]) == ("requested", "Claude Werkstatt", None)
    assert (entered["state"], entered["enteredByName"], entered["decidedByName"]) == ("approved", boss, boss)
    assert {absence["category"]["name"] for absence in (asked, entered, later)} == {"Ferien"}
    assert later["state"] == "approved"
    # The same week, Monday to Friday and its Thursday and Friday, at least three weeks on.
    monday = dt.date.fromisoformat(entered["firstDay"])
    assert monday.weekday() == 0 and monday > today_in_session_zone()[0] + dt.timedelta(days=20)
    assert [(dt.date.fromisoformat(a[key]) - monday).days for a in (entered, asked, later) for key in ("firstDay", "lastDay")] == [
        0, 4, 3, 4, 1, 2
    ]
    # Whom the request goes to, and who of the workshop is away then already.
    his = _session(client, technician.email, PASSWORDS["TECHNICIAN"])
    seen = _get(
        client,
        f"{betrieb}/worktime/people/{asked['userId']}/absence-preview?categoryId={asked['category']['id']}"
        f"&firstDay={asked['firstDay']}&lastDay={asked['lastDay']}&absenceId={asked['id']}",
        his,
    )
    assert (seen["goesTo"], seen["department"]) == ([boss], "Werkstatt")
    assert [away["userLabel"] for away in seen["awayColleagues"]] == ["Marco Brunner"]

    # Taken back, it is still his absence: the seed does not ask again.
    _, headers = _manager(client, db_session)
    his = _session(client, technician.email, PASSWORDS["TECHNICIAN"])
    taken_back = client.post(
        f"{betrieb}/worktime/absences/{asked['id']}/withdrawal", headers={**his, "If-Match": str(asked["version"])}
    )
    assert taken_back.status_code == 200, taken_back.text
    seed()
    _, headers = _manager(client, db_session)
    after = absences()
    assert {email: [a["id"] for a in items] for email, items in after.items()} == {
        email: [a["id"] for a in items] for email, items in first.items()
    }


def test_after_a_delivery_the_planner_shows_a_job_to_replan_and_warns(seed, db_session, client):
    """KAN-1874: what the seed booked before the absence is marked, and dragged onto the colleague on holiday it
    warns. A second run books nothing more."""

    seed()
    seed()
    betrieb, headers = _manager(client, db_session)
    location = _get(client, betrieb + "/locations", headers)["items"][0]["id"]
    people = {
        r["userLabel"]: r["id"] for r in _get(client, betrieb + "/planning/resources", headers)["items"] if r["userLabel"]
    }
    today = today_in_session_zone()[0]
    tuesday = today + dt.timedelta(days=7 * seed_setup.ABSENCE_WEEKS_AHEAD + 8 - today.weekday())
    path = f"{betrieb}/planning/day?locationId={location}&date={tuesday.isoformat()}"
    [booking] = _get(client, path, headers)["bookings"]
    assert booking["replan"] is None and booking["job"]["label"] == seed_setup.BOOKED_JOB

    _deliver(client, headers)
    day = _get(client, path, headers)
    [booking] = day["bookings"]
    assert (booking["replan"]["cause"], booking["replan"]["causedByResourceId"]) == ("person_absent", people["Luca Meier"])
    away = {person["resourceId"] for person in day["people"] if person["absences"]}
    assert away == {people["Marco Brunner"], people["Luca Meier"]}
    lift = next(r["resourceId"] for r in booking["resources"] if r["kind"] == "workplace")
    dragged = client.patch(
        f"{betrieb}/planning/bookings/{booking['id']}",
        json={"startsAt": booking["startsAt"], "resourceIds": [lift, people["Marco Brunner"]]},
        headers={**headers, "If-Match": str(booking["version"])},
    )
    assert dragged.status_code == 422, dragged.text
    assert [w["code"] for w in dragged.json()["error"]["details"]["warnings"]] == ["person_absent"]


def test_a_job_a_cut_off_run_left_is_booked_by_the_next(seed, db_session, client, monkeypatch):
    """KAN-1874: the order stands, its booking was refused: the next run books that order's job, not a second one."""

    real = seed_setup._Api.call

    def call(self, step, *args, **kwargs):
        if step == "Booking the sample job":
            raise seed_setup._Refused(step, httpx.Response(409, json={"error": {"message": "not now"}}))
        return real(self, step, *args, **kwargs)

    with monkeypatch.context() as cut:
        cut.setattr(seed_setup._Api, "call", call)
        with pytest.raises(SystemExit):
            seed()
    seed()
    _, headers = _manager(client, db_session)
    fleet = _sample_contact(client, headers, "fleet")
    [order] = _get(client, f"/v1/service-orders?contactId={fleet['id']}", headers)["items"]
    order = _get(client, f"/v1/service-orders/{order['id']}", headers)
    [planned] = order["planning"]["jobs"]
    assert ([job["name"] for job in order["jobs"]], len(planned["bookings"])) == ([seed_setup.BOOKED_JOB], 1)


def test_ten_people_work_there_and_the_seven_staff_are_invited_never_mailed_without_a_password(
    seed, db_session, client, mailbox
):
    seed()
    dealership = _betrieb(db_session)

    users = db_session.scalars(select(User).where(User.tenant_id == dealership.id)).all()
    assert len(users) == 10, "Anto: a garage often has about ten people"
    staff = [user for user in users if user.email in {member.email for member in seed_test_betrieb.STAFF}]
    assert len(staff) == 7 and {user.status for user in staff} == {UserStatus.INVITED}
    staff_ids = [user.id for user in staff]
    assert not db_session.scalars(select(Credential).where(Credential.user_id.in_(staff_ids))).all()
    assert not db_session.scalars(
        select(AuthEvent).where(AuthEvent.kind == AuthEventKind.INVITATION_ISSUED, AuthEvent.user_id.in_(staff_ids))
    ).all()
    assert mailbox == [], "nobody reads these addresses: the set-up mails nothing"


def test_the_set_up_is_written_as_the_geschaeftsfuehrer(seed, db_session):
    seed()
    dealership = _betrieb(db_session)
    manager = _user(db_session, "MANAGER")

    bank_accounts = db_session.scalars(
        select(AuditEvent).where(AuditEvent.tenant_id == dealership.id, AuditEvent.entity_type.like("%bank_account%"))
    ).all()
    assert bank_accounts and {event.actor_id for event in bank_accounts} == {manager.id}


def test_a_list_the_betrieb_changed_is_its_own_and_is_not_written_again(seed, db_session, client):
    seed()
    betrieb, headers = _manager(client, db_session)
    places = [r for r in _get(client, betrieb + "/planning/resources", headers)["items"] if r["kind"] == "workplace"]
    renamed = client.patch(
        f"{betrieb}/planning/resources/{places[0]['id']}",
        json={"name": "Hebebühne Nord"},
        headers={**headers, "If-Match": str(places[0]["version"])},
    )
    assert renamed.status_code == 200, renamed.text

    seed()

    after = {
        r["name"] for r in _get(client, betrieb + "/planning/resources", headers)["items"] if r["kind"] == "workplace"
    }
    assert "Hebebühne Nord" in after and places[0]["name"] not in after
    assert len(after) == len(seed_setup.WORKPLACES)


@pytest.mark.parametrize("kind", ["workplace", "person"])
def test_an_entry_the_betrieb_switched_off_stays_off_and_the_next_run_goes_through(seed, db_session, client, kind):
    seed()
    betrieb, headers = _manager(client, db_session)
    entries = [r for r in _get(client, betrieb + "/planning/resources", headers)["items"] if r["kind"] == kind]
    off = client.patch(
        f"{betrieb}/planning/resources/{entries[-1]['id']}",
        json={"isActive": False},
        headers={**headers, "If-Match": str(entries[-1]["version"])},
    )
    assert off.status_code == 200, off.text

    seed()  # exits 1 if it tries to add the entry again: the application refuses a second one

    after = _get(client, betrieb + "/planning/resources?includeInactive=true", headers)["items"]
    after = [r for r in after if r["kind"] == kind]
    assert len(after) == len(entries)
    assert [r["isActive"] for r in after if r["id"] == entries[-1]["id"]] == [False]


def test_a_list_a_run_left_half_written_is_finished_by_the_next_run(seed, db_session, client, monkeypatch):
    # The first run writes only the first entry of each list, as a run that stopped halfway would.
    with monkeypatch.context() as halfway:
        halfway.setattr(seed_setup, "LABOUR_RATES", seed_setup.LABOUR_RATES[:1])
        halfway.setattr(seed_setup, "SERVICE_PACKAGES", seed_setup.SERVICE_PACKAGES[:1])
        halfway.setattr(seed_setup, "WORKPLACES", seed_setup.WORKPLACES[:1])
        seed()
    betrieb, headers = _manager(client, db_session)
    assert len(_get(client, betrieb + "/labour-rate-categories", headers)["items"]) == 1

    seed()

    categories = _get(client, betrieb + "/labour-rate-categories", headers)["items"]
    assert {(c["name"], len(c["rates"])) for c in categories} == {(name, 1) for name, _ in seed_setup.LABOUR_RATES}
    packages = _get(client, betrieb + "/aftersales/service-packages", headers)["items"]
    assert sorted(p["name"] for p in packages) == sorted(p["name"] for p in seed_setup.SERVICE_PACKAGES)
    resources = _get(client, betrieb + "/planning/resources", headers)["items"]
    assert sorted(r["name"] for r in resources if r["kind"] == "workplace") == sorted(seed_setup.WORKPLACES)


def test_a_betrieb_that_set_its_own_vat_number_keeps_it(seed, db_session, client, monkeypatch):
    # The Betrieb is VAT liable with its number written its own way (TVA, not the seed's MWST) but
    # has no rate yet: the seed adds the rate only.
    original = seed_setup._business
    own_number = seed_test_betrieb.UID + " TVA"
    assert own_number != seed_test_betrieb.VAT_NUMBER

    def with_own_number(api, business, missing):
        details = api.get("Reading the business details", "")
        api.call(
            "Setting the Betrieb's own number",
            "PATCH",
            api.betrieb,
            json={"vatLiable": True, "vatNumber": own_number, "confirmation": True},
            headers={"If-Match": str(details["version"])},
        )
        original(api, business, missing)

    monkeypatch.setattr(seed_setup, "_business", with_own_number)
    seed()

    betrieb, headers = _manager(client, db_session)
    details = _get(client, betrieb, headers)
    assert (details["vatLiable"], details["vatNumber"], details["vatRate"]) == (True, own_number, "8.10")


def test_a_refused_request_stops_the_run_naming_the_step_and_keeps_what_was_written(
    seed, db_session, client, capsys, monkeypatch
):
    monkeypatch.setattr(seed_setup, "BANK_ACCOUNT", {**seed_setup.BANK_ACCOUNT, "iban": "CH00 0000"})

    try:
        seed()
    except SystemExit as exit_:
        assert exit_.code == 1
    else:
        raise AssertionError("a refused request exits 1")

    out = capsys.readouterr().out
    assert "The set-up stopped at Adding the bank account: 422" in out
    betrieb, headers = _manager(client, db_session)
    assert "bank_account" in _missing(client, betrieb, headers)
    assert "vat_and_rounding" not in _missing(client, betrieb, headers), "what was written before it stays"


def test_a_geschaeftsfuehrer_who_enrolled_a_second_factor_stops_the_set_up_saying_so(seed, db_session, client, capsys):
    import pyotp

    seed()
    headers = _session(client, seed_test_betrieb.USERS[0].email, PASSWORDS["MANAGER"])
    begun = client.post("/v1/auth/mfa/totp/enrol", headers=headers).json()
    confirmed = client.post(
        "/v1/auth/mfa/totp/confirm", json={"code": pyotp.TOTP(begun["secret"]).now()}, headers=headers
    )
    assert confirmed.status_code == 200, confirmed.text
    capsys.readouterr()

    try:
        seed()
    except SystemExit as exit_:
        assert exit_.code == 1
    else:
        raise AssertionError("a set-up that cannot sign in exits 1")

    assert "he has a second factor enrolled" in capsys.readouterr().out


def test_an_application_that_does_not_load_stops_only_the_set_up(seed, db_session, client, capsys, monkeypatch):
    def broken():
        raise ImportError("No module named 'a_missing_module'")

    monkeypatch.setattr(seed_setup, "_load_application", broken)

    try:
        seed()
    except SystemExit as exit_:
        assert exit_.code == 1
    else:
        raise AssertionError("a set-up that cannot load the application exits 1")

    out = capsys.readouterr().out
    assert "The set-up could not load the application: No module named 'a_missing_module'" in out
    _session(client, seed_test_betrieb.USERS[0].email, PASSWORDS["MANAGER"])  # the users and passwords stay
    assert _acceptances(db_session, _betrieb(db_session)), "and so do the legal texts"


def test_the_set_up_leaves_the_applications_overrides_as_it_found_them(seed, client):
    before = dict(fastapi_app.dependency_overrides)

    seed()

    assert fastapi_app.dependency_overrides == before


def test_a_sign_out_that_fails_still_leaves_the_applications_overrides_as_it_found_them(seed, client, monkeypatch):
    real_load = seed_setup._load_application

    def with_a_broken_sign_out():
        test_client, application = real_load()

        class BrokenSignOut(test_client):
            def post(self, url, *args, **kwargs):
                if url == "/v1/auth/logout":
                    raise RuntimeError("the sign-out broke")
                return super().post(url, *args, **kwargs)

        return BrokenSignOut, application

    monkeypatch.setattr(seed_setup, "_load_application", with_a_broken_sign_out)
    before = dict(fastapi_app.dependency_overrides)

    with pytest.raises(RuntimeError, match="the sign-out broke"):
        seed()

    assert fastapi_app.dependency_overrides == before
    assert not seed_setup._SET_UP_SESSION_FACTORY, "the set-up's database is let go of too"


def test_the_set_up_lets_go_of_the_database_it_ran_on(seed, _postgres_schema):
    """KAN-1140's fault, here in the seed: FastAPI keeps every dependency override it has seen
    (`lru_cache` keyed by the callable), so an override made per run would keep that run's session
    factory, its engine and the engine's compiled statements alive for the rest of the process -
    about 3 MB a test here. Run on an engine of its own, the set-up leaves that engine collectable."""

    on_test_engine = seed_test_betrieb.SessionLocal  # the `seed` fixture's, on the test's engine
    own = _make_engine()
    if _postgres_schema is None:  # the SQLite fast lane: a fresh in-memory database
        _create_all(own)
    seed_test_betrieb.SessionLocal = sessionmaker(bind=own, autoflush=False, autocommit=False, expire_on_commit=False)
    try:
        seed()
    finally:
        seed_test_betrieb.SessionLocal = on_test_engine
    release_engine(own)
    seen = weakref.ref(own)
    del own

    assert _collected(seen), "something the set-up handed the application still holds its engine"


def test_a_workshop_order_goes_from_reception_to_ready_for_billing_on_what_the_seed_set_up(seed, db_session, client):
    """The exit criterion's workshop flow, at the API: the Geschäftsführer (the service advisor) takes
    a sample customer's car in with a seeded package, the technician clocks and reports done, the Geschäftsführer
    checks, chooses the time to bill and confirms «Rechnungsbereit». No event is delivered."""

    seed()
    betrieb, gf = _manager(client, db_session)
    tech = _session(client, seed_test_betrieb.USERS[2].email, PASSWORDS["TECHNICIAN"])

    def ok(response, status: int = 200) -> dict:
        assert response.status_code == status, response.text
        return response.json()

    location = _get(client, betrieb + "/locations", gf)["items"][0]["id"]
    package = next(
        p
        for p in _get(client, betrieb + "/aftersales/service-packages", gf)["items"]
        if p["name"] == "Bremsbeläge vorne ersetzen"
    )
    # Laura Muster brings her car, one of the sample records (PR-4).
    contact = _sample_contact(client, gf, "laura")
    car = samples.CUSTOMER_CARS[0]
    owned = _get(client, f"/v1/contacts/{contact['id']}/vehicles", gf)["items"]
    vehicle = next(link["vehicle"] for link in owned if link["vehicle"]["vin"] == car.vin)
    order = ok(
        client.post(
            "/v1/service-orders",
            headers=gf,
            json={"locationId": location, "contactId": contact["id"], "vehicleId": vehicle["id"]},
        ),
        201,
    )
    path = f"/v1/service-orders/{order['id']}"

    def version() -> dict[str, str]:
        return {**gf, "If-Match": str(_get(client, path, gf)["version"])}

    order = ok(client.post(path + "/jobs", json={"name": package["name"]}, headers=version()), 201)
    job = order["jobs"][0]["id"]
    ok(
        client.post(f"{path}/jobs/{job}/service-packages", json={"servicePackageId": package["id"]}, headers=version()),
        201,
    )
    ok(
        client.post(
            path + "/answers",
            json={"channel": "desk", "jobs": [{"jobId": job, "result": "accepted"}]},
            headers=version(),
        ),
        201,
    )
    order = ok(client.post(path + "/arrival", json={"mileage": 42_000}, headers=version()), 201)
    labour = [p for p in order["jobs"][0]["positions"] if p["kind"] == "labour_time"]
    assert labour, "the package's labour position"
    for position in labour:
        ok(client.post(f"/v1/technician/positions/{position['id']}/clock", json={}, headers=tech), 201)
        ok(
            client.post(
                f"/v1/technician/positions/{position['id']}/done",
                json={},
                headers={**tech, "If-Match": version()["If-Match"]},
            )
        )
    ok(client.post(path + "/quality-checks", json={"passed": True}, headers=version()), 201)
    for position in labour:
        billing_version = str(_get(client, path + "/billing", gf)["version"])
        ok(
            client.put(
                f"{path}/positions/{position['id']}/time-to-bill",
                json={"choice": "offered"},
                headers={**gf, "If-Match": billing_version},
            )
        )
    billing = _get(client, path + "/billing", gf)
    assert billing["stops"] == []

    made = ok(
        client.post(path + "/ready-for-billing", json={}, headers={**gf, "If-Match": str(billing["version"])}), 201
    )

    assert made["package"]["invoiceRecipientLabel"] == "Laura Muster"
    assert _get(client, path, gf)["state"] == "ready_for_billing"


# --- the sample records (PR-4) ----------------------------------------------------------------------
# Through the application as the Geschäftsführer, after the set-up: contacts, customer cars, a trade-in
# valuation, stock cars, an open offer and a confirmed contract. On staging the cars are matched to the
# passenger cars the platform's catalogue holds (Anto, 2026-12-14); the `catalogue` fixture gives the
# test database one, with names of its own.

# The passenger cars the sample cars may be matched to: name -> (brand, model group, built from and to
# (YYYYMM, or None where the catalogue states model years instead), first model year, new price).
CATALOGUE_CARS: dict[str, tuple[str, str, int | None, int | None, int | None, str | None]] = {
    "Gipfel 1.0 Basis": ("Alpenwagen", "Gipfel", None, None, 2015, "24500.00"),
    "Gipfel 1.5 Komfort": ("Alpenwagen", "Gipfel", None, None, 2015, "29900.00"),
    "Firn Elektro": ("Alpenwagen", "Firn", None, None, 2015, "45000.00"),
    "Strom Plus": ("Rheinmobil", "Strom", None, None, 2015, "52000.00"),
    "Delta Kombi": ("Rheinmobil", "Delta", None, None, 2015, None),
    "Delta Kombi 4x4": ("Rheinmobil", "Delta", None, None, 2015, "41000.00"),
    "Kamm Sport": ("Jura Motors", "Kamm", None, None, 2015, "61000.00"),
    "Grat 1.4": ("Alpenwagen", "Grat", None, None, 2015, "27000.00"),
    "Fluss 2.0": ("Rheinmobil", "Fluss", None, None, 2015, "32000.00"),  # without VAT: see NET_PRICED
    "Velo T": ("Jura Motors", "Velo", 201709, 202009, 2018, "80000.00"),  # built until 09.2020
}
CATALOGUE = {brand for brand, *_ in CATALOGUE_CARS.values()}
# A car whose new price the catalogue states without VAT (`price_is_net`): the samples add the
# Betrieb's rate to it. With the fixture as it is, the demonstration car takes it; at 32'000 its list
# price is 33'900 with 7.7 % and 34'900 with 8.1 %, so a test tells the rates apart.
NET_PRICED = {"Fluss 2.0"}


def _garage_price(amount: Decimal) -> Decimal:
    """The nearest thousand, less 100: how the samples write a price."""
    return (amount / 1000).quantize(Decimal(1), rounding=ROUND_HALF_UP) * 1000 - 100


@pytest.fixture()
def catalogue(db_session) -> dict[str, object]:
    """Passenger cars in the catalogue, as staging's holds them (there: what auto-i-dat delivered to
    other Betriebe's lookups), plus cars the sample records must never take: a light commercial one,
    one whose kind is not known, one whose model years begin next year, and one built in 1982 and
    1983 only, of which no sample car is."""

    from app.vehicle.models.catalogue import Brand, ModelGroup, ModelVariant

    next_year = today_in_session_zone()[0].year + 1
    not_taken: dict[str, tuple[str, str, int | None, int | None, int | None, str | None]] = {
        "Kasten Lang": ("Aare Nutzfahrzeuge", "Kasten", None, None, 2015, None),
        "Kasten Kurz": ("Aare Nutzfahrzeuge", "Kasten", None, None, 2015, None),
        "Morgen Eins": ("Zukunft Werke", "Morgen", None, None, next_year, None),
        "Klassik GL": ("Altwerk", "Klassik", 198201, 198312, None, "9000.00"),
    }
    brands: dict[str, object] = {}
    groups: dict[tuple[str, str], object] = {}
    variants: dict[str, object] = {}
    for name, (brand_name, group_name, built_from, built_to, year_from, price) in {
        **CATALOGUE_CARS,
        **not_taken,
    }.items():
        if brand_name not in brands:
            brand = Brand(code=f"b-{uuid.uuid4().hex[:8]}", display_name=brand_name)
            db_session.add(brand)
            db_session.flush()
            brands[brand_name] = brand.id
        if (brand_name, group_name) not in groups:
            group = ModelGroup(brand_id=brands[brand_name], name=group_name)
            db_session.add(group)
            db_session.flush()
            groups[brand_name, group_name] = group.id
        variant = ModelVariant(
            model_group_id=groups[brand_name, group_name],
            name=name,
            vehicle_kind={"Kasten Lang": "light_commercial", "Kasten Kurz": None}.get(name, "passenger_car"),
            production_from=built_from,
            production_to=built_to,
            model_year_from=year_from,
            base_price=Decimal(price) if price else None,
            base_price_year=2024 if price else None,
            price_is_net=name in NET_PRICED if price else None,
        )
        db_session.add(variant)
        db_session.flush()
        variants[name] = variant.id
    db_session.commit()
    return variants


def _sample_contact(client, headers, key: str) -> dict:
    sample = next(contact for contact in samples.SAMPLE_CONTACTS if contact.key == key)
    found = [c for c in _get(client, f"/v1/contacts?q={sample.email}", headers)["items"] if c["email"] == sample.email]
    assert len(found) == 1, sample.email
    return _get(client, f"/v1/contacts/{found[0]['id']}", headers)


def _stock(client, headers) -> dict[str, dict]:
    """The sample stock cars there are, by key."""
    items = {item["vin"]: item for item in _get(client, "/v1/inventory/stock-items?limit=50", headers)["items"]}
    return {spec.key: items[spec.vin] for spec in samples.STOCK_CARS if spec.vin in items}


def test_the_sample_records_are_the_ones_the_ticket_names(seed, catalogue, db_session, client):
    """Contacts (individual and business), vehicles with make, model and plate, stock cars with prices
    in each state a car reaches before it is sold, one open offer, one valuation."""

    seed()
    _, gf = _manager(client, db_session)
    seller = _user(db_session, "SELLER")

    contacts = {sample.key: _sample_contact(client, gf, sample.key) for sample in samples.SAMPLE_CONTACTS}
    assert {key: (c["contactType"], c["language"]) for key, c in contacts.items()} == {
        "laura": ("individual", "de"),
        "marc": ("individual", "fr"),
        "fleet": ("business", "de"),
        "importer": ("business", "de"),
    }
    assert contacts["importer"]["roles"] == ["supplier"]
    assert all(contact["phoneMobile"] is None for contact in contacts.values()), "no number that could be someone's"

    for car in samples.CUSTOMER_CARS:
        owned = _get(client, f"/v1/contacts/{contacts[car.owner]['id']}/vehicles", gf)["items"]
        vehicle = next(link["vehicle"] for link in owned if link["vehicle"]["vin"] == car.vin)
        assert vehicle["make"] in CATALOGUE and vehicle["model"], car.vin
        plates = _get(client, f"/v1/vehicle-mdm/{vehicle['id']}/plates", gf)
        assert [plate["plate"] for plate in plates] == [f"{car.canton} {car.plate}"]

    stock = _stock(client, gf)
    assert {key: (item["lifecycleStatus"], item["condition"]) for key, item in stock.items()} == {
        "ordered": ("pipeline", "new"),
        "demo": ("in_stock", "demo"),
        "used": ("in_stock", "used"),
        "reserved": ("in_stock", "new"),
    }
    for spec in samples.STOCK_CARS:
        item = stock[spec.key]
        assert any(item["vehicleLabel"].startswith(brand) for brand in CATALOGUE), item["vehicleLabel"]
        assert item["supplierContactId"] == (contacts["importer"]["id"] if spec.bought else None)
    assert [item["reservationState"] for item in stock.values()] == ["none", "none", "none", "reserved"]

    contract = _get(client, f"/v1/sales/contracts/{stock['reserved']['reservedByContractId']}", gf)
    assert (contract["status"], contract["contactId"]) == ("confirmed", contacts["fleet"]["id"])
    offers = _get(client, f"/v1/sales/offers?contactId={contacts['laura']['id']}", gf)["items"]
    assert [(o["status"], o["stockItemId"], o["ownerUserId"]) for o in offers] == [
        ("open", stock["used"]["id"], str(seller.id))
    ]
    # KAN-962 PR-5: the offer and the contract name their car, as one made on screen does, so the
    # sales list, the workspace and the documents show it.
    assert offers[0]["vehicleLabel"] == stock["used"]["vehicleLabel"]
    assert contract["vehicleLabel"] == stock["reserved"]["vehicleLabel"]
    listed = {deal["number"]: deal for deal in _get(client, "/v1/sales/deals?limit=50", gf)["items"]}
    assert listed[offers[0]["offerNumber"]]["vehicleLabel"] == stock["used"]["vehicleLabel"]
    assert listed[contract["contractNumber"]]["vehicleLabel"] == stock["reserved"]["vehicleLabel"]
    valuations = _get(client, f"/v1/valuations?q={samples.TRADE_IN['vin']}", gf)["items"]
    assert [(v["status"], v["contactId"]) for v in valuations] == [("valid", contacts["marc"]["id"])]
    assert valuations[0]["vehicleMake"] in CATALOGUE


def test_the_cars_are_passenger_cars_of_the_catalogue_and_no_name_of_it_is_printed(seed, catalogue, db_session, capsys):
    """The catalogue's rows are what auto-i-dat delivered: the seed reads them and prints none (the
    deploy log is read through a connector)."""

    from app.inventory.models.stock_item import StockItem
    from app.vehicle.models.configuration import VehicleConfiguration
    from app.vehicle.models.vehicle_mdm import VehicleMdm

    seed()

    out = capsys.readouterr().out
    names = CATALOGUE | {group for _, group, *_ in CATALOGUE_CARS.values()} | set(CATALOGUE_CARS)
    assert not [name for name in names if name in out]
    dealership = _betrieb(db_session)
    configurations = db_session.scalars(
        select(VehicleConfiguration).where(VehicleConfiguration.tenant_id == dealership.id)
    ).all()
    sample_vins = {car.vin for car in samples.CUSTOMER_CARS}
    vehicles = db_session.scalars(select(VehicleMdm).where(VehicleMdm.vin.in_(sample_vins))).all()
    chosen = {c.catalogue_variant_id for c in configurations} | {v.catalogue_variant_id for v in vehicles}
    assert None not in chosen and len(vehicles) == 3
    assert not chosen & {catalogue["Kasten Lang"], catalogue["Kasten Kurz"]}, "passenger cars only"
    assert catalogue["Morgen Eins"] not in chosen, "none whose model years have not begun"
    assert catalogue["Klassik GL"] not in chosen, "none built long before the car is registered"
    assert len({v.catalogue_variant_id for v in vehicles}) == 3, "three different cars"
    stock = db_session.scalars(select(StockItem).where(StockItem.tenant_id == dealership.id)).all()
    assert len(stock) == len(samples.STOCK_CARS)


def test_each_car_fits_its_part_is_of_another_make_first_and_is_priced_from_its_new_price(
    seed, catalogue, db_session, client
):
    """KAN-962 PR-5: PR-4 took the first car by name whose model years had begun, and so gave a car
    built in 1983 for a used car registered in 2022 and a car no longer built for a new one, at fixed
    prices whatever the car. Each sample car is now one the catalogue says was built in the months its
    part needs (a customer car or the used car: the month of its first registration; the demonstration
    car: from then to today; a new car: still built today, and one already bought built by the day it
    was bought), each of another make while there are makes, then of another model; a stock car's
    prices are shares of its catalogue car's new price with VAT (the Betrieb's rate added where the
    catalogue states it without), the trade-in offer too."""

    from app.vehicle.models.configuration import VehicleConfiguration
    from app.vehicle.models.vehicle_mdm import VehicleMdm

    seed()
    _, gf = _manager(client, db_session)
    names = {variant_id: name for name, variant_id in catalogue.items()}
    vat_rate = _betrieb(db_session).vat_rate
    assert vat_rate == Decimal(seed_setup.VAT_RATE)

    def built_through(name: str, span: tuple[dt.date, dt.date]) -> bool:
        _, _, built_from, built_to, year_from, _ = CATALOGUE_CARS[name]
        first, last = (day.year * 100 + day.month for day in span)
        if built_from is not None:
            return built_from <= first and (built_to is None or built_to >= last)
        return year_from is not None and year_from <= span[0].year

    def new_price(name: str) -> Decimal:
        price = Decimal(CATALOGUE_CARS[name][5] or "0")
        return price * (1 + vat_rate / 100) if name in NET_PRICED else price

    def hundreds(amount: Decimal) -> Decimal:
        return (amount / 100).quantize(Decimal(1), rounding=ROUND_HALF_UP) * 100

    customer = [
        names[db_session.scalar(select(VehicleMdm.catalogue_variant_id).where(VehicleMdm.vin == car.vin))]
        for car in samples.CUSTOMER_CARS
    ]
    stock = _stock(client, gf)
    in_stock = [
        names[db_session.get(VehicleConfiguration, uuid.UUID(stock[spec.key]["configurationId"])).catalogue_variant_id]
        for spec in samples.STOCK_CARS
    ]
    chosen = customer + in_stock
    spans = samples._spans(today_in_session_zone()[0])
    for name, span in zip(chosen, spans, strict=True):
        assert built_through(name, span), (name, span)
    makes = [CATALOGUE_CARS[name][0] for name in chosen]
    assert len(set(makes[: len(CATALOGUE)])) == len(CATALOGUE), "another make for each while there are makes"
    assert len({CATALOGUE_CARS[name][:2] for name in chosen}) == len(chosen), "then another model for each"
    assert NET_PRICED & set(in_stock), "the fixture lets a car priced without VAT be taken"
    for spec, name in zip(samples.STOCK_CARS, in_stock, strict=True):
        item = stock[spec.key]
        listed = _garage_price(new_price(name) * Decimal(spec.shares[0]))
        assert Decimal(item["listPrice"]) == listed, spec.key
        assert Decimal(item["effectivePrice"]) == min(listed, _garage_price(listed * Decimal(spec.shares[1])))
        if spec.bought:
            assert Decimal(item["purchasePrice"]) == hundreds(listed * Decimal(spec.shares[2])), spec.key
        assert Decimal(item["effectivePrice"]) > Decimal(item["purchasePrice"] or 0), "sold above its cost"
    marc = customer[[car.vin for car in samples.CUSTOMER_CARS].index(samples.TRADE_IN["vin"])]
    valuation = _get(client, f"/v1/valuations?q={samples.TRADE_IN['vin']}", gf)["items"][0]
    assert Decimal(valuation["finalOffer"]) == hundreds(new_price(marc) * samples.TRADE_IN_SHARE)


def test_a_new_price_without_vat_gets_the_rate_the_betrieb_set_itself(seed, catalogue, db_session, client, monkeypatch):
    """KAN-962 review: the rate added to a new price the catalogue states without VAT is the Betrieb's
    own, read as it stands when the sample records are written, not the seed's 8.1: here the
    Geschäftsführer set 7.7 % after a run that stopped before them."""

    from app.vehicle.models.configuration import VehicleConfiguration

    real = seed_setup._Api.call

    def refuse_the_rate(self, step, method, path, **request):
        if step == "Reading the VAT rate":
            raise seed_setup._Refused(step, self.client.get("/v1/no-such-path"), "refused here")
        return real(self, step, method, path, **request)

    monkeypatch.setattr(seed_setup._Api, "call", refuse_the_rate)
    with pytest.raises(SystemExit):
        seed()
    monkeypatch.setattr(seed_setup._Api, "call", real)
    _, gf = _manager(client, db_session)
    assert _stock(client, gf) == {}, "stopped before the sample records"
    betrieb = f"/v1/dealerships/{_betrieb(db_session).id}"
    details = _get(client, betrieb, gf)
    assert Decimal(details["vatRate"]) == Decimal(seed_setup.VAT_RATE), "the set-up's, before the change"
    changed = client.patch(
        betrieb,
        json={"vatRate": "7.70", "confirmation": True},
        headers={**gf, "If-Match": str(details["version"])},
    )
    assert changed.status_code == 200, changed.text

    seed()

    net = {catalogue[name] for name in NET_PRICED}
    stock = _stock(client, gf)
    (item,) = [
        item
        for item in stock.values()
        if db_session.get(VehicleConfiguration, uuid.UUID(item["configurationId"])).catalogue_variant_id in net
    ]
    new_price = Decimal(CATALOGUE_CARS["Fluss 2.0"][5])
    assert Decimal(item["listPrice"]) == _garage_price(new_price * Decimal("1.077")) == Decimal(33900)
    assert _garage_price(new_price * Decimal("1.081")) == Decimal(34900), "the seed's own rate would give this"


def test_a_new_price_without_vat_gets_the_betriebs_rate_and_one_with_it_stays():
    """The catalogue states a new price with VAT or without (`priceIsNet`); the samples write one price
    with VAT (ADR-057), so they add the rate the Betrieb works with to one stated without."""

    def configuration(price: str | None, net: bool | None) -> dict:
        return {"spec": {"basePrice": price, "priceIsNet": net}}

    assert samples._new_price(configuration("10000.00", True), Decimal("7.7")) == Decimal("10770.00")
    assert samples._new_price(configuration("10000.00", True), Decimal("8.1")) == Decimal("10810.00")
    assert samples._new_price(configuration("10000.00", False), Decimal("8.1")) == Decimal("10000.00")
    assert samples._new_price(configuration("10000.00", None), Decimal("8.1")) == Decimal("10000.00")
    assert samples._new_price(configuration(None, True), Decimal("8.1")) is None
    assert samples._new_price({}, Decimal("8.1")) is None


def test_without_a_catalogue_the_cars_are_named_by_hand(seed, db_session, client, capsys):
    seed()

    assert "The catalogue holds no passenger car: the sample cars are named by hand." in capsys.readouterr().out
    _, gf = _manager(client, db_session)
    stock = _stock(client, gf)
    for spec in samples.STOCK_CARS:
        typed = spec.by_hand
        item = stock[spec.key]
        assert item["vehicleLabel"] == f"{typed.make} {typed.model} {typed.variant}"
        # A car named by hand has no new price in the catalogue: the fixed figures.
        assert (item["listPrice"], item["effectivePrice"]) == (spec.list_price, spec.price)
        assert item["purchasePrice"] == (spec.bought[1] if spec.bought else None)
    valuation = _get(client, f"/v1/valuations?q={samples.TRADE_IN['vin']}", gf)["items"][0]
    assert (valuation["vehicleMake"], valuation["vehicleModel"]) == ("Toyota", "Yaris")
    assert valuation["finalOffer"] == samples.TRADE_IN["finalOffer"]


def test_the_sample_records_are_written_as_the_geschaeftsfuehrer(seed, catalogue, db_session, client):
    seed()
    manager = str(_user(db_session, "MANAGER").id)
    _, gf = _manager(client, db_session)

    contacts = [_sample_contact(client, gf, sample.key) for sample in samples.SAMPLE_CONTACTS]
    assert {contact["createdBy"] for contact in contacts} == {manager}
    stock_events = db_session.scalars(
        select(AuditEvent).where(
            AuditEvent.tenant_id == _betrieb(db_session).id, AuditEvent.entity_type.like("%stock%")
        )
    ).all()
    assert stock_events and {str(event.actor_id) for event in stock_events} == {manager}


def test_a_second_run_with_the_catalogue_writes_nothing_but_the_sign_in_and_out(seed, catalogue, db_session, capsys):
    seed()
    before = _counts(db_session)
    capsys.readouterr()

    seed()

    assert _counts(db_session)[:-1] == before[:-1]
    assert "Added" not in capsys.readouterr().out


def test_what_the_betrieb_did_with_a_sample_record_stands(seed, catalogue, db_session, client):
    """A record found by its key is the seed's whatever the Betrieb has done with it: the offer it
    cancelled is not made again, the contact it renamed keeps the name."""

    seed()
    _, gf = _manager(client, db_session)
    laura = _sample_contact(client, gf, "laura")
    offer = _get(client, f"/v1/sales/offers?contactId={laura['id']}", gf)["items"][0]
    cancelled = client.post(
        f"/v1/sales/offers/{offer['id']}/cancel",
        json={"reason": "Die Kundin hat abgesagt."},
        headers={**gf, "If-Match": str(offer["version"])},
    )
    assert cancelled.status_code == 200, cancelled.text
    renamed = client.patch(
        f"/v1/contacts/{laura['id']}",
        json={"lastName": "Muster-Frei"},
        headers={**gf, "If-Match": str(laura["version"])},
    )
    assert renamed.status_code == 200, renamed.text

    seed()

    offers = _get(client, f"/v1/sales/offers?contactId={laura['id']}", gf)["items"]
    assert [o["status"] for o in offers] == ["cancelled"]
    assert _sample_contact(client, gf, "laura")["lastName"] == "Muster-Frei"


def test_a_plate_or_an_owner_the_betrieb_ended_stays_ended(seed, catalogue, db_session, client):
    """KAN-962 review: a plate the Betrieb ended, and an owner it removed, were the seed's: a later run
    gives the car neither again."""

    seed()
    _, gf = _manager(client, db_session)
    car = samples.CUSTOMER_CARS[0]
    owner = _sample_contact(client, gf, car.owner)
    link = next(
        link
        for link in _get(client, f"/v1/contacts/{owner['id']}/vehicles", gf)["items"]
        if link["vehicle"]["vin"] == car.vin
    )
    plates_path = f"/v1/vehicle-mdm/{link['vehicleId']}/plates"
    plate = _get(client, plates_path, gf)[0]
    ended = client.post(
        f"{plates_path}/{plate['id']}/end",
        json={"validTo": today_in_session_zone()[0].isoformat()},
        headers={**gf, "If-Match": str(plate["version"])},
    )
    assert ended.status_code == 200, ended.text
    removed = client.delete(f"/v1/contacts/{owner['id']}/vehicles/{link['id']}", headers=gf)
    assert removed.status_code == 204, removed.text

    seed()

    assert [(p["plate"], p["validTo"] is not None) for p in _get(client, plates_path, gf)] == [
        (f"{car.canton} {car.plate}", True)
    ]
    current = _get(client, f"/v1/contacts/{owner['id']}/vehicles", gf)["items"]
    assert car.vin not in {link["vehicle"]["vin"] for link in current}


def test_the_first_half_of_a_write_the_seed_left_is_taken_up_by_the_next_run(
    seed, catalogue, db_session, client, capsys, monkeypatch
):
    """KAN-962 review: a configuration made before its stock car was refused, and an offer started
    before it was filled in, are the ones the next run goes on with (the `Idempotency-Key` the
    screens send), not made a second time beside them."""

    real = seed_setup._Api.call
    ordered = next(spec.vin for spec in samples.STOCK_CARS if spec.key == "ordered")
    to_refuse = {f"Adding the stock car {ordered}", "Filling in the sample offer"}
    configured: list[str] = []
    started: list[str] = []

    def refuse_each_once(self, step, method, path, **request):
        if step in to_refuse:
            to_refuse.discard(step)
            raise seed_setup._Refused(step, self.client.get("/v1/no-such-path"), "refused here")
        answer = real(self, step, method, path, **request)
        if step == f"Configuring the stock car {ordered}":
            configured.append(answer["id"])
        if step == "Starting the sample offer":
            started.append(answer["id"])
        return answer

    monkeypatch.setattr(seed_setup._Api, "call", refuse_each_once)
    for refused in (f"Adding the stock car {ordered}", "Filling in the sample offer"):
        with pytest.raises(SystemExit):
            seed()
        assert f"The sample records stopped at {refused}: 404 refused here" in capsys.readouterr().out
    seed()

    _, gf = _manager(client, db_session)
    assert len(configured) == 2 and configured[0] == configured[1], "the configuration made once"
    assert _stock(client, gf)["ordered"]["configurationId"] == configured[0]
    laura = _sample_contact(client, gf, "laura")
    offers = _get(client, f"/v1/sales/offers?contactId={laura['id']}", gf)["items"]
    assert [(o["id"], o["status"]) for o in offers] == [(started[0], "open")]
    assert started[:2] == [started[0], started[0]], "Laura Muster's offer started once"
    every_offer = _get(client, "/v1/sales/offers?limit=50", gf)["items"]
    assert len(every_offer) == 2 and all(o["contactId"] for o in every_offer), "no empty offer left"


def test_a_plate_and_an_owner_added_later_are_dated_from_the_cars_own_first_registration(
    seed, catalogue, db_session, client, monkeypatch
):
    """KAN-962 review: a run that stopped after writing a car leaves its plate and owner to the next
    one; should the Betrieb have corrected the car's first registration in between, the plate and the
    owner start on the first registration the car has, not on the sample's."""

    real = seed_setup._Api.call
    car = samples.CUSTOMER_CARS[0]
    to_refuse = {f"Adding the plate of {car.vin}"}

    def refuse_once(self, step, method, path, **request):
        if step in to_refuse:
            to_refuse.discard(step)
            raise seed_setup._Refused(step, self.client.get("/v1/no-such-path"), "refused here")
        return real(self, step, method, path, **request)

    monkeypatch.setattr(seed_setup._Api, "call", refuse_once)
    with pytest.raises(SystemExit):
        seed()
    from app.vehicle.models.vehicle_mdm import VehicleMdm

    _, gf = _manager(client, db_session)
    vehicle_id = db_session.scalar(select(VehicleMdm.id).where(VehicleMdm.vin == car.vin))
    vehicle = _get(client, f"/v1/vehicle-mdm/{vehicle_id}", gf)
    assert vehicle["firstRegistrationDate"] == car.registered.isoformat() == "2019-04-12", "the sample's"
    corrected = client.patch(
        f"/v1/vehicle-mdm/{vehicle['id']}",
        json={"firstRegistrationDate": "2019-05-20"},
        headers={**gf, "If-Match": str(vehicle["version"])},
    )
    assert corrected.status_code == 200, corrected.text
    seed()

    owner = _sample_contact(client, gf, car.owner)
    link = next(
        link
        for link in _get(client, f"/v1/contacts/{owner['id']}/vehicles", gf)["items"]
        if link["vehicle"]["vin"] == car.vin
    )
    assert link["vehicleId"] == vehicle["id"]
    assert [p["validFrom"] for p in _get(client, f"/v1/vehicle-mdm/{vehicle['id']}/plates", gf)] == ["2019-05-20"]
    assert link["effectiveFrom"].startswith("2019-05-20")


def test_each_car_is_asked_for_the_months_its_part_needs_and_takes_another_make_first(monkeypatch):
    """KAN-962 PR-5: each sample car asks for a car built in the months its part needs (a new car still
    built today, also on 10 January; the reserved one built by the day it was bought), and takes the
    first of that spread whose make no car before it has, then the first whose model none has, then a
    variant none took; only when every one is taken does it share one."""

    from app.vehicle.public import CatalogueVariantPick

    make = [uuid.uuid4() for _ in range(3)]
    model = [uuid.uuid4() for _ in range(5)]
    # Brands in turn, as the read gives them: make 0 (models 0, 1), make 1 (models 2, 3), make 2 (model 4).
    shared = [
        CatalogueVariantPick(uuid.uuid4(), model[g], make[b]) for g, b in ((0, 0), (2, 1), (4, 2), (1, 0), (3, 1))
    ]
    other_variant = CatalogueVariantPick(uuid.uuid4(), model[0], make[0])  # model 0 again, another variant
    today = dt.date(2027, 1, 10)
    by_key = {spec.key: spec for spec in samples.STOCK_CARS}
    used = (by_key["used"].registered, by_key["used"].registered)
    asked: list[tuple[dt.date, dt.date]] = []

    def read(db, *, vehicle_kind, built_from, built_until):
        assert vehicle_kind == "passenger_car"
        asked.append((built_from, built_until))
        return shared + [other_variant] if (built_from, built_until) == used else shared

    zone = today_in_session_zone()[1]
    monkeypatch.setattr(samples, "today_in_session_zone", lambda: (today, zone))
    monkeypatch.setattr(samples, "catalogue_variants_across_brands", read)

    picked = samples.catalogue_cars(None)

    reserved_bought = today - dt.timedelta(days=by_key["reserved"].bought[0])
    assert [spec.key for spec in samples.STOCK_CARS] == ["ordered", "demo", "used", "reserved"]
    wanted = [(car.registered, car.registered) for car in samples.CUSTOMER_CARS] + [
        (today, today),
        (by_key["demo"].registered, today),
        used,
        (reserved_bought, today),
    ]
    assert sorted(asked) == sorted(set(wanted)), "one read per span"
    assert reserved_bought == dt.date(2026, 12, 2), "bought in the year before: built by then, still built"
    assert picked[:3] == shared[:3], "a car of each make first (the customer cars)"
    assert picked[3:5] == shared[3:5], "then of each model not yet taken (the ordered and the demonstration car)"
    assert picked[5] == other_variant, "then a variant not yet taken (the used car)"
    assert picked[6] == shared[0], "then the first one again (the reserved car)"


def test_sample_records_that_cannot_be_loaded_stop_only_the_set_up_and_say_so(seed, db_session, capsys, monkeypatch):
    """KAN-962 review: the samples' module, a sibling of the seed, is loaded with the set-up; should it
    fail to load, the run says that it is the sample records, and the users stay."""

    monkeypatch.setitem(sys.modules, "seed_test_betrieb_samples", None)  # an import of it then fails

    with pytest.raises(SystemExit) as exited:
        seed()

    assert exited.value.code == 1
    assert "The set-up could not load its sample records" in capsys.readouterr().out
    assert _user(db_session, "MANAGER").status == UserStatus.ACTIVE


def test_a_set_up_that_cannot_be_loaded_stops_only_the_set_up_and_says_so(seed, db_session, capsys, monkeypatch):
    """KAN-962 PR-5: the set-up is a sibling module of the seed, loaded when the set-up starts; should
    it fail to load, the run says so, and the Betrieb, its users and the legal texts stay."""

    monkeypatch.setitem(sys.modules, "seed_test_betrieb_setup", None)  # an import of it then fails

    with pytest.raises(SystemExit) as exited:
        seed()

    assert exited.value.code == 1
    assert "The set-up could not be loaded" in capsys.readouterr().out
    assert _user(db_session, "MANAGER").status == UserStatus.ACTIVE


def test_a_step_the_seed_left_half_done_is_finished_by_the_next_run(
    seed, catalogue, db_session, client, capsys, monkeypatch
):
    """A refusal stops the run naming the step; the next run books the purchase it left and goes on."""

    real = seed_setup._Api.call
    used = next(spec.vin for spec in samples.STOCK_CARS if spec.key == "used")

    def refuse_the_purchase(self, step, method, path, **request):
        if step == f"Booking the purchase of {used}":
            raise seed_setup._Refused(step, self.client.get("/v1/no-such-path"), "refused here")
        return real(self, step, method, path, **request)

    monkeypatch.setattr(seed_setup._Api, "call", refuse_the_purchase)
    with pytest.raises(SystemExit) as exited:
        seed()
    assert exited.value.code == 1
    assert f"The sample records stopped at Booking the purchase of {used}: 404 refused here" in capsys.readouterr().out
    _, gf = _manager(client, db_session)
    assert _stock(client, gf)["used"]["lifecycleStatus"] == "pipeline"

    monkeypatch.setattr(seed_setup._Api, "call", real)
    seed()

    stock = _stock(client, gf)
    assert stock["used"]["lifecycleStatus"] == "in_stock"
    # Bought for its share of the list price the first run wrote, read back from the car's configuration.
    spec = next(spec for spec in samples.STOCK_CARS if spec.key == "used")
    bought = Decimal(stock["used"]["listPrice"]) * Decimal(spec.shares[2])
    assert Decimal(stock["used"]["purchasePrice"]) == (bought / 100).quantize(Decimal(1), rounding=ROUND_HALF_UP) * 100
    assert stock["used"]["purchasePrice"] != spec.bought[1], "not the fixed figure"
    assert stock["reserved"]["reservationState"] == "reserved", "and the run went on"
    assert len(_get(client, "/v1/inventory/stock-items?limit=50", gf)["items"]) == len(samples.STOCK_CARS)


def test_a_contract_a_run_left_unsigned_is_signed_by_the_next_run(seed, catalogue, db_session, client, monkeypatch):
    """Its car is reserved since the contract was created (KAN-1588), which does not mean signed."""

    real = seed_setup._Api.call

    def refuse_the_signing(self, step, method, path, **request):
        if step.startswith("Confirming the contract "):
            raise seed_setup._Refused(step, self.client.get("/v1/no-such-path"), "refused here")
        return real(self, step, method, path, **request)

    monkeypatch.setattr(seed_setup._Api, "call", refuse_the_signing)
    with pytest.raises(SystemExit):
        seed()
    _, gf = _manager(client, db_session)
    [left] = _get(client, "/v1/sales/contracts?limit=50", gf)["items"]
    assert (left["status"], _stock(client, gf)["reserved"]["reservationState"]) == ("pending", "reserved")

    monkeypatch.setattr(seed_setup._Api, "call", real)
    seed()

    [signed] = _get(client, "/v1/sales/contracts?limit=50", gf)["items"]
    assert (signed["id"], signed["status"]) == (left["id"], "confirmed")


def test_a_sale_goes_from_the_seeded_offer_to_rechnung_anfordern(seed, catalogue, db_session, client):
    """The exit criterion's sale, at the API: the seller takes Laura Muster's open offer to a contract,
    confirms it and asks for the invoice. Asking needs the car's purchase in Sales' replica, which comes
    with a delivery of events: the test Geschäftsführer delivers them on demand (KAN-962 PR-6), as the
    unattended run will; the seed never does."""

    seed()
    seller = _session(client, seed_test_betrieb.USERS[1].email, PASSWORDS["SELLER"])
    _, gf = _manager(client, db_session)
    laura = _sample_contact(client, gf, "laura")
    offer = _get(client, f"/v1/sales/offers?contactId={laura['id']}", seller)["items"][0]

    made = client.post("/v1/sales/contracts", json={"offerId": offer["id"]}, headers=seller)
    assert made.status_code == 201, made.text
    path = f"/v1/sales/contracts/{made.json()['id']}"
    confirmed = client.post(path + "/confirm", json={}, headers={**seller, "If-Match": str(made.json()["version"])})
    assert confirmed.status_code == 200, confirmed.text
    version = {**seller, "If-Match": str(confirmed.json()["version"])}
    early = client.post(path + "/request-invoice", headers=version)
    assert early.status_code == 409 and early.json()["error"]["details"]["reason"] == "vehicle_not_purchased"

    _deliver(client, gf)
    asked = client.post(path + "/request-invoice", headers=version)

    assert asked.status_code == 200, asked.text
    assert asked.json()["invoiceRequestedAt"] is not None


def test_a_row_the_seed_did_not_write_names_nobody_after_a_later_run(seed, db_session):
    """KAN-962 review (14.12.2026): a row with no actor that a migration adds to the Betrieb later
    (KAN-1006's number range for write-offs, say) is not the seed's, and no later run records it as
    the Geschäftsführer's. What the seed writes is handed to him in the run that writes it."""

    seed()
    dealership = _betrieb(db_session)
    manager = _user(db_session, "MANAGER")
    ranges = db_session.scalars(select(NumberRange).where(NumberRange.tenant_id == dealership.id)).all()
    assert ranges and {(r.created_by, r.updated_by) for r in ranges} == {(manager.id, manager.id)}
    staff = [_user_by_email(db_session, member.email) for member in seed_test_betrieb.STAFF]
    assert {user.created_by for user in staff} == {manager.id}
    added = ranges[0]
    added.created_by = added.updated_by = None  # as a migration writes a new one
    db_session.commit()

    seed()

    db_session.expire_all()
    assert (added.created_by, added.updated_by) == (None, None)


def _user_by_email(db_session, email: str) -> User:
    user = db_session.scalar(select(User).where(User.email == email))
    assert user is not None, email
    return user


def test_a_run_that_signs_in_seconds_before_midnight_signs_in_again_and_goes_through(seed, db_session, monkeypatch):
    """KAN-1642: a session ends at the next midnight in the platform zone, so a run that signed in
    just before it was answered 401 halfway and stopped (seen in the full run of 25.12.2026). The
    first session here ends a microsecond after it starts — midnight right after the sign-in; the
    set-up signs in again, once, and the run completes as on any other hour."""

    from app.platform.identity.services import auth_sessions

    real = auth_sessions.absolute_expiry  # the module's day-long one (_sessions_clear_of_midnight)
    ends = []

    def midnight_right_after_the_first_sign_in(now=None):
        if not ends:
            ends.append(now)
            return (now or auth_sessions.utcnow()) + dt.timedelta(microseconds=1)
        return real(now)

    monkeypatch.setattr(auth_sessions, "absolute_expiry", midnight_right_after_the_first_sign_in)

    seed()  # exits 1 if the set-up stops

    assert len(ends) == 1
    dealership = _betrieb(db_session)
    db_session.refresh(dealership)
    assert dealership.status == DealershipStatus.ACTIVE
    manager = _user(db_session, "MANAGER")
    sign_ins = db_session.scalar(
        select(func.count()).select_from(AuthEvent).where(
            AuthEvent.user_id == manager.id, AuthEvent.kind == AuthEventKind.LOGIN_SUCCEEDED
        )
    )
    assert sign_ins == 2
