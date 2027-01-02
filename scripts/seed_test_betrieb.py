"""The test Betrieb for Claude Code (KAN-962, ADR-310): «Claude Testgarage AG», a Betrieb of its
own, and three users who sign in with a password and no second factor, so a session with nobody
present can run the end-to-end flows on staging without Anto's sign-in.

Anto's rulings (2026-12-03, 2026-12-05): its own Betrieb, apart from «Demo Garage AG», so the
demonstration data stays clean; sign-in without a second factor for this Betrieb's users only; the
passwords are secrets of the Claude Code environment and of Render's `dms-staging`, never in the
repository (it is public for now); three users - a Geschäftsführer with the Betriebs-Admin flag
(also the service advisor), a seller without it, a technician for the phone screens.

Idempotent; render.yaml's startCommand runs it on every staging deploy beside the demo seed,
through `|| true`, and docker compose's may run it locally. What it does:

- refuses every `DMS_ENVIRONMENT` but staging and the local ones (development, test): nothing is
  written in production, ever;
- reads `DMS_TEST_BETRIEB_MANAGER_PASSWORD`, `…_SELLER_PASSWORD` and `…_TECHNICIAN_PASSWORD`, and
  checks all three against the platform password policy before anything is written: a missing one,
  or one the policy refuses, writes nothing and exits 1. A password the change itself refuses later
  (one reused, say) exits 1 naming its variable, and what the run wrote before it stays: the
  Betrieb, the users, and any password already set;
- creates the Betrieb as a system write (KAN-345) with its group, its first location and its number
  ranges (`create_dealership`), licenses every module, and keeps
  `dealership_auth_config.mfa_enforced` off - a deploy that finds it on switches it back, audited;
  the Betrieb starts trading only when its Geschäftsführer activates it, at the end of the set-up;
- creates the three users active, without an invitation, and sets each password from its variable
  through `identity.set_password` (the policy-checked path a user's own reset takes), reconciled on
  every run so a rotated secret takes effect at the next deploy. This widens FR-AU-10's one bootstrap
  exception (a seed sets a password) from the local demo account to these three users on staging
  (ADR-310); nobody else's password is ever set.

- accepts each current version of the legal texts (ToS, DPA) for the Betrieb as a system entry
  (KAN-962 D4, Anto, 2026-12-10): KAN-345's system path, so no person is named and no click is made
  in anybody's name; the audit entry has no actor and says why. A version published later is
  accepted by the next deploy (or the next reset, KAN-962 PR-7); until then its Geschäftsführer is
  prompted at sign-in, within the version's grace period (30 days).

- creates the rest of its staff (KAN-962 PR-3; Anto: a garage often has about ten people): seven
  more users through the same system path, left «invited» and never mailed (nobody reads these
  addresses) - they have no password and cannot sign in; they are there so the planner, the
  workshop and the lists look like a garage's;

- sets the Betrieb up (KAN-962 PR-3; `seed_test_betrieb_setup.py`, a sibling of this script) as its
  Geschäftsführer would in Dealer Administration, through the application's own API, in this
  process, signed in as him: what the setup checklist still
  misses (logo, VAT, bank account, number ranges, opening hours, the settings it names), three
  labour categories with a rate, two service packages, six people in the planner with their working
  hours, five workplaces. Each request is the screen's own: the same checks, audit rows and events,
  with the Geschäftsführer as their actor. It writes only what the checklist misses, and adds to
  each list (labour categories, service packages, people in the planner, workplaces) only while
  every entry in it is one the seed writes, so a run that stopped halfway is finished by the next;
  an entry of the Betrieb's own (added, or one of the seed's renamed) makes the list the Betrieb's,
  left as it is, and one switched off counts as there (one of the seed's removed from a list that
  holds only the seed's comes back: a removed entry cannot be told from one not yet written). It
  never changes what exists. Nexotec's starting sets (article groups, units, technician and
  workplace types) arrive, as for every Betrieb, with the next delivery of events:
  the seed delivers none, because a delivery delivers every Betrieb's events, not this one's
  (KAN-952); its Geschäftsführer delivers them on demand («Ereignisse zustellen»). The checklist
  asks for an article group before that, so while the Betrieb has none the Geschäftsführer adds one
  of its own («Fahrzeugpflege»). A request the application refuses stops the run (exit 1), naming
  the step; what was written before it stays.

- activates the Betrieb (KAN-962 PR-7) once the setup checklist is complete, through «Betrieb
  aktivieren» as its Geschäftsführer (FR-A-34): the application checks the checklist and the
  accepted legal texts, freezes the number ranges and records him as the one who activated it. A
  Betrieb already trading is left as it is.

- adds the sample records (KAN-962 PR-4), in the same signed-in session, once the Betrieb trades:
  contacts, customer cars with a plate and an owner, a trade-in valuation, stock cars with prices,
  an open offer and a confirmed contract, their cars matched to the catalogue the platform already
  holds. `seed_test_betrieb_samples.py`, a sibling of this script, holds them and says how each is
  written once.

- enters the test technician's last week of working time, with one correction (KAN-1876), while worktime knows
  none of the last two months: closed presences, never an open one;
- adds three absences (KAN-1873, KAN-1874), in the workshop, in one week to come: a technician's holidays,
  entered by the Geschäftsführer; two days the test technician asks for himself, signed in with his password,
  left open for whoever tries the approval; and two days of a third, entered after a job on the fleet
  customer's car was booked on him. Once the events are delivered the planner shows that job «Neu
  einplanen», and warns when it is dragged onto the first. The three get the department «Werkstatt» and the Geschäftsführer as
  superior where they have none. A person with an absence of any kind is left as they are.

- adds the location's own free day (KAN-1882), «Heiligabend», an afternoon every year, while the location has
  no closed day of its own.

The Betrieb is found by its UID, never by its name, and only when this seed created it (its create
audit row): a Betrieb that only shares the name is never touched. The rows it writes as system
writes are handed to its Geschäftsführer in the run that writes them, and only those.

The Betrieb holds no auto-i-dat (identAPI) connection - connections are per Betrieb (ADR-013) - so
nothing it does can call the identAPI until Anto has cleared automated calls with auto-i-dat and a
connection is configured for it.

It marks the Betrieb as Nexotec's own test one (`dealership.is_test_dealership`, KAN-962 PR-6, D2 =
A), on every run, audited when a run sets it: the mark lets its Geschäftsführer deliver the pending
events on demand on staging, as a platform admin may (`platform.public.on_demand_delivery`). This
seed is the mark's one writer (`tests/architecture/test_test_dealership_marker_has_one_writer.py`).

It resets the Betrieb when its Geschäftsführer asked for it (KAN-962 PR-7, D1 = A; `POST
/v1/platform/test-dealership/reset`, as a session with no person present does at the end of its run):
at the start of the next run the Betrieb is archived (`administration/services/dealership_reset.py`:
offboarded, its users deactivated and their addresses released, its name and its group's with
«(archiviert, Datum)», its UID released, nothing deleted, the mark kept), and the run makes a new one
from nothing, in a new group, with the same three sign-ins, as on a first run. Staff lists hide the
archived ones.

Signing in: `scripts/dev/staging-session`.
"""

