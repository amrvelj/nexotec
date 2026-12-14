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
  ranges (`create_dealership`), licenses every module, sets it trading, and keeps
  `dealership_auth_config.mfa_enforced` off - a deploy that finds it on switches it back, audited;
- creates the three users active, without an invitation, and sets each password from its variable
  through `identity.set_password` (the policy-checked path a user's own reset takes), reconciled on
  every run so a rotated secret takes effect at the next deploy. This widens FR-AU-10's one bootstrap
  exception (a seed sets a password) from the local demo account to these three users on staging
  (ADR-310); nobody else's password is ever set.

- accepts each current version of the legal texts (ToS, DPA) for the Betrieb as a system entry
  (KAN-962 D4, Anto, 2026-12-10): KAN-345's system path, so no person is named and no click is made
  in anybody's name; the audit entry has no actor and says why. A version published later is
  accepted by the next deploy (or the next reset, KAN-962 PR-5); until then its Geschäftsführer is
  prompted at sign-in, within the version's grace period (30 days).

- creates the rest of its staff (KAN-962 PR-3; Anto: a garage often has about ten people): seven
  more users through the same system path, left «invited» and never mailed (nobody reads these
  addresses) - they have no password and cannot sign in; they are there so the planner, the
  workshop and the lists look like a garage's;

- sets the Betrieb up (KAN-962 PR-3) as its Geschäftsführer would in Dealer Administration, through
  the application's own API, in this process, signed in as him: what the setup checklist still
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
  (KAN-952). A request the application refuses stops the run (exit 1), naming the step; what was
  written before it stays.

- adds the sample records (KAN-962 PR-4), in the same signed-in session, once the setup checklist is
  complete but for the starting sets: four contacts (Laura Muster and Marc Exemple, who writes in
  French; the fleet customer Beispiel Logistik AG; the importer Muster Import AG, a supplier), three
  customer cars with a plate and an owner, Marc Exemple's car valued by hand for a part-exchange, and
  four stock cars with prices - one ordered and not yet bought (pipeline), a demonstration car and a
  used car bought from the importer, and a new car bought and reserved for Beispiel Logistik AG by a
  confirmed contract - and Laura Muster's open offer for the used car, owned by the seller. The cars
  are matched to passenger cars of the catalogue the platform already holds (Anto, 2026-12-14): its
  variant master data, global under auto-i-dat's written permission and readable by every Betrieb
  with or without a contract (ADR-013, ADR-075), stored by other Betriebe's lookups; this Betrieb
  looks no car up and uses no licensed detail (options, colours, images), and the seed names none
  of the catalogue's cars in what it prints. Where the catalogue holds none (a local database), the
  cars are named by hand. Each record is found by its key (a contact's e-mail
  address, a car's VIN, an offer's or a contract's customer and car) and written once: what the
  Betrieb has since done with it stands; a step the seed left half done is finished. Nothing is sold:
  the invoice that takes a car out of stock comes with a delivery of events, which the seed never
  makes.

The Betrieb is found by its UID, never by its name, and only when this seed created it (its create
audit row): a Betrieb that only shares the name is never touched. The rows it writes as system
writes are handed to its Geschäftsführer in the run that writes them, and only those.

The Betrieb holds no auto-i-dat (identAPI) connection - connections are per Betrieb (ADR-013) - so
nothing it does can call the identAPI until Anto has cleared automated calls with auto-i-dat and a
connection is configured for it.

Not here yet (KAN-962 PR-5): the reset, and drain on demand by its Geschäftsführer. Signing in:
`scripts/dev/staging-session`.
"""

import contextlib
import datetime as dt
import logging
import os
import sys
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.audit import list_audit_events, record_audit_event
from app.core.auth import AccessRole
from app.core.config import get_settings
from app.core.errors import BadRequestError, ConflictError, UnprocessableEntityError
from app.core.i18n import SwissLanguage
from app.core.permissions import ModuleCode
from app.core.relative_dates import today_in_session_zone
from app.db import SessionLocal, get_db, get_session_factory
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
    DealershipStatus,
    FranchiseType,
    Location,
)
from app.platform.organisation.models.dealership_settings import DealershipSettings
from app.platform.organisation.models.number_range import NumberRange
from app.platform.organisation.schemas.dealership import DealershipAddress, DealershipCreate
from app.platform.organisation.services import dealership as dealership_service
from app.platform.organisation.services import entitlement as entitlement_service
from app.platform.organisation.services.dealer_dealerships import dealer_dealerships_only
from app.vehicle.models.catalogue import Brand, ModelGroup, ModelVariant

if TYPE_CHECKING:
    import httpx
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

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

# The set-up (KAN-962 PR-3): what the Geschäftsführer enters in Dealer Administration.
VAT_RATE = "8.1"
VAT_NUMBER = UID + " MWST"
BUSINESS_EMAIL = "info@" + EMAIL_DOMAIN
# The Swiss IBAN standard's example account (the tests use it too): valid, and nobody's.
BANK_ACCOUNT = {
    "accountHolder": LEGAL_NAME,
    "bankName": "Testbank AG",
    "iban": "CH9300762011623852957",
    "qrReferenceType": "non",
    "isDefault": True,
}
LOGO_SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" width="600" height="160" viewBox="0 0 600 160">'
    b'<rect width="600" height="160" rx="16" fill="#1F4E79"/>'
    b'<text x="300" y="100" font-family="Helvetica, Arial, sans-serif" font-size="56" font-weight="700" '
    b'fill="#FFFFFF" text-anchor="middle">Claude Testgarage</text></svg>'
)
# Monday to Friday with a lunch break, Saturday morning; weekday 1 is Monday.
OPENING_HOURS = [
    {"weekday": day, "opensAt": "07:30", "closesAt": "12:00", "secondOpensAt": "13:15", "secondClosesAt": "18:00"}
    for day in range(1, 6)
] + [{"weekday": 6, "opensAt": "08:00", "closesAt": "12:00"}]
WORKING_HOURS = [
    {"weekday": day, "startsAt": "07:30", "endsAt": "12:00", "secondStartsAt": "13:15", "secondEndsAt": "17:30"}
    for day in range(1, 6)
]
# The settings the setup checklist names, in the order they are written (the slot is a multiple of the grid).
SETTING_VALUES: dict[str, dict[str, str]] = {
    "labour_rates.rates_entered": {"choice": "net"},
    "parts.prices_entered": {"choice": "net"},
    "planning.grid_minutes": {"number": "15"},
    "planning.slot_minutes": {"number": "30"},
}
# Checklist items Nexotec's starting sets complete, with the next delivery of events.
STARTING_SET_ITEMS = frozenset({"parts_article_groups"})
LABOUR_RATES = (("Mechanik", "165.00"), ("Diagnose und Elektrik", "185.00"), ("Carrosserie", "155.00"))
# Each labour position names its category by name; time in hours.
SERVICE_PACKAGES: tuple[dict[str, Any], ...] = (
    {
        "name": "Service 15'000 km",
        "positions": [
            {"kind": "labour", "text": "Service nach Herstellervorgabe", "category": "Mechanik", "time": "1.5"},
            {
                "kind": "labour",
                "text": "Bremsen, Reifen und Licht prüfen",
                "category": "Mechanik",
                "time": "0.5",
                "checkNeeded": True,
            },
            {"kind": "text", "text": "Motoröl und Filter nach Herstellervorgabe"},
        ],
    },
    {
        "name": "Bremsbeläge vorne ersetzen",
        "positions": [
            {
                "kind": "labour",
                "text": "Bremsbeläge und Bremsscheiben vorne ersetzen",
                "category": "Mechanik",
                "time": "1.0",
                "checkNeeded": True,
            },
        ],
    },
)
WORKPLACES = ("Hebebühne 1", "Hebebühne 2", "Hebebühne 3", "Diagnoseplatz", "Waschplatz")

# The sample records (KAN-962 PR-4). Invented people and companies at an address under .example (no
# mail reaches anybody) and no telephone number (one could be somebody's). Each record is known by a
# key of its own: a contact by its e-mail address, a car by its VIN (invented: «NXT…», a car no
# manufacturer built), an offer and a contract by their customer and car.
SAMPLE_DOMAIN = "kunden.nexotec-staging.example"


def _address(street: str, number: str, postal_code: str, locality: str, canton: str) -> dict[str, Any]:
    return {
        "addressType": "domicile",
        "isPrimary": True,
        "addressStreet": street,
        "addressHouseNumber": number,
        "addressPostalCode": postal_code,
        "addressLocality": locality,
        "addressCanton": canton,
        "addressCountry": "CH",
    }


@dataclass(frozen=True)
class SampleContact:
    key: str
    email: str
    body: dict[str, Any]  # what «Neuer Kontakt» sends, but the e-mail address


SAMPLE_CONTACTS = (
    SampleContact(
        "laura",
        "laura.muster@" + SAMPLE_DOMAIN,
        {
            "contactType": "individual",
            "salutation": "frau",
            "firstName": "Laura",
            "lastName": "Muster",
            "language": "de",
            "lifecycleStatus": "active",
            "addresses": [_address("Musterweg", "5", "3012", "Bern", "BE")],
        },
    ),
    SampleContact(
        "marc",
        "marc.exemple@" + SAMPLE_DOMAIN,
        {
            "contactType": "individual",
            "salutation": "herr",
            "firstName": "Marc",
            "lastName": "Exemple",
            "language": "fr",  # writes in French: the correspondence language is not the user's
            "lifecycleStatus": "active",
            "addresses": [_address("Avenue de l'Exemple", "12", "1003", "Lausanne", "VD")],
        },
    ),
    SampleContact(
        "fleet",
        "flotte@beispiel-logistik." + SAMPLE_DOMAIN,
        {
            "contactType": "business",
            "companyName": "Beispiel Logistik AG",
            "legalForm": "ag",
            "language": "de",
            "lifecycleStatus": "active",
            "addresses": [_address("Industriestrasse", "12", "8005", "Zürich", "ZH")],
        },
    ),
    SampleContact(
        "importer",  # the supplier the stock cars are bought from; no customer
        "verkauf@muster-import." + SAMPLE_DOMAIN,
        {
            "contactType": "business",
            "companyName": "Muster Import AG",
            "legalForm": "ag",
            "language": "de",
            "vatRegistered": True,
            "roles": ["supplier"],
            "addresses": [_address("Importweg", "1", "5000", "Aarau", "AG")],
        },
    ),
)


@dataclass(frozen=True)
class TypedCar:
    """A car named by hand, as a Betrieb without a catalogue names it: used only where the catalogue
    holds no passenger car (a local database). The five codes are the reference lists'."""

    make: str
    model: str
    variant: str
    fuel_type: str
    body_style: str
    drivetrain: str
    transmission: str

    def configuration(self) -> dict[str, Any]:
        return {
            "source": "manual",
            "matchMethod": "manual",
            "brandDisplayName": self.make,
            "modelGroupName": self.model,
            "variantName": self.variant,
            "vehicleKind": "passenger_car",
            "fuelType": self.fuel_type,
            "bodyStyle": self.body_style,
            "drivetrain": self.drivetrain,
            "transmission": self.transmission,
        }


@dataclass(frozen=True)
class CustomerCar:
    owner: str  # SampleContact.key
    vin: str
    plate: str
    canton: str
    registered: dt.date  # the first registration; moved into the catalogue car's model years if outside
    by_hand: TypedCar


CUSTOMER_CARS = (
    CustomerCar(
        "laura",
        "NXTKAN962C0000001",
        "962101",
        "BE",
        dt.date(2019, 4, 12),
        TypedCar("Volkswagen", "Golf", "1.5 TSI Comfortline", "petrol", "hatchback", "fwd", "manual"),
    ),
    CustomerCar(
        "marc",
        "NXTKAN962C0000002",
        "962102",
        "VD",
        dt.date(2020, 6, 1),
        TypedCar("Toyota", "Yaris", "1.5 Hybrid", "hybrid", "hatchback", "fwd", "cvt"),
    ),
    CustomerCar(
        "fleet",
        "NXTKAN962C0000003",
        "962103",
        "ZH",
        dt.date(2021, 9, 1),
        TypedCar("Škoda", "Octavia", "Combi 2.0 TDI 4x4", "diesel", "estate", "awd", "automatic"),
    ),
)
# Marc Exemple offers his car in part-exchange: valued by hand (no auto-i-dat quote), valid 30 days.
TRADE_IN = {"vin": "NXTKAN962C0000002", "mileageKm": 61200, "finalOffer": "11800.00", "validForDays": 30}


@dataclass(frozen=True)
class StockCar:
    key: str
    condition: str  # new, used, demo
    mode: str  # build (a new car, ordered), record (a car that exists)
    vin: str
    registered: dt.date | None
    odometer_km: int | None
    list_price: str
    price: str
    bought: tuple[int, str] | None  # bought this many days before the run that adds it, for this price
    by_hand: TypedCar


STOCK_CARS = (
    # Ordered from the importer, its VIN announced, not yet bought: in the pipeline.
    StockCar(
        "ordered",
        "new",
        "build",
        "NXTKAN962S0000001",
        None,
        None,
        "52900.00",
        "49900.00",
        None,
        TypedCar("Škoda", "Enyaq", "85", "electric", "suv", "rwd", "automatic"),
    ),
    StockCar(
        "demo",
        "demo",
        "record",
        "NXTKAN962S0000002",
        dt.date(2025, 3, 14),
        4800,
        "41900.00",
        "37900.00",
        (70, "33500.00"),
        TypedCar("Volkswagen", "Tiguan", "1.5 eTSI Life", "hybrid", "suv", "fwd", "automatic"),
    ),
    # Laura Muster's open offer is for this one.
    StockCar(
        "used",
        "used",
        "record",
        "NXTKAN962S0000003",
        dt.date(2022, 3, 15),
        38500,
        "24900.00",
        "23900.00",
        (24, "18900.00"),
        TypedCar("Volkswagen", "Golf", "1.5 TSI Life", "petrol", "hatchback", "fwd", "automatic"),
    ),
    # Sold to Beispiel Logistik AG by a confirmed contract: reserved for it.
    StockCar(
        "reserved",
        "new",
        "build",
        "NXTKAN962S0000004",
        None,
        None,
        "46900.00",
        "44900.00",
        (39, "39800.00"),
        TypedCar("Škoda", "Kodiaq", "2.0 TDI 4x4", "diesel", "suv", "awd", "automatic"),
    ),
)
OPEN_OFFER = ("laura", "used")  # (customer, stock car): an offer sent, open
SIGNED_CONTRACT = ("fleet", "reserved")  # (customer, stock car): a contract confirmed, the car reserved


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
        return dealership, False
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


def _finish(db: Session, dealership: Dealership, manager: User) -> None:
    """Every module licensed and the Betrieb trading."""
    if not entitlement_service.list_active_modules(db, dealership.id):
        entitlement_service.set_entitlements(db, dealership=dealership, modules=set(ModuleCode), actor_id=manager.id)
        print("Licensed the test business for every module.")
    if dealership.status == DealershipStatus.PENDING_ONBOARDING:
        dealership.status = DealershipStatus.ACTIVE
        db.flush()
        print("Set the test business active (trading).")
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


class _Refused(Exception):
    """A set-up request the application refused: the step and the application's own message (or
    the seed's, where the answer is not a refusal the seed can act on)."""

    def __init__(self, step: str, response: "httpx.Response", message: str | None = None) -> None:
        if message is None:
            try:
                message = response.json()["error"]["message"]
            except (ValueError, KeyError, TypeError):
                message = response.text[:200]
        super().__init__(f"{step}: {response.status_code} {message}")


class _Api:
    """The Geschäftsführer's requests to the application, as its screens make them. A status other
    than the expected one is a refusal (`_Refused`)."""

    def __init__(self, client: "TestClient", dealership_id: object) -> None:
        self.client = client
        self.betrieb = f"/v1/dealerships/{dealership_id}"

    def call(self, step: str, method: str, path: str, *, ok: int = 200, **request: Any) -> Any:
        response = self.client.request(method, path, **request)
        if response.status_code != ok:
            raise _Refused(step, response)
        return response.json()

    def get(self, step: str, path: str) -> Any:
        return self.call(step, "GET", self.betrieb + path)


def _load_application() -> "tuple[type[TestClient], FastAPI]":
    """The test client and the application, imported here, not with the module: should either fail
    to load, only the set-up stops (`_set_up` says why), and the users, their passwords and the
    legal texts before it are still kept on every deploy."""

    from fastapi.testclient import TestClient

    from app.main import app as application

    return TestClient, application


# The set-up's two dependency overrides are these module-level functions, never closures made per
# run: FastAPI keeps every dependency callable it has seen in `lru_cache`s keyed by the callable,
# also after the override is gone, so a closure would keep its run's session factory and engine
# alive for the rest of the process (KAN-1140, the same fault in the tests' `client` fixture). The
# run's factory sits in `_SET_UP_SESSION_FACTORY` only while the set-up signs in and writes.
_SET_UP_SESSION_FACTORY: list[sessionmaker[Session]] = []


def _set_up_session_factory() -> sessionmaker[Session]:
    return _SET_UP_SESSION_FACTORY[-1]


def _set_up_db() -> Iterator[Session]:
    db = _set_up_session_factory()()
    try:
        yield db
    finally:
        db.close()


@contextlib.contextmanager
def _signed_in_as_manager(
    test_client: "type[TestClient]", application: "FastAPI", password: str
) -> "Iterator[TestClient]":
    """The application in this process, its database the seed's (`SessionLocal`), signed in as the
    Geschäftsführer with his password - the sign-in a person makes, with no second factor (this
    Betrieb's users have none) - and signed out again at the end. The request log is kept quiet:
    the seed says what it did."""

    # Not `with TestClient(...)`: that would start the application's own background runners.
    client = test_client(application, base_url="https://testserver")
    saved = dict(application.dependency_overrides)
    _SET_UP_SESSION_FACTORY.append(SessionLocal)
    application.dependency_overrides[get_db] = _set_up_db
    application.dependency_overrides[get_session_factory] = _set_up_session_factory
    quiet = [logging.getLogger(name) for name in ("app.http", "httpx")]
    levels = [logger.level for logger in quiet]
    for logger in quiet:
        logger.setLevel(logging.WARNING)
    try:
        response = client.post("/v1/auth/login", json={"email": USERS[0].email, "password": password})
        if response.status_code == 200 and response.json().get("mfaRequired"):
            # Enforcement is off for this Betrieb, but a factor someone enrolled for him is still asked.
            raise _Refused(
                "Signing in as the Geschäftsführer",
                response,
                "he has a second factor enrolled, and the set-up signs in with his password alone",
            )
        if response.status_code != 200 or not response.json().get("session"):
            raise _Refused("Signing in as the Geschäftsführer", response)
        yield client
    finally:
        try:
            client.post("/v1/auth/logout")
        finally:  # a sign-out that raises still leaves the application as the set-up found it
            client.close()
            for logger, level in zip(quiet, levels, strict=True):
                logger.setLevel(level)
            application.dependency_overrides.clear()
            application.dependency_overrides.update(saved)
            _SET_UP_SESSION_FACTORY.pop()


def _business(api: _Api, missing: set[str]) -> None:
    """The checklist's logo, VAT, bank account, number ranges and opening hours, where missing."""
    if "branding" in missing:
        branding = api.get("Reading the branding", "/branding")
        api.call(
            "Uploading the logo",
            "PUT",
            api.betrieb + "/branding/assets/primary",
            content=LOGO_SVG,
            headers={"Content-Type": "image/svg+xml", "If-Match": str(branding["version"])},
        )
        print("Uploaded the test business's logo.")
    if "vat_and_rounding" in missing:
        # Only what is missing: a Betrieb that never set its VAT gets a garage's (liable, the rate, the
        # number); one that set some of it keeps what it set.
        details = api.get("Reading the business details", "")
        change: dict[str, Any] = {}
        if details.get("vatRate") is None:
            change["vatRate"] = VAT_RATE
            if not details.get("vatLiable") and not (details.get("vatNumber") or "").strip():
                change["vatLiable"] = True
        if (details.get("vatLiable") or change.get("vatLiable")) and not (details.get("vatNumber") or "").strip():
            change["vatNumber"] = VAT_NUMBER
        if change.keys() & {"vatLiable", "vatNumber"}:
            change["confirmation"] = True  # the screen asks for it before a VAT detail changes
        if not details.get("email"):
            change["email"] = BUSINESS_EMAIL
        if change:
            api.call("Setting VAT", "PATCH", api.betrieb, json=change, headers={"If-Match": str(details["version"])})
            print(f"Set the business details that were missing: {', '.join(k for k in change if k != 'confirmation')}.")
        settings = api.get("Reading the business settings", "/settings")
        if settings.get("cashRounding") is None:
            api.call(
                "Setting the cash rounding",
                "PATCH",
                api.betrieb + "/settings",
                json={"cashRounding": "0.05"},
                headers={"If-Match": str(settings["version"])},
            )
            print("Set the cash rounding to 0.05.")
    if "bank_account" in missing:
        api.call("Adding the bank account", "POST", api.betrieb + "/bank-accounts", ok=201, json=BANK_ACCOUNT)
        print("Added the bank account.")
    if "number_ranges" in missing:
        api.call("Confirming the number ranges", "POST", api.betrieb + "/number-range-confirmations", ok=201)
        print("Confirmed the number ranges.")
    if "location_opening_hours" in missing:
        location = api.get("Reading the locations", "/locations")["items"][0]
        api.call(
            "Setting the opening hours",
            "PUT",
            f"{api.betrieb}/locations/{location['id']}/opening-hours",
            json={"perDepartment": False, "hours": OPENING_HOURS},
            headers={"If-Match": str(location["version"])},
        )
        print("Set the opening hours.")


def _settings(api: _Api, missing: set[str]) -> None:
    """Each setting the checklist names and misses, with its value from SETTING_VALUES."""
    for key, value in SETTING_VALUES.items():
        if key not in missing:
            continue
        area = api.get(f"Reading the settings of {key}", f"/setting-areas/{key.split('.')[0]}")
        slot = next(item["dealership"] for item in area["settings"] if item["declaration"]["key"] == key)
        api.call(
            f"Setting {key}",
            "PUT",
            f"{api.betrieb}/setting-values/{key}",
            json={"value": value},
            headers={"If-Match": str(slot["version"])},
        )
        print(f"Set {key}.")


# Each list below is the seed's while every entry in it is one the seed writes: the seed then adds
# what is missing, so a run that stopped halfway is finished by the next. An entry of the Betrieb's
# own (one it added, or one of the seed's it renamed) makes the list the Betrieb's: left as it is.


def _labour_rates(api: _Api, location_id: str) -> dict[str, str]:
    """The labour categories, each with a rate from today; the categories' ids by name."""
    listed = api.get("Reading the labour rates", "/labour-rate-categories")
    categories = {category["name"]: category for category in listed["items"]}
    ids = {name: category["id"] for name, category in categories.items()}
    if not categories.keys() <= {name for name, _ in LABOUR_RATES}:
        return ids
    for name, amount in LABOUR_RATES:
        category = categories.get(name)
        if category is None:
            category = api.call(
                f"Adding the labour category {name}",
                "POST",
                api.betrieb + "/labour-rate-categories",
                ok=201,
                json={"name": name},
            )
            ids[name] = category["id"]
        if not category["rates"]:
            api.call(
                f"Adding the rate of {name}",
                "POST",
                f"{api.betrieb}/labour-rate-categories/{category['id']}/rates",
                ok=201,
                json={"amount": amount, "entered": "net", "locationId": location_id, "validFrom": listed["today"]},
            )
            print(f"Set the labour rate {name}: CHF {amount} an hour, without VAT.")
    return ids


def _service_packages(api: _Api, category_ids: dict[str, str]) -> None:
    """The service packages, with the labour categories they name."""
    names = {p["name"] for p in api.get("Reading the service packages", "/aftersales/service-packages")["items"]}
    if not names <= {package["name"] for package in SERVICE_PACKAGES}:
        return
    for package in SERVICE_PACKAGES:
        if package["name"] in names:
            continue
        named = {position["category"] for position in package["positions"] if "category" in position}
        if not named <= category_ids.keys():
            print(
                f"Service package «{package['name']}» not added: the business has no labour category {', '.join(sorted(named))}."
            )
            continue
        positions = []
        for position in package["positions"]:
            written = {key: value for key, value in position.items() if key != "category"}
            if "category" in position:
                written |= {"labourCategoryId": category_ids[position["category"]], "timeUnit": "hours"}
            positions.append(written)
        api.call(
            f"Adding the service package {package['name']}",
            "POST",
            api.betrieb + "/aftersales/service-packages",
            ok=201,
            json={"name": package["name"], "positions": positions},
        )
        print(f"Added the service package «{package['name']}».")


def _planner(api: _Api, location_id: str, technicians: list[User]) -> None:
    """The technicians as people in the planner, each with working hours, and the workplaces."""
    # Inactive ones too: one the Betrieb switched off is still its entry, and the application keeps
    # its name and its person taken, so adding it again would be refused.
    resources = api.get("Reading the planner", "/planning/resources?includeInactive=true")["items"]
    people = {resource["userId"]: resource for resource in resources if resource["kind"] == "person"}
    if people.keys() <= {str(user.id) for user in technicians}:
        for user in technicians:
            person = people.get(str(user.id))
            if person is None:
                person = api.call(
                    f"Adding {user.email} to the planner",
                    "POST",
                    api.betrieb + "/planning/resources",
                    ok=201,
                    json={"kind": "person", "userId": str(user.id), "locationId": location_id},
                )
                print(f"Added {user.first_name} {user.last_name} to the planner.")
            if not person["workingHours"]:
                api.call(
                    f"Setting the working hours of {user.email}",
                    "PUT",
                    f"{api.betrieb}/planning/resources/{person['id']}/working-hours",
                    json={"days": WORKING_HOURS},
                    headers={"If-Match": str(person["version"])},
                )
                print(f"Set {user.first_name} {user.last_name}'s working hours.")
    places = {resource["name"] for resource in resources if resource["kind"] == "workplace"}
    if places <= set(WORKPLACES):
        for name in WORKPLACES:
            if name not in places:
                api.call(
                    f"Adding the workplace {name}",
                    "POST",
                    api.betrieb + "/planning/resources",
                    ok=201,
                    json={"kind": "workplace", "name": name, "locationId": location_id},
                )
                print(f"Added the workplace {name}.")


# --- the sample records (KAN-962 PR-4) ---------------------------------------------------------
# Written once each, through the screens' own requests, as the Geschäftsführer: a record found by its
# key is the seed's, in whatever state the Betrieb has since put it, and is never written again. Only
# a step the seed itself left half done is finished (a stock car added but not yet bought, an offer
# not yet sent, a contract not yet confirmed); nothing is undone or redone.


@dataclass(frozen=True)
class _CatalogueCar:
    """A passenger car of the catalogue the platform holds (its id and model years). Never printed:
    the catalogue's rows are what auto-i-dat delivered to other Betriebe's lookups (ADR-112)."""

    id: str
    year_from: int | None
    year_to: int | None


def _catalogue_cars(db: Session) -> list[_CatalogueCar]:
    """The passenger cars the sample cars are matched to (Anto, 2026-12-14: the catalogue staging
    already holds, no lookup of its own): the first car of each model group, the brands taken in
    turn, in name order, so a run picks the cars the last one picked. Empty where the catalogue holds
    none (a local database): the cars are then named by hand."""
    rows = db.execute(
        select(ModelVariant.id, ModelVariant.model_year_from, ModelVariant.model_year_to, Brand.id, ModelGroup.id)
        .join(ModelGroup, ModelVariant.model_group_id == ModelGroup.id)
        .join(Brand, ModelGroup.brand_id == Brand.id)
        .where(ModelVariant.vehicle_kind == "passenger_car")
        .order_by(Brand.display_name, Brand.id, ModelGroup.name, ModelGroup.id, ModelVariant.name, ModelVariant.id)
    ).all()
    by_brand: dict[object, list[_CatalogueCar]] = {}
    seen_groups: set[object] = set()
    for variant_id, year_from, year_to, brand_id, group_id in rows:
        if group_id not in seen_groups:
            seen_groups.add(group_id)
            by_brand.setdefault(brand_id, []).append(_CatalogueCar(str(variant_id), year_from, year_to))
    turns = list(by_brand.values())
    return [brand[i] for i in range(max(map(len, turns), default=0)) for brand in turns if i < len(brand)]


def _registered(preferred: dt.date, car: _CatalogueCar | None) -> dt.date:
    """The first registration, moved into the catalogue car's model years when it lies outside them."""
    year = preferred.year
    if car is not None and car.year_from is not None:
        year = max(year, car.year_from)
    if car is not None and car.year_to is not None:
        year = min(year, car.year_to)
    return preferred.replace(year=min(year, today_in_session_zone()[0].year))


def _configuration(car: _CatalogueCar | None, by_hand: TypedCar, mode: str, **observed: Any) -> dict[str, Any]:
    """A configuration body as the configurator sends it: the catalogue car, chosen from the catalogue,
    or the car named by hand."""
    if car is not None:
        chosen: dict[str, Any] = {"source": "provider", "matchMethod": "catalogue_browse", "catalogueVariantId": car.id}
    else:
        chosen = by_hand.configuration()
    return {**chosen, "mode": mode, **{key: value for key, value in observed.items() if value is not None}}


def _one(items: list[dict[str, Any]], **match: Any) -> dict[str, Any] | None:
    return next((item for item in items if all(item.get(key) == value for key, value in match.items())), None)


def _sample_contacts(api: _Api) -> dict[str, dict[str, Any]]:
    """Each sample contact, found by its e-mail address or added; by key."""
    contacts: dict[str, dict[str, Any]] = {}
    for sample in SAMPLE_CONTACTS:
        found = _one(
            api.call(f"Searching for {sample.email}", "GET", "/v1/contacts", params={"q": sample.email})["items"],
            email=sample.email,
        )
        if found is None:
            found = api.call(
                f"Adding the contact {sample.email}",
                "POST",
                "/v1/contacts",
                ok=201,
                json={
                    **sample.body,
                    "emails": [{"emailAddress": sample.email, "emailType": "work", "isPrimary": True}],
                },
            )
            print(f"Added the sample contact {found['contactNumber']}.")
        contacts[sample.key] = found
    return contacts


def _customer_cars(
    api: _Api, contacts: dict[str, dict[str, Any]], catalogue: list[_CatalogueCar | None]
) -> dict[str, dict[str, Any]]:
    """Each customer car, by its VIN: the record (matched to a catalogue car where there is one), its
    plate, its owner. By VIN."""
    cars: dict[str, dict[str, Any]] = {}
    for spec, car in zip(CUSTOMER_CARS, catalogue, strict=True):
        owner = contacts[spec.owner]
        registered = _registered(spec.registered, car)
        body: dict[str, Any] = {"vin": spec.vin, "firstRegistrationDate": registered.isoformat()}
        if car is not None:
            body["catalogueVariantId"] = car.id
        answer = api.call(f"Adding the car {spec.vin}", "POST", "/v1/vehicle-mdm", json=body)
        vehicle = answer["vehicle"]
        if answer["created"]:
            named = "matched to the catalogue" if vehicle["catalogueVariantId"] else "the catalogue holds no car"
            print(f"Added the customer car {vehicle['vehicleNumber']} ({named}).")
        plates = api.call(f"Reading the plates of {spec.vin}", "GET", f"/v1/vehicle-mdm/{vehicle['id']}/plates")
        if not any(plate["validTo"] is None for plate in plates):
            plate = api.call(
                f"Adding the plate of {spec.vin}",
                "POST",
                f"/v1/vehicle-mdm/{vehicle['id']}/plates",
                ok=201,
                json={"plate": spec.plate, "canton": spec.canton, "validFrom": registered.isoformat()},
            )
            print(f"Gave {vehicle['vehicleNumber']} the plate {plate['plate']}.")
        owned = api.call(f"Reading the cars of {owner['contactNumber']}", "GET", f"/v1/contacts/{owner['id']}/vehicles")
        if _one(owned["items"], vehicleId=vehicle["id"]) is None:
            api.call(
                f"Naming the owner of {spec.vin}",
                "POST",
                f"/v1/contacts/{owner['id']}/vehicles",
                ok=201,
                json={
                    "vehicleId": vehicle["id"],
                    "role": "owner",
                    "effectiveFrom": f"{registered.isoformat()}T00:00:00Z",
                },
            )
            print(f"Recorded {owner['contactNumber']} as the owner of {vehicle['vehicleNumber']}.")
        cars[spec.vin] = vehicle
    return cars


def _trade_in(api: _Api, contacts: dict[str, dict[str, Any]], cars: dict[str, dict[str, Any]]) -> None:
    """Marc Exemple's car valued for a part-exchange: its record configuration, as identifying it
    makes one, and the valuation by hand."""
    spec = next(car for car in CUSTOMER_CARS if car.vin == TRADE_IN["vin"])
    vehicle, owner = cars[spec.vin], contacts[spec.owner]
    valuations = api.call("Searching for the trade-in valuation", "GET", "/v1/valuations", params={"q": spec.vin})
    if _one(valuations["items"], vehicleVin=spec.vin) is not None:
        return
    response = api.client.get(f"/v1/vehicle-mdm/{vehicle['id']}/configuration")
    if response.status_code == 200:
        configuration = response.json()
    elif response.status_code == 404:
        catalogue_car = (
            _CatalogueCar(vehicle["catalogueVariantId"], None, None) if vehicle["catalogueVariantId"] else None
        )
        configuration = api.call(
            f"Recording the configuration of {spec.vin}",
            "POST",
            "/v1/configurations",
            ok=201,
            json=_configuration(
                catalogue_car,
                spec.by_hand,
                "record",
                vin=spec.vin,
                firstRegistrationDate=vehicle["firstRegistrationDate"],
                mileageKm=TRADE_IN["mileageKm"],
                licencePlate=f"{spec.canton} {spec.plate}",
            ),
        )
    else:
        raise _Refused(f"Reading the configuration of {spec.vin}", response)
    valuation = api.call(
        f"Valuing {spec.vin}",
        "POST",
        "/v1/valuations",
        ok=201,
        json={
            "configurationId": configuration["id"],
            "contactId": owner["id"],
            "mileage": TRADE_IN["mileageKm"],
            "finalOffer": TRADE_IN["finalOffer"],
            "validForDays": TRADE_IN["validForDays"],
        },
    )
    print(f"Added the trade-in valuation {valuation['valuationNumber']} of {vehicle['vehicleNumber']}.")


def _stock_cars(
    api: _Api, supplier: dict[str, Any], location_id: str, catalogue: list[_CatalogueCar | None]
) -> dict[str, dict[str, Any]]:
    """Each stock car, by its VIN: its configuration, the car in stock with its prices, and its
    purchase from the importer where it is bought. By key."""
    stock: dict[str, dict[str, Any]] = {}
    for spec, car in zip(STOCK_CARS, catalogue, strict=True):
        found = api.call(
            f"Searching for the stock car {spec.vin}", "GET", "/v1/inventory/stock-items", params={"q": spec.vin}
        )
        item = _one(found["items"], vin=spec.vin)
        registered = _registered(spec.registered, car) if spec.registered else None
        if item is None:
            configuration = api.call(
                f"Configuring the stock car {spec.vin}",
                "POST",
                "/v1/configurations",
                ok=201,
                json=_configuration(
                    car,
                    spec.by_hand,
                    spec.mode,
                    vin=spec.vin if spec.mode == "record" else None,
                    firstRegistrationDate=registered.isoformat() if registered else None,
                    mileageKm=spec.odometer_km,
                ),
            )
            item = api.call(
                f"Adding the stock car {spec.vin}",
                "POST",
                "/v1/inventory/stock-items",
                ok=201,
                json={
                    "configurationId": configuration["id"],
                    "condition": spec.condition,
                    "locationId": location_id,
                    "vin": spec.vin,
                    "odometerKm": spec.odometer_km,
                    "firstRegistrationDate": registered.isoformat() if registered else None,
                    "listPrice": spec.list_price,
                    "effectivePrice": spec.price,
                },
            )
            print(f"Added the stock car {item['stockNumber']} ({spec.condition}).")
        if spec.bought is not None and item["lifecycleStatus"] == "pipeline":
            days, price = spec.bought
            item = api.call(
                f"Booking the purchase of {spec.vin}",
                "POST",
                f"/v1/inventory/stock-items/{item['id']}/purchase",
                json={
                    "supplierContactId": supplier["id"],
                    "supplierIsVatRegistered": True,
                    "purchasePrice": price,
                    "purchaseDate": (today_in_session_zone()[0] - dt.timedelta(days=days)).isoformat(),
                },
                headers={"If-Match": str(item["version"])},
            )
            print(f"Booked the purchase of {item['stockNumber']} from {supplier['contactNumber']}.")
        stock[spec.key] = item
    return stock


def _open_offer(api: _Api, customer: dict[str, Any], car: dict[str, Any], seller: User) -> dict[str, Any] | None:
    """The customer's offer for the stock car, owned by the seller and sent (open); the one found as it
    stands, unless the seed left it a draft. None when the Betrieb cancelled it."""
    found = api.call(
        "Searching for the sample offer",
        "GET",
        "/v1/sales/offers",
        params={"contactId": customer["id"], "stockItemId": car["id"]},
    )["items"]
    offer = _one(found, status="open") or _one(found, status="draft") or (found[0] if found else None)
    if offer is None:
        offer = api.call("Starting the sample offer", "POST", "/v1/sales/offers", ok=201)
        offer = api.call(
            "Filling in the sample offer",
            "PATCH",
            f"/v1/sales/offers/{offer['id']}",
            json={
                "contactId": customer["id"],
                "vehicleSource": "stock",
                "stockItemId": car["id"],
                "ownerUserId": str(seller.id),
            },
            headers={"If-Match": str(offer["version"])},
        )
    if offer["status"] == "draft":
        offer = api.call(
            f"Sending the offer {offer['offerNumber']}",
            "POST",
            f"/v1/sales/offers/{offer['id']}/finalize",
            json={},
            headers={"If-Match": str(offer["version"])},
        )
        print(f"Added the open offer {offer['offerNumber']} for {customer['contactNumber']} on {car['stockNumber']}.")
    return offer if offer["status"] == "open" else None


def _signed_contract(api: _Api, customer: dict[str, Any], car: dict[str, Any], seller: User) -> None:
    """The customer's contract for the stock car, confirmed, so the car is reserved for it."""
    if car["reservationState"] == "reserved":
        return
    contracts = api.call(
        "Searching for the sample contract",
        "GET",
        "/v1/sales/contracts",
        params={"contactId": customer["id"], "stockItemId": car["id"]},
    )["items"]
    if _one(contracts, status="confirmed") or _one(contracts, status="invoiced"):
        return
    contract = _one(contracts, status="pending")
    if contract is None and contracts:
        return  # every contract for it cancelled: the Betrieb's doing, left as it is
    if contract is None:
        offer = _open_offer(api, customer, car, seller)
        if offer is None:
            return
        contract = api.call(
            f"Making the contract of {offer['offerNumber']}",
            "POST",
            "/v1/sales/contracts",
            ok=201,
            json={"offerId": offer["id"]},
        )
    if contract["status"] == "pending":
        contract = api.call(
            f"Confirming the contract {contract['contractNumber']}",
            "POST",
            f"/v1/sales/contracts/{contract['id']}/confirm",
            json={},
            headers={"If-Match": str(contract["version"])},
        )
        print(
            f"Confirmed the contract {contract['contractNumber']} for {customer['contactNumber']}: "
            f"{car['stockNumber']} is reserved."
        )


def _sample_records(api: _Api, location_id: str, seller: User, catalogue: list[_CatalogueCar]) -> None:
    """The sample records: contacts, customer cars, a trade-in valuation, stock cars, an open offer and
    a confirmed contract (KAN-962 PR-4)."""
    if not catalogue:
        print("The catalogue holds no passenger car: the sample cars are named by hand.")
    needed = len(CUSTOMER_CARS) + len(STOCK_CARS)
    picked: list[_CatalogueCar | None] = [catalogue[i % len(catalogue)] if catalogue else None for i in range(needed)]
    contacts = _sample_contacts(api)
    cars = _customer_cars(api, contacts, picked[: len(CUSTOMER_CARS)])
    _trade_in(api, contacts, cars)
    stock = _stock_cars(api, contacts["importer"], location_id, picked[len(CUSTOMER_CARS) :])
    _open_offer(api, contacts[OPEN_OFFER[0]], stock[OPEN_OFFER[1]], seller)
    _signed_contract(api, contacts[SIGNED_CONTRACT[0]], stock[SIGNED_CONTRACT[1]], seller)


def _set_up(
    dealership: Dealership, password: str, technicians: list[User], seller: User, catalogue: list[_CatalogueCar]
) -> str | None:
    """The set-up, through the application as the Geschäftsführer (KAN-962 PR-3), then the sample
    records (PR-4). None when the setup checklist is complete but for what the starting sets bring and
    the sample records are there; else why not."""
    try:
        test_client, application = _load_application()
    except ImportError as failure:
        return f"The set-up could not load the application: {failure}; the users and the legal texts are kept."
    step = "The set-up"
    try:
        with _signed_in_as_manager(test_client, application, password) as client:
            api = _Api(client, dealership.id)
            missing = {
                item["code"]
                for item in api.get("Reading the setup checklist", "/setup-checklist")["items"]
                if not item["complete"]
            }
            _business(api, missing)
            _settings(api, missing)
            location_id = api.get("Reading the locations", "/locations")["items"][0]["id"]
            _service_packages(api, _labour_rates(api, location_id))
            _planner(api, location_id, technicians)
            still = {
                item["code"]
                for item in api.get("Reading the setup checklist", "/setup-checklist")["items"]
                if not item["complete"]
            }
            if still - STARTING_SET_ITEMS:
                return (
                    "After the set-up the setup checklist still misses "
                    f"{', '.join(sorted(still - STARTING_SET_ITEMS))}: an item this seed writes nothing for, or a "
                    "list the business made its own without it. The sample records wait for it."
                )
            if still:
                print(
                    f"Waiting for Nexotec's starting sets ({', '.join(sorted(still))}): they arrive with the next "
                    "delivery of events."
                )
            step = "The sample records"
            _sample_records(api, location_id, seller, catalogue)
    except _Refused as refusal:
        return f"{step} stopped at {refusal}; what it wrote before stays, and the next run goes on from there."
    return None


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
        _finish(db, dealership, users["MANAGER"])
        refusal = _accept_legal_texts(db, dealership)
        if refusal:
            print(refusal)
            sys.exit(1)
        refusal = _set_up(dealership, passwords["MANAGER"], technicians, users["SELLER"], _catalogue_cars(db))
        if refusal:
            print(refusal)
            sys.exit(1)
        print("The test business is ready: sign in with scripts/dev/staging-session.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
