"""The test Betrieb's set-up (KAN-962 PR-3, ADR-310 as amended): what its Geschäftsführer enters in
Dealer Administration, through the application's own API, in the seed's process, signed in as him,
then the sample records (PR-4, `seed_test_betrieb_samples.py`) and three absences (KAN-1873, KAN-1874), one of
them asked for by the technician, signed in himself, and one entered after a job was booked on the person.

A sibling of `seed_test_betrieb.py`, which imports it at the start of the set-up, so a failure to
load it stops only the set-up: the Betrieb, its users, their passwords and the legal texts are kept
on every deploy. It knows nothing of how the Betrieb was made: the seed hands it the Betrieb
(`Business`), the Geschäftsführer's password, the people for the planner and the seller.

What it writes and why each list is the seed's while it holds only the seed's entries: the seed's
docstring, and ADR-310's amendment of 2026-12-10.
"""

import contextlib
import datetime as dt
import hashlib
import json
import logging
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy.orm import Session, sessionmaker

from app.core.relative_dates import session_zone, today_in_session_zone
from app.db import get_db, get_session_factory
from app.platform.identity.models.user import User, UserStatus

if TYPE_CHECKING:
    import httpx
    from fastapi import FastAPI
    from fastapi.testclient import TestClient


@dataclass(frozen=True)
class Business:
    """The test Betrieb as the seed made it: what the set-up writes in its name."""

    id: object
    legal_name: str
    vat_number: str
    email_domain: str
    manager_email: str