import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import list_audit_events, record_audit_event
from app.core.auth import AccessRole
from app.core.config import get_settings
from app.core.errors import BadRequestError, ConflictError, UnprocessableEntityError
from app.core.i18n import SwissLanguage
from app.core.permissions import ModuleCode
from app.db import SessionLocal
from app.platform.administration.services import dealership_reset
from app.platform.identity.models.auth_event import AuthEventKind
from app.platform.identity.models.credential import Credential
from app.platform.identity.models.dealership_auth_config import DealershipAuthConfig
from app.platform.identity.models.user import User, UserRole, UserStatus
from app.platform.identity.schemas.user import UserCreate
from app.platform.identity.services import identity, legal_documents, password_hashing
from app.platform.identity.services import user as user_service
from app.platform.identity.services.password_policy import validate_new_password
from app.platform.organisation.models.dealership import (
    DealerGroup,
    Dealership,
    FranchiseType,
    Location,
)
from app.platform.organisation.models.dealership_settings import DealershipSettings
from app.platform.organisation.models.number_range import NumberRange
from app.platform.organisation.schemas.dealership import DealershipAddress, DealershipCreate
from app.platform.organisation.services import dealership as dealership_service
from app.platform.organisation.services import entitlement as entitlement_service
from app.platform.organisation.services.dealer_dealerships import dealer_dealerships_only

LEGAL_NAME = "Claude Testgarage AG"
# A valid Swiss UID (check digit 6) that names no real company: the register gives no UID 999.999.99x.
UID = "CHE-999.999.996"
AUDIT_REASON = "seed_test_betrieb"
# Why the system accepts the legal texts for this Betrieb (KAN-962 D4); stored on the acceptance.
LEGAL_ACCEPTANCE_REASON = "nexotec_test_betrieb_seed"
LOCAL_ENVIRONMENTS = frozenset({"development", "test"})
STAGING_ENVIRONMENT = "staging"
EMAIL_DOMAIN = "testgarage.nexotec-staging.example"  # .example: no mail can ever reach anybody

_ActorRow = DealerGroup | Dealership | User | DealershipSettings | Location | NumberRange


@dataclass(frozen=True)
class TestUser:
    key: str  # MANAGER, SELLER, TECHNICIAN: names the password variable
    email: str
    first_name: str
    last_name: str
    role: UserRole
    access_roles: tuple[AccessRole, ...]
    is_dealer_manager: bool

    @property
    def password_var(self) -> str:
        return f"DMS_TEST_BETRIEB_{self.key}_PASSWORD"


USERS = (
    # The Geschäftsführer runs the Betrieb (the Betriebs-Admin flag) and is its service advisor too
    # (Anto: in a garage of about ten people, the Geschäftsführer takes the cars in).
    TestUser(
        "MANAGER",
        "claude-geschaeftsfuehrer@" + EMAIL_DOMAIN,
        "Claude",
        "Geschäftsführer",
        UserRole.GM,
        (AccessRole.SALES, AccessRole.AFTERSALES, AccessRole.INVENTORY),
        True,
    ),
    TestUser(
        "SELLER",
        "claude-verkauf@" + EMAIL_DOMAIN,
        "Claude",
        "Verkauf",
        UserRole.SALES,
        (AccessRole.SALES, AccessRole.INVENTORY),
        False,
    ),
    TestUser(
        "TECHNICIAN",
        "claude-werkstatt@" + EMAIL_DOMAIN,
        "Claude",
        "Werkstatt",
        UserRole.TECHNICIAN,
        (AccessRole.TECHNICIAN,),
        False,
    ),
)


@dataclass(frozen=True)
class StaffMember:
    """One of the seven people beside the three test users (KAN-962 PR-3): invited, never mailed, no
    password. `in_planner`: a technician the planner books."""

    first_name: str
    last_name: str
    role: UserRole
    access_roles: tuple[AccessRole, ...]
    in_planner: bool

    @property
    def email(self) -> str:
        return f"{self.first_name.lower()}.{self.last_name.lower()}@{EMAIL_DOMAIN}"


STAFF = (
    StaffMember("Marco", "Brunner", UserRole.TECHNICIAN, (AccessRole.TECHNICIAN,), True),  # the workshop's head
    StaffMember("Luca", "Meier", UserRole.TECHNICIAN, (AccessRole.TECHNICIAN,), True),
    StaffMember("Nina", "Frei", UserRole.TECHNICIAN, (AccessRole.TECHNICIAN,), True),
    StaffMember("Reto", "Huber", UserRole.TECHNICIAN, (AccessRole.TECHNICIAN,), True),  # diagnosis
    StaffMember("Jan", "Steiner", UserRole.TECHNICIAN, (AccessRole.TECHNICIAN,), True),  # apprentice
    StaffMember("Sara", "Baumann", UserRole.PARTS, (AccessRole.PARTS,), False),
    StaffMember("Elena", "Rossi", UserRole.FINANCE_MANAGER, (AccessRole.FINANCE,), False),
)
# What the set-up writes in the Betrieb's name (seed_test_betrieb_setup.Business).
VAT_NUMBER = UID + " MWST"


def _environment() -> str:
    return get_settings().environment


def _passwords() -> dict[str, str] | str:
    """Each user's password from the environment, policy-checked before anything is written; a
    string is the refusal to print (it never contains a password)."""
    found: dict[str, str] = {}
    for user in USERS:
        password = os.environ.get(user.password_var) or ""
        if not password:
            return f"{user.password_var} is not set; nothing was written (KAN-962: all three passwords, or none)."
        try:
            validate_new_password(
                password,
                dealership_names=(LEGAL_NAME,),
                first_name=user.first_name,
                last_name=user.last_name,
                email=user.email,
            )
        except UnprocessableEntityError as exc:
            return f"{user.password_var} fails the password policy: {exc.message}; nothing was written."
        found[user.key] = password
    return found