# The set-up (KAN-962 PR-3): what the Geschäftsführer enters in Dealer Administration.
VAT_RATE = "8.1"
# The Swiss IBAN standard's example account (the tests use it too): valid, and nobody's. Its holder
# is the Betrieb (`Business.legal_name`).
BANK_ACCOUNT = {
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
# The technicians' first working pattern (ADR-522): before every sample record.
WORKING_HOURS_FROM = "2026-01-01"
FIXED_BREAK = {
    "name": "Znüni", "startsAt": "09:00", "endsAt": "09:20", "weekdays": [1, 2, 3, 4, 5], "locationId": None,
    "countsAsWorkingTime": False,
}
FULL_TIME = {"name": "Vollzeit", "stamps": True, "twoWeeks": False, "isFullTime": True, "days": WORKING_HOURS}
# The Betrieb's own free day (KAN-1882), from this year on. Berchtoldstag is a public holiday of its canton.
FREE_DAY = {
    "kind": "extra_free_day", "reason": "Heiligabend", "dayPart": "afternoon", "everyYear": True,
}
FREE_DAY_ON = (12, 24)
# Where the people with a sample absence work.
WORKSHOP = "Werkstatt"
# How far ahead the sample absences lie at least: still to come while a session tries things out.
ABSENCE_WEEKS_AHEAD = 3
# The job booked on somebody whose absence is entered after it (KAN-1874), and where it is done.
BOOKED_JOB, BOOKED_WORKPLACE = "Klimaanlage prüfen", "Hebebühne 3"
# The test technician's last week as it was stamped (KAN-1876), Monday to Friday: from, to, from, to.
STAMPED_WEEK = (
    ("07:28", "12:02", "13:14", "17:31"),
    ("07:31", "12:00", "13:12", "17:42"),
    ("07:24", "11:58", "13:15", "17:28"),
    ("07:29", "12:05", "13:20", "17:35"),
    ("07:30", "12:00", "13:15", "17:08"),
)
STAMPED_REASON = "Beispielwoche, von Hand eingetragen"
# The first of these days ends half an hour later than it was entered: a correction to look at.
CORRECTED_END, CORRECTED_REASON = "18:01", "Kundenfahrzeug noch fertiggestellt"
# As many days back as worktime answers in one read: a week there is enough of a sample.
STAMPS_LOOKED_FOR_DAYS = 61
# The settings the setup checklist names, in the order they are written (the slot is a multiple of the grid).
SETTING_VALUES: dict[str, dict[str, str]] = {
    "labour_rates.rates_entered": {"choice": "net"},
    "parts.prices_entered": {"choice": "net"},
    "planning.grid_minutes": {"number": "15"},
    "planning.slot_minutes": {"number": "30"},
}
# The checklist's article-group item (Parts', KAN-963), and the group of the Betrieb's own that
# completes it (KAN-962 PR-7). Nexotec's starting set of article groups arrives only with a delivery
# of events, which the seed never makes (a delivery delivers every Betrieb's events, KAN-952); an
# article group is on the checklist, and the checklist must be complete before the Betrieb is
# activated. So the Geschäftsführer adds a group of his own, as a garage does in «Artikelgruppen»: a
# name the starting set does not hold, not made the default, so when the starting set arrives with
# the first delivery «Ersatzteile» becomes the default (ruling 219: a default that only happened
# gives way).
ARTICLE_GROUPS_ITEM = "parts_article_groups"
OWN_ARTICLE_GROUP: dict[str, Any] = {
    "name": "Fahrzeugpflege",
    "nameTranslations": {"fr": "Soin du véhicule", "it": "Cura del veicolo", "en": "Vehicle care"},
}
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
    than the expected one is a refusal (`_Refused`).

    KAN-1642: a session ends at the next midnight in the platform zone (`auth_sessions.absolute_expiry`),
    so a run that signed in shortly before it is answered 401 halfway. The SPA then sends the person
    to sign in again; the set-up does the same, once per request (`sign_in`), and repeats the request:
    the refused one never reached its route (the session guard answers first). A second 401 is a refusal."""

    def __init__(
        self, client: "TestClient", dealership_id: object, sign_in: Callable[[], None] | None = None
    ) -> None:
        self.client = client
        self.betrieb = f"/v1/dealerships/{dealership_id}"
        self._sign_in = sign_in

    def _send(self, method: str, path: str, **request: Any) -> "httpx.Response":
        response = self.client.request(method, path, **request)
        if response.status_code == 401 and self._sign_in is not None:
            self._sign_in()
            response = self.client.request(method, path, **request)
        return response

    def call(self, step: str, method: str, path: str, *, ok: int = 200, once: str | None = None, **request: Any) -> Any:
        """`once` names a write that is sent with an `Idempotency-Key`, as the screens send one: the
        name and the request's body, so the same request within a day gets the first answer again."""
        if once is not None:
            body = json.dumps(request.get("json"), sort_keys=True, separators=(",", ":"))
            digest = hashlib.sha256(f"{path}\n{body}".encode()).hexdigest()[:16]
            request["headers"] = {**request.get("headers", {}), "Idempotency-Key": f"seed-test-betrieb:{once}:{digest}"}
        response = self._send(method, path, **request)
        if response.status_code != ok:
            raise _Refused(step, response)
        return response.json()

    def find(self, step: str, path: str) -> Any | None:
        """A read whose 404 means that there is none: None."""
        response = self._send("GET", path)
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise _Refused(step, response)
        return response.json()

    def get(self, step: str, path: str) -> Any:
        return self.call(step, "GET", self.betrieb + path)


def _load_application() -> "tuple[type[TestClient], FastAPI]":
    """The test client and the application, imported here, not with the module: should either fail
    to load, only the set-up stops (`set_up` says why), and the users, their passwords and the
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


def _sign_in(client: "TestClient", email: str, password: str, who: str) -> None:
    """A sign-in with the password alone: the session cookie lands on `client`."""

    response = client.post("/v1/auth/login", json={"email": email, "password": password})
    if response.status_code == 200 and response.json().get("mfaRequired"):
        # Enforcement is off for this Betrieb, but a factor someone enrolled for him is still asked.
        raise _Refused(
            f"Signing in as the {who}",
            response,
            "he has a second factor enrolled, and the set-up signs in with his password alone",
        )
    if response.status_code != 200 or not response.json().get("session"):
        raise _Refused(f"Signing in as the {who}", response)


@contextlib.contextmanager
def _signed_in(
    test_client: "type[TestClient]",
    application: "FastAPI",
    session_factory: sessionmaker[Session],
    email: str,
    password: str,
    who: str,
) -> "Iterator[TestClient]":
    """The application in this process, its database the seed's (`session_factory`), signed in as `who`
    with his password - the sign-in a person makes, with no second factor (this
    Betrieb's users have none) - and signed out again at the end. The request log is kept quiet:
    the seed says what it did."""

    # Not `with TestClient(...)`: that would start the application's own background runners.
    client = test_client(application, base_url="https://testserver")
    saved = dict(application.dependency_overrides)
    _SET_UP_SESSION_FACTORY.append(session_factory)
    application.dependency_overrides[get_db] = _set_up_db
    application.dependency_overrides[get_session_factory] = _set_up_session_factory
    quiet = [logging.getLogger(name) for name in ("app.http", "httpx")]
    levels = [logger.level for logger in quiet]
    for logger in quiet:
        logger.setLevel(logging.WARNING)
    try:
        _sign_in(client, email, password, who)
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


def _business(api: _Api, business: Business, missing: set[str]) -> None:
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
            change["vatNumber"] = business.vat_number
        if change.keys() & {"vatLiable", "vatNumber"}:
            change["confirmation"] = True  # the screen asks for it before a VAT detail changes
        if not details.get("email"):
            change["email"] = f"info@{business.email_domain}"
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
        api.call(
            "Adding the bank account",
            "POST",
            api.betrieb + "/bank-accounts",
            ok=201,
            json={**BANK_ACCOUNT, "accountHolder": business.legal_name},
        )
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


def _free_day(api: _Api, location_id: str) -> None:
    """The location's own yearly free day, while it has no closed day of its own."""
    path = f"/locations/{location_id}/closures"
    if api.get("Reading the free days", path)["items"]:
        return
    day = dt.date(today_in_session_zone()[0].year, *FREE_DAY_ON).isoformat()
    api.call(
        "Adding the free day", "POST", api.betrieb + path, ok=201, json={**FREE_DAY, "startsOn": day, "endsOn": day}
    )
    print(f"Added the free day «{FREE_DAY['reason']}», every year.")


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


def _working_time(api: _Api) -> str | None:
    """The fixed break and the full week, each while the Betrieb has none. The id of the full week, for
    the technicians' patterns; None when the Betrieb made its own list without it."""
    if not api.get("Reading the fixed breaks", "/worktime/breaks")["items"]:
        api.call("Adding the fixed break", "POST", api.betrieb + "/worktime/breaks", ok=201, json=FIXED_BREAK)
        print(f"Added the fixed break «{FIXED_BREAK['name']}».")
    templates = api.get("Reading the working time templates", "/worktime/templates")["items"]
    if not templates:
        templates = [
            api.call("Adding the full week", "POST", api.betrieb + "/worktime/templates", ok=201, json=FULL_TIME)
        ]
        print(f"Added the working time template «{FULL_TIME['name']}».")
    return next((template["id"] for template in templates if template["name"] == FULL_TIME["name"]), None)


def _working_hours(api: _Api, user: User, template_id: str | None) -> None:
    """A technician's first working pattern. Asked of worktime, which owns it: the planner shows it only
    after a delivery of events."""
    patterns = f"/worktime/people/{user.id}/patterns"
    version = api.get(f"Reading the working hours of {user.email}", patterns)["version"]
    if version:
        return
    api.call(
        f"Setting the working hours of {user.email}",
        "POST",
        api.betrieb + patterns,
        ok=201,
        json={
            "validFrom": WORKING_HOURS_FROM, "stamps": True, "twoWeeks": False, "templateId": template_id,
            "days": WORKING_HOURS,
        },
        headers={"If-Match": str(version)},
    )
    print(f"Set {user.first_name} {user.last_name}'s working hours.")


def _planner(api: _Api, location_id: str, technicians: list[User]) -> None:
    """The technicians as people in the planner, each with working hours, and the workplaces."""
    full_time = _working_time(api)
    # Inactive ones too: one the Betrieb switched off is still its entry, and the application keeps
    # its name and its person taken, so adding it again would be refused.
    resources = api.get("Reading the planner", "/planning/resources?includeInactive=true")["items"]
    people = {resource["userId"]: resource for resource in resources if resource["kind"] == "person"}
    if people.keys() <= {str(user.id) for user in technicians}:
        for user in technicians:
            if str(user.id) not in people:
                api.call(
                    f"Adding {user.email} to the planner",
                    "POST",
                    api.betrieb + "/planning/resources",
                    ok=201,
                    json={"kind": "person", "userId": str(user.id), "locationId": location_id},
                )
                print(f"Added {user.first_name} {user.last_name} to the planner.")
            _working_hours(api, user, full_time)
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


def _in_the_workshop(api: _Api, user: User, superior_id: str) -> None:
    """The user's department and superior, each while it is empty: who else of the workshop is away, and to
    whom a request goes."""
    path = f"/users/{user.id}"
    stored = api.get(f"Reading {user.email}", path)
    wanted = {"department": WORKSHOP, "lineManagerUserId": superior_id}
    change = {field: value for field, value in wanted.items() if stored[field] is None}
    if change:
        api.call(
            f"Setting the department and the superior of {user.email}",
            "PATCH",
            api.betrieb + path,
            json=change,
            headers={"If-Match": str(stored["version"])},
        )


def _booked_job(api: _Api, user: User, day: dt.date, car: tuple[str, str]) -> bool:
    """A job on a customer's car, booked on `user` and a lift from 09:00 to 11:00 of `day`. An order a run cut off
    here is taken up by the next. False when the planner no longer has the person or the lift."""
    resources = api.get("Reading the planner", "/planning/resources")["items"]
    person = next((r["id"] for r in resources if r["kind"] == "person" and r["userId"] == str(user.id)), None)
    lift = next((r["id"] for r in resources if r["kind"] == "workplace" and r["name"] == BOOKED_WORKPLACE), None)
    if person is None or lift is None:
        return False
    contact_id, vehicle_id = car

    def step(order: dict[str, Any], what: str, path: str, body: dict[str, Any]) -> Any:
        return api.call(
            what, "POST", f"/v1/service-orders/{order['id']}{path}", ok=201, json=body,
            headers={"If-Match": str(order["version"])},
        )

    order: dict[str, Any] | None = None
    listed = api.call(
        "Searching for the sample order", "GET", "/v1/service-orders",
        params={"contactId": contact_id, "contactOrders": "open"},
    )["items"]
    for item in listed:
        found = api.call("Reading the sample order", "GET", f"/v1/service-orders/{item['id']}")
        if [job["name"] for job in found["jobs"]] in ([], [BOOKED_JOB]):
            order = found
    if order is None:
        location_id = api.get("Reading the locations", "/locations")["items"][0]["id"]
        order = api.call(
            "Adding the sample order", "POST", "/v1/service-orders", ok=201,
            json={"locationId": location_id, "contactId": contact_id, "vehicleId": vehicle_id},
        )
    if not order["jobs"]:
        order = step(order, "Adding the sample job", "/jobs", {"name": BOOKED_JOB})
    if not any(booking["status"] == "booked" for job in order["planning"]["jobs"] for booking in job["bookings"]):
        starts_at, ends_at = (dt.datetime.combine(day, dt.time(hour), tzinfo=session_zone()) for hour in (9, 11))
        order = step(
            order, "Booking the sample job", f"/jobs/{order['jobs'][0]['id']}/bookings",
            {
                "workplaceId": lift, "personIds": [person], "startsAt": starts_at.isoformat(),
                "endsAt": ends_at.isoformat(), "confirmedWarnings": [],
            },
        )
        print(f"Booked a job of {order['orderNumber']} on {user.first_name} {user.last_name}.")
    return True


def _absences(
    api: _Api,
    technicians: list[User],
    as_technician: Callable[[], AbstractContextManager[_Api]],
    car: tuple[str, str] | None,
) -> None:
    """In one week to come, holidays the Geschäftsführer entered for a technician, so approved, and two days of
    it the test technician asks for himself, open (KAN-1873). Then two days of a third, entered after a job on `car`
    was booked on him: once the facts are delivered the planner shows that job «Neu einplanen», and warns when it is
    dragged onto the first (KAN-1874). Each only while worktime knows no absence of
    that person, whatever became of it: a run finds what an earlier one wrote, and what the Betrieb did with
    it stands. The day is worked out from today, so a new Betrieb's lie ahead of it."""
    asks, *others = technicians
    today = today_in_session_zone()[0]
    monday = today + dt.timedelta(days=7 * ABSENCE_WEEKS_AHEAD + 7 - today.weekday())

    def none_yet(user: User) -> bool:
        return not api.get(f"Reading the absences of {user.email}", f"/worktime/people/{user.id}/absences")["items"]

    def enter(by: _Api, user: User, first: dt.date, last: dt.date) -> None:
        choices = by.get("Reading the kinds of absence", "/worktime/absence-choices")["items"]
        holidays = next((kind["id"] for kind in choices if kind["takesHolidayDays"] and kind["needsApproval"]), None)
        if holidays is None:
            print(f"No absence added for {user.email}: the business offers no holidays that are approved.")
            return
        by.call(
            f"Adding an absence of {user.email}",
            "POST",
            f"{api.betrieb}/worktime/people/{user.id}/absences",
            ok=201,
            json={
                "categoryId": holidays, "firstDay": first.isoformat(), "lastDay": last.isoformat(), "weekdays": None,
                "excludedDays": [], "part": "whole", "startsAt": None, "endsAt": None, "note": None,
            },
        )
        print(f"Added an absence of {user.first_name} {user.last_name}.")

    superior_id = api.call("Reading who is signed in", "GET", "/v1/auth/me")["user"]["id"]
    if others and none_yet(others[0]):
        _in_the_workshop(api, others[0], superior_id)
        enter(api, others[0], monday, monday + dt.timedelta(days=4))
    tuesday = monday + dt.timedelta(days=1)
    if len(others) > 1 and car is not None and none_yet(others[1]) and _booked_job(api, others[1], tuesday, car):
        _in_the_workshop(api, others[1], superior_id)
        enter(api, others[1], tuesday, tuesday + dt.timedelta(days=1))
    # One the Betrieb suspended cannot sign in, and stays suspended.
    if asks.status is UserStatus.ACTIVE and none_yet(asks):
        _in_the_workshop(api, asks, superior_id)
        with as_technician() as his:
            enter(his, asks, monday + dt.timedelta(days=3), monday + dt.timedelta(days=4))


def _own_article_group(api: _Api, missing: set[str]) -> None:
    """The Betrieb's own article group, while it has none (the checklist's item misses exactly then:
    any group completes it)."""
    if ARTICLE_GROUPS_ITEM not in missing:
        return
    api.call(
        f"Adding the article group {OWN_ARTICLE_GROUP['name']}",
        "POST",
        api.betrieb + "/parts/article-groups",
        ok=201,
        json=OWN_ARTICLE_GROUP,
    )
    print(f"Added the article group «{OWN_ARTICLE_GROUP['name']}».")


def _activate(api: _Api) -> None:
    """«Betrieb aktivieren» (FR-A-34), as the Geschäftsführer presses it, on a Betrieb still being set
    up: the application checks the checklist and the accepted legal texts, freezes the number ranges,
    records him as the one who activated it and publishes `platform.dealership.activated`. A Betrieb
    already trading is left as it is - also one an earlier seed set trading on the row (before
    KAN-962 PR-7), which has no activation date: the procedure takes only a Betrieb being set up."""
    details = api.get("Reading the business details", "")
    if details["status"] != "pending_onboarding":
        return
    api.call(
        "Activating the business",
        "POST",
        api.betrieb + "/activation",
        headers={"If-Match": str(details["version"])},
    )
    print("Activated the test business through the activation procedure, as its manager: it is trading.")



def _stamped_week(api: _Api, user: User) -> None:
    """The test technician's last week, entered by the Geschäftsführer with a reason, and one correction of it
    (KAN-1876). Never an open presence. Only while worktime knows none of the last two months but what a run cut off
    here entered, which the next completes: what the person stamped, and what anybody corrected, stands. A day he did
    not work, free or absent, or that nobody may write, gets none."""
    today = today_in_session_zone()[0]
    path = f"{api.betrieb}/worktime/people/{user.id}"
    monday = today - dt.timedelta(days=7 + today.weekday())
    days = api.call(
        f"Reading the days of {user.email}", "GET", f"{path}/days",
        params={"from": (today - dt.timedelta(days=STAMPS_LOOKED_FOR_DAYS)).isoformat(), "to": today.isoformat()},
    )["items"]
    if any([c["reason"] for c in presence["corrections"]] != [STAMPED_REASON] for d in days for presence in d["presences"]):
        return
    last_week = {(monday + dt.timedelta(days=number)).isoformat(): times for number, times in enumerate(STAMPED_WEEK)}
    worked = [
        d for d in days
        if d["day"] in last_week and d["may"]["add"] and d["hours"] and not d["nonWorking"] and not d["absences"]
    ]

    def at(day: str, time: str) -> str:
        return dt.datetime.combine(dt.date.fromisoformat(day), dt.time.fromisoformat(time), tzinfo=session_zone()).isoformat()

    for d in worked:
        times = last_week[d["day"]]
        for start, end in (times[:2], times[2:])[len(d["presences"]):]:
            d["presences"] = api.call(
                f"Entering the working time of {user.email}", "POST", f"{path}/presences", ok=201,
                json={"startedAt": at(d["day"], start), "endedAt": at(d["day"], end), "reason": STAMPED_REASON},
            )["presences"]
    if worked:
        last = worked[0]["presences"][-1]
        api.call(
            f"Correcting the working time of {user.email}", "POST",
            f"{api.betrieb}/worktime/presences/{last['id']}/corrections",
            json={
                "startedAt": last["startedAt"], "endedAt": at(worked[0]["day"], CORRECTED_END), "reason": CORRECTED_REASON,
            },
            headers={"If-Match": str(last["version"])},
        )
        print(f"Entered last week's working time of {user.first_name} {user.last_name}.")


def _break_not_taken(api: _Api, user: User) -> None:
    """One break of the sample week «nicht gemacht» (KAN-1878), on its second day, or its only one. Only while nobody
    said anything about a break in the last two months: a mark that was taken back stands. None where the break is
    younger than the week: it holds from the day it was entered."""
    today = today_in_session_zone()[0]
    path = f"{api.betrieb}/worktime/people/{user.id}/days"
    days = api.call(
        f"Reading the breaks of {user.email}", "GET", path,
        params={"from": (today - dt.timedelta(days=STAMPS_LOOKED_FOR_DAYS)).isoformat(), "to": today.isoformat()},
    )["items"]
    if any(rest["mark"] for d in days for rest in d["breaks"]):
        return
    sample = [
        (d["day"], rest)
        for d in days
        if any(c["reason"] == STAMPED_REASON for presence in d["presences"] for c in presence["corrections"])
        for rest in d["breaks"][:1]
        if rest["may"]["mark"]
    ]
    for day, rest in sample[:2][-1:]:
        api.call(
            f"Marking a break of {user.email}", "PUT", f"{path}/{day}/breaks/{rest['breakId']}", json={"taken": False}
        )
        print(f"Marked «{rest['name']}» of {user.first_name} {user.last_name} as not taken on one day.")


def set_up(
    db: Session,
    business: Business,
    password: str,
    technicians: list[User],
    seller: User,
    *,
    technician_password: str,
    session_factory: sessionmaker[Session],
) -> str | None:
    """The set-up, through the application as the Geschäftsführer (KAN-962 PR-3), the activation
    through «Betrieb aktivieren» (PR-7), then the sample records (PR-4), a week of working time (KAN-1876, KAN-1878) and three absences (KAN-1873), one
    of them asked for by the first of `technicians`, who signs in with `technician_password`. None when the setup checklist
    is complete, the Betrieb is trading and the sample records are there; else why not. `db` reads the
    catalogue; the set-up's own requests open their sessions from `session_factory`."""
    try:
        test_client, application = _load_application()
    except ImportError as failure:
        return f"The set-up could not load the application: {failure}; the users and the legal texts are kept."
    try:
        # A sibling of the seed, found as `python scripts/seed_test_betrieb.py` finds it; imported
        # here, as the application is, so that only the set-up stops should it fail to load.
        import seed_test_betrieb_samples as samples
    except ImportError as failure:
        return f"The set-up could not load its sample records: {failure}; the users and the legal texts are kept."
    catalogue = samples.catalogue_cars(db)
    step = "The set-up"

    @contextlib.contextmanager
    def signed_in(email: str, with_password: str, who: str) -> Iterator[_Api]:
        with _signed_in(test_client, application, session_factory, email, with_password, who) as client:
            yield _Api(client, business.id, sign_in=lambda: _sign_in(client, email, with_password, who))

    try:
        with signed_in(business.manager_email, password, "Geschäftsführer") as api:
            missing = {
                item["code"]
                for item in api.get("Reading the setup checklist", "/setup-checklist")["items"]
                if not item["complete"]
            }
            _business(api, business, missing)
            _settings(api, missing)
            location_id = api.get("Reading the locations", "/locations")["items"][0]["id"]
            _free_day(api, location_id)
            _service_packages(api, _labour_rates(api, location_id))
            _planner(api, location_id, technicians)
            _own_article_group(api, missing)
            still = {
                item["code"]
                for item in api.get("Reading the setup checklist", "/setup-checklist")["items"]
                if not item["complete"]
            }
            if still:
                return (
                    f"After the set-up the setup checklist still misses {', '.join(sorted(still))}: an item this "
                    "seed writes nothing for, or a list the business made its own without it. The activation and "
                    "the sample records wait for it."
                )
            step = "The activation"
            _activate(api)
            # A new price the catalogue states without VAT gets the Betrieb's rate, as it stands.
            vat_rate = Decimal(str(api.get("Reading the VAT rate", "").get("vatRate") or VAT_RATE))
            step = "The sample records"
            samples.add_sample_records(api, location_id, str(seller.id), catalogue, vat_rate)
            step = "The sample working time"
            _stamped_week(api, technicians[0])
            _break_not_taken(api, technicians[0])
            step = "The sample absences"
            _absences(
                api,
                technicians,
                lambda: signed_in(technicians[0].email, technician_password, "technician"),
                samples.customer_car(api, "fleet"),
            )
    except _Refused as refusal:
        return f"{step} stopped at {refusal}; what it wrote before stays, and the next run goes on from there."
    return None