def _ensure_dealership(db: Session) -> tuple[Dealership, bool] | str:
    """The test Betrieb, found by its UID (unique, unlike a legal name another Betrieb may carry) and
    only when this seed created it; a string refuses (KAN-962 D4: what the seed does in the test
    Betrieb's name - the second factor off, the legal texts accepted - it never does for another)."""
    # A dealer Betrieb only (KAN-221): the platform tenant is never this one.
    dealership = db.scalar(select(Dealership).where(Dealership.uid == UID, dealer_dealerships_only()))
    if dealership is not None:
        if not _seed_created(db, dealership):
            return f"The business holding the test business's UID {UID} was not created by this seed; nothing written."
        if dealership_reset.open_reset(db, dealership.id) is None:
            return dealership, False
        refusal = _archive(db, dealership)
        if refusal:
            return refusal
    dealership = dealership_service.create_dealership(
        db,
        data=DealershipCreate(
            legal_name=LEGAL_NAME,
            franchise_type=FranchiseType.INDEPENDENT,
            address=DealershipAddress(
                street="Teststrasse", house_number="1", postal_code="3011", locality="Bern", canton="BE"
            ),
            phone="+41310000000",
            uid=UID,
        ),
        actor_id=None,
        system_reason=AUDIT_REASON,
    )
    print(f"Created the test business '{LEGAL_NAME}' (id={dealership.id}).")
    return dealership, True


def _archive(db: Session, dealership: Dealership) -> str | None:
    """The reset its Geschäftsführer asked for (KAN-962 PR-7, D1 = A): the Betrieb archived - its users
    deactivated and their addresses released, renamed with the date, its UID released, nothing
    deleted - as a system write (KAN-345), before the run makes the new one. None when done; else why
    not, and nothing of the archive is written."""
    try:
        dealership_reset.archive_test_dealership(db, dealership=dealership, system_reason=AUDIT_REASON)
    except ConflictError as exc:
        db.rollback()
        return f"The test business was not reset: {exc.message}"
    db.commit()
    print(
        f"Reset the test business on its manager's request: archived as '{dealership.legal_name}' with its users "
        "deactivated, nothing deleted; a new one follows."
    )
    return None


def _mark_as_test(db: Session, dealership: Dealership) -> None:
    """The mark that makes this Betrieb Nexotec's own test one (KAN-962 PR-6, D2 = A): its manager
    may then deliver events on demand, never in production. Set on every run, so a Betrieb found
    unmarked (created before the mark, or cleared by hand) is marked again, audited. Only a Betrieb
    `_ensure_dealership` accepted reaches here: one this seed created. No version bump: the mark is
    in no schema, so no screen holds it."""
    if dealership.is_test_dealership:
        return
    record_audit_event(
        db,
        entity_type="dealership",
        entity_id=dealership.id,
        tenant_id=dealership.id,
        action="test_dealership_marked",
        actor_id=None,
        before={"is_test_dealership": False},
        after={"is_test_dealership": True},
        reason=AUDIT_REASON,
    )
    dealership.is_test_dealership = True
    db.commit()
    print("Marked the test business as Nexotec's own test business (its manager may deliver events on demand).")


def _keep_mfa_off(db: Session, dealership: Dealership) -> None:
    """The test Betrieb's users sign in without a second factor (Anto, 2026-12-03): kept off on every
    run, audited when a run switches it back."""
    config = db.scalar(select(DealershipAuthConfig).where(DealershipAuthConfig.dealership_id == dealership.id))
    if config is None:
        db.add(DealershipAuthConfig(dealership_id=dealership.id, mfa_enforced=False))
        db.commit()
        print("Created the test business's auth config with MFA not enforced.")
        return
    if not config.mfa_enforced:
        return
    record_audit_event(
        db,
        entity_type="dealership",
        entity_id=dealership.id,
        tenant_id=dealership.id,
        action="auth_config_set",
        actor_id=None,
        before={"mfa_enforced": True},
        after={"mfa_enforced": False},
        reason=AUDIT_REASON,
    )
    config.mfa_enforced = False
    config.updated_by = None
    config.version += 1
    db.commit()
    print("Switched MFA enforcement off for the test business again (it was on).")


def _ensure_user(db: Session, dealership: Dealership, spec: TestUser | StaffMember) -> tuple[User, bool] | str:
    """The user, and whether this run created them; a string refuses (an address another Betrieb's
    user holds is never taken over). A test user is made active; a staff member stays invited."""
    existing = identity.find_user_by_email(db, spec.email)
    if existing is not None:
        if existing.tenant_id != dealership.id:
            return f"{spec.email} belongs to a user of another business; nothing was changed for them."
        return existing, False
    user = user_service.create_user(
        db,
        dealership_id=dealership.id,
        data=UserCreate(
            first_name=spec.first_name,
            last_name=spec.last_name,
            email=spec.email,
            role=spec.role,
            access_roles=list(spec.access_roles),
            is_dealer_manager=isinstance(spec, TestUser) and spec.is_dealer_manager,
        ),
        actor_id=None,
        actor_roles=frozenset({AccessRole.PLATFORM_ADMIN}),
        system_reason=AUDIT_REASON,
    )
    if isinstance(spec, StaffMember):
        # No invitation either (the route mails one; the service does not): nobody reads this
        # address, and a staff member here never signs in. Invited is what they are.
        db.commit()
        db.refresh(user)
        print(f"Created the staff member {spec.email}, invited and not mailed (id={user.id}).")
        return user, True
    # No invitation: nobody reads this address. The seed activates the user in the invitation's
    # place, on the row, as the local demo account's seed does (FR-AU-10's bootstrap exception,
    # ADR-310), audited like the status change the acceptance would have made.
    record_audit_event(
        db,
        entity_type="user",
        entity_id=user.id,
        tenant_id=user.tenant_id,
        action="update",
        actor_id=None,
        before={"status": user.status.value},
        after={"status": UserStatus.ACTIVE.value},
        reason=AUDIT_REASON,
    )
    user.status = UserStatus.ACTIVE
    user.updated_by = None
    user.version += 1
    db.commit()
    db.refresh(user)
    print(f"Created the test user {spec.email} (id={user.id}).")
    return user, True


def _reconcile_password(db: Session, user: User, password: str) -> str | None:
    """The variable is the source of truth: a rotated secret takes effect on the next run. None when
    done; else why not (never the password)."""
    credential = db.scalar(select(Credential).where(Credential.user_id == user.id))
    if credential is not None and password_hashing.verify_password(credential.password_hash, password):
        return None
    try:
        identity.set_password(
            db, user=user, password=password, actor_id=user.id, ip_address="", event=AuthEventKind.PASSWORD_SET
        )
    except (BadRequestError, UnprocessableEntityError) as exc:  # reused; the Betrieb's name added since
        db.rollback()
        return exc.message
    db.commit()
    print(f"Set {user.email}'s password from its variable.")
    return None


def _seed_created(db: Session, dealership: Dealership) -> bool:
    """Whether this seed created the Betrieb as a system write (KAN-345): its create audit row names
    no actor and gives this seed as the reason. Only such a Betrieb is the seed's to act on."""
    return any(
        event.action == "create" and event.actor_id is None and event.reason == AUDIT_REASON
        for event in list_audit_events(db, entity_type="dealership", entity_id=dealership.id, tenant_id=dealership.id)
    )


def _created_with(db: Session, dealership: Dealership) -> list[_ActorRow]:
    """The rows `create_dealership` writes with a new Betrieb: its group, the Betrieb, its settings,
    its first location and its number ranges. Read in the run that created it, before anything else
    can add a row of these kinds."""
    group = db.get(DealerGroup, dealership.dealer_group_id)
    assert group is not None, "create_dealership always creates or names a dealer group"
    rows: list[_ActorRow] = [group, dealership]
    rows += db.scalars(select(DealershipSettings).where(DealershipSettings.dealership_id == dealership.id)).all()
    rows += db.scalars(select(Location).where(Location.tenant_id == dealership.id)).all()
    rows += db.scalars(select(NumberRange).where(NumberRange.tenant_id == dealership.id)).all()
    return rows


def _hand_over(db: Session, manager: User, rows: Sequence[_ActorRow]) -> None:
    """The Geschäftsführer as the actor of rows this run wrote as system writes (KAN-318, KAN-345),
    handed over in the run that wrote them, as soon as he exists. Only those: a null on any other row
    names nobody on purpose and stays - a row a migration adds to the Betrieb later (KAN-1006's
    number range for write-offs, say) is not the seed's, and neither is a row a run that stopped
    before handing over left behind (a system write, which is what it was)."""
    for row in rows:
        for column in ("created_by", "updated_by"):
            if getattr(row, column) is None:
                setattr(row, column, manager.id)
    db.commit()


def _license(db: Session, dealership: Dealership, manager: User) -> None:
    """Every module licensed, as the platform licenses a new Betrieb. It starts trading later, when its
    Geschäftsführer activates it at the end of the set-up (KAN-962 PR-7): never on the row."""
    if not entitlement_service.list_active_modules(db, dealership.id):
        entitlement_service.set_entitlements(db, dealership=dealership, modules=set(ModuleCode), actor_id=manager.id)
        print("Licensed the test business for every module.")
    db.commit()


def _accept_legal_texts(db: Session, dealership: Dealership) -> str | None:
    """Each current version of the ToS and the DPA the Betrieb has not accepted, accepted by the
    system (KAN-962 D4), in German. None when done; else why not."""
    state = legal_documents.acceptance_state(db, dealership)
    for current in state.due:
        document = current.in_language(SwissLanguage.DE)
        try:
            legal_documents.accept_legal_document(
                db,
                dealership=dealership,
                document=document,
                actor_id=None,
                ip_address=None,
                user_agent=None,
                system_reason=LEGAL_ACCEPTANCE_REASON,
            )
        except ConflictError as exc:
            db.rollback()
            return f"The legal texts were not accepted: {exc.message}"
        db.commit()
        print(
            f"Accepted {current.document_type.value.upper()} version {current.version} for the test business "
            "as a system entry (KAN-962 D4)."
        )
    return None


def _set_up(
    db: Session, dealership: Dealership, passwords: dict[str, str], technicians: list[User], seller: User
) -> str | None:
    """The set-up and the sample records (KAN-962 PR-3, PR-4), in `seed_test_betrieb_setup.py`: None
    when they are done, else why not."""
    try:
        # A sibling of this script, found as `python scripts/seed_test_betrieb.py` finds it; imported
        # here, not with this module, so that only the set-up stops should it fail to load.
        import seed_test_betrieb_setup as setup
    except ImportError as failure:
        return f"The set-up could not be loaded: {failure}; the users and the legal texts are kept."
    business = setup.Business(dealership.id, LEGAL_NAME, VAT_NUMBER, EMAIL_DOMAIN, USERS[0].email)
    return setup.set_up(
        db,
        business,
        passwords["MANAGER"],
        technicians,
        seller,
        technician_password=passwords["TECHNICIAN"],
        session_factory=SessionLocal,
    )


def main() -> None:
    environment = _environment()
    if environment not in LOCAL_ENVIRONMENTS and environment != STAGING_ENVIRONMENT:
        print(
            f"DMS_ENVIRONMENT={environment}: the test business exists on staging and local environments only; "
            "nothing written."
        )
        sys.exit(1)
    passwords = _passwords()
    if isinstance(passwords, str):
        print(passwords)
        sys.exit(1)
    db = SessionLocal()
    try:
        found = _ensure_dealership(db)
        if isinstance(found, str):
            print(found)
            sys.exit(1)
        dealership, created = found
        _mark_as_test(db, dealership)
        _keep_mfa_off(db, dealership)
        users: dict[str, User] = {}
        for spec in USERS:  # the Geschäftsführer first: what this run writes is handed to him
            outcome = _ensure_user(db, dealership, spec)
            if isinstance(outcome, str):
                print(outcome)
                sys.exit(1)
            users[spec.key], was_created = outcome
            if spec.key == "MANAGER" and created:
                _hand_over(db, users["MANAGER"], _created_with(db, dealership))
            if was_created:
                _hand_over(db, users["MANAGER"], [users[spec.key]])
            refusal = _reconcile_password(db, users[spec.key], passwords[spec.key])
            if refusal:
                print(f"{spec.password_var} was not applied: {refusal}")
                sys.exit(1)
        technicians = [users["TECHNICIAN"]]
        for member in STAFF:
            outcome = _ensure_user(db, dealership, member)
            if isinstance(outcome, str):
                print(outcome)
                sys.exit(1)
            staff_user, was_created = outcome
            if was_created:
                _hand_over(db, users["MANAGER"], [staff_user])
            # One the Betrieb has since deactivated is left out of the planner, as it would be.
            if member.in_planner and staff_user.status in (UserStatus.INVITED, UserStatus.ACTIVE):
                technicians.append(staff_user)
        _license(db, dealership, users["MANAGER"])
        refusal = _accept_legal_texts(db, dealership)
        if refusal:
            print(refusal)
            sys.exit(1)
        refusal = _set_up(db, dealership, passwords, technicians, users["SELLER"])
        if refusal:
            print(refusal)
            sys.exit(1)
        print("The test business is ready: sign in with scripts/dev/staging-session.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
