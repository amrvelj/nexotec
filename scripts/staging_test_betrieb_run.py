"""The unattended run on Nexotec's test business on staging (KAN-962 PR-8, ADR-310 as amended).

    python scripts/staging_test_betrieb_run.py [--base-url URL] [--ask-for-reset]

A session with no person present runs it (the ticket's exit criterion). Through the application's API,
as a person's screens call it, it

1. signs in as the test business's three users - the Geschäftsführer, the seller and the technician -
   with the passwords in `DMS_TEST_BETRIEB_{MANAGER,SELLER,TECHNICIAN}_PASSWORD`, and checks that all
   three are in «Claude Testgarage AG», trading, and that its Geschäftsführer may deliver events on
   demand (the business is marked as Nexotec's own test one);
2. takes one sale from Laura Muster's open sample offer to «Rechnung anfordern»: the seller makes the
   contract and confirms it, the Geschäftsführer delivers the pending events (the car's purchase must
   reach Sales; KAN-962 PR-6, Anto's D2 = A) and the seller asks for the invoice;
3. takes one workshop order from reception to «Rechnungsbereit»: the Geschäftsführer, who is the
   service advisor, takes Laura Muster's car in for a sample service package, the technician clocks
   and finishes its work, the Geschäftsführer checks the car, chooses the time to bill and sets the
   order ready for billing;
4. resets the business afterwards (Anto's D1 = A): the Geschäftsführer asks for the reset, and the run
   starts one staging deploy through Render's deploy hook in `DMS_STAGING_DEPLOY_HOOK_URL` (Anto's
   card, 2026-12-15, «Yes, through a deploy hook»), whose seed archives the business and makes a new one
   with the same three sign-ins; the run waits for it and checks that all three sign in to it and that
   its samples are there. Without the variable the next deploy carries the reset out, and the run
   says so.

A business an earlier run used and that is not reset yet (Laura Muster's offer has its contract) is
reset first, with the deploy hook; without it the run stops and says why.

`--ask-for-reset` does nothing but sign in as the three users and ask for the reset; it starts no
deploy, so the next one carries it out (KAN-1177). The nightly run ends so after its drives, which
use the business up: the robot after each merge (KAN-1171, ADR-376) then starts on a fresh one, and
asks for the reset at its own end in the same way. Asking again answers the open request.

It refuses every base URL but staging's and a loopback address (a local run of the seed), and the
deploy hook of every Render service but staging's `dms-staging`. It prints no password, session or
hook, and calls no identAPI (the test business holds no auto-i-dat connection). The delivery of events
delivers every business's on staging, as a platform admin's does. Exit status: 0 when every step passed,
1 when a step stopped (the line says which and the server's reason), 2 for a refused setting.
"""

from __future__ import annotations

import argparse
import dataclasses
import os
import sys
import time
import urllib.parse
from collections.abc import Callable
from typing import Any, TypeVar

import httpx

STAGING_BASE_URL = "https://dms-staging-tb9w.onrender.com"
LOOPBACK_HOSTS = ("localhost", "127.0.0.1", "::1")
# Render's web service `dms-staging`: the only service whose deploy hook the run calls.
STAGING_SERVICE_ID = "srv-d9qo2b4s728c73a7stjg"
RENDER_HOOK_ORIGIN = "https://api.render.com"
DEPLOY_HOOK_VARIABLE = "DMS_STAGING_DEPLOY_HOOK_URL"
SESSION_COOKIE = "dms_session"

LEGAL_NAME = "Claude Testgarage AG"  # scripts/seed_test_betrieb.py, pinned by the tests
EMAIL_DOMAIN = "testgarage.nexotec-staging.example"


@dataclasses.dataclass(frozen=True)
class TestUser:
    __test__ = False  # not a pytest class

    key: str  # names the password variable, as the seed's users do
    label: str
    email: str

    @property
    def password_var(self) -> str:
        return f"DMS_TEST_BETRIEB_{self.key}_PASSWORD"


MANAGER = TestUser("MANAGER", "the Geschäftsführer", "claude-geschaeftsfuehrer@" + EMAIL_DOMAIN)
SELLER = TestUser("SELLER", "the seller", "claude-verkauf@" + EMAIL_DOMAIN)
TECHNICIAN = TestUser("TECHNICIAN", "the technician", "claude-werkstatt@" + EMAIL_DOMAIN)
USERS = (MANAGER, SELLER, TECHNICIAN)

# The sample records the two flows take (scripts/seed_test_betrieb_samples.py and _setup.py, pinned
# by the tests): Laura Muster, her car, her open offer, and a service package of the set-up.
LAURA_EMAIL = "laura.muster@kunden.nexotec-staging.example"
LAURA_CAR_VIN = "NXTKAN962C0000001"
SERVICE_PACKAGE = "Bremsbeläge vorne ersetzen"
# The car's mileage at its first visit, and how far it has gone at each later one: a run reads the
# car's last reading (its VIN outlives a reset, ADR-013) and never records a lower one.
FIRST_MILEAGE = 42_000
KM_SINCE_LAST_VISIT = 850

# Waiting for the deploy: Render builds while the old instance serves, then stops it (staging's disk
# serves one instance at a time, render.yaml), and the new instance's start command migrates and runs
# the seed, which archives the Betrieb and makes the new one, before it serves. Meanwhile staging
# answers nothing: a refused or timed-out request, or Render's own 502, 503 or 504. Every bound is a
# safety net; a passing run goes on as soon as the state is there.
DEPLOY_DEADLINE_SECONDS = 30 * 60
POLL_SECONDS = 20
# A sign-in tried before the seed has made the new users fails, and failures from one address slow
# the next attempts down (FR-AU-08): the run waits for the old sessions to end first, then tries
# seldom and a few times only.
SIGN_IN_ATTEMPTS = 6
SIGN_IN_PAUSE_SECONDS = 30
DELIVERY_ROUNDS = 20
NO_DEPLOY = (
    f"This run starts no staging deploy ({DEPLOY_HOOK_VARIABLE} is not set, or the run is not against "
    "staging): the next deploy carries the reset out."
)
NO_DEPLOY_ASKED = "Only the reset was asked for, and no staging deploy started: the next deploy carries it out."


# What a request can raise before an answer: its text may hold the URL, so only its kind is named.
_TRANSPORT_ERRORS = (httpx.HTTPError, httpx.InvalidURL, httpx.StreamError)
# Render's own answers while no instance serves the service.
GATEWAY_STATUSES = frozenset({502, 503, 504})


_Found = TypeVar("_Found")


class RunStopped(Exception):
    """A step that did not pass: the message names the step and the server's answer, never a secret."""


class NoAnswer(RunStopped):
    """Staging answered nothing (a deploy between its instances): while the run waits for the reset,
    not yet; anywhere else, a stop."""


@dataclasses.dataclass
class Signed:
    """A user's session: the cookie header and what `/v1/auth/me` answered."""

    user: TestUser
    headers: dict[str, str] = dataclasses.field(repr=False)  # the session cookie
    me: dict[str, Any] = dataclasses.field(default_factory=dict)

    @property
    def business(self) -> dict[str, Any]:
        active: dict[str, Any] = self.me["activeDealership"]
        return active


Report = Callable[[str], None]
Deploy = Callable[[], str]


def base_url_refusal(url: str) -> str | None:
    """None for staging's own origin or a loopback address; else why not (as scripts/dev/staging-session)."""

    parsed = urllib.parse.urlsplit(url)
    if "@" in parsed.netloc:  # a user (and maybe a password) in it: not repeated
        return f"The base URL names a user: give staging's ({STAGING_BASE_URL}) or a loopback address, bare."
    if parsed.query or parsed.fragment:
        return f"{url} is not a bare origin: give staging's ({STAGING_BASE_URL}) or a loopback address."
    origin = f"{parsed.scheme}://{parsed.netloc}"
    if parsed.path not in ("", "/"):
        return f"{url} is not a bare origin: give staging's ({STAGING_BASE_URL}) or a loopback address."
    if origin == STAGING_BASE_URL:
        return None
    if parsed.scheme in ("http", "https") and parsed.hostname in LOOPBACK_HOSTS:
        return None
    return (
        f"{url} is not staging ({STAGING_BASE_URL}) or a loopback address: the test business's users exist "
        "nowhere else, and this run never goes anywhere else."
    )


def deploy_hook_refusal(hook: str) -> str | None:
    """None for a deploy hook of staging's `dms-staging`; else why not. The message never repeats the
    value: its key starts a deploy."""

    parsed = urllib.parse.urlsplit(hook)
    query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    if (
        f"{parsed.scheme}://{parsed.netloc}" == RENDER_HOOK_ORIGIN
        and parsed.path == f"/deploy/{STAGING_SERVICE_ID}"
        and set(query) == {"key"}
        and len(query["key"]) == 1
        and query["key"][0]
        and not parsed.fragment
    ):
        return None
    return (
        f"{DEPLOY_HOOK_VARIABLE} is not the deploy hook of staging's service dms-staging "
        f"({RENDER_HOOK_ORIGIN}/deploy/{STAGING_SERVICE_ID}?key=…): the run calls no other. "
        "Copy it again from Render (dms-staging, Settings, Deploy Hook)."
    )


def render_deploy(hook: str, *, timeout: float = 30.0) -> str:
    """Start one deploy of dms-staging through its hook; the deploy's id, as Render names it."""

    try:
        response = httpx.post(hook, timeout=timeout)
    except _TRANSPORT_ERRORS as error:  # its text holds the URL, and so the key: name the kind only
        raise RunStopped(f"Starting the staging deploy: no answer from Render ({type(error).__name__}).") from None
    if response.status_code == 202:
        return "a deploy Render had queued already"
    if response.status_code != 200:
        raise RunStopped(f"Starting the staging deploy: Render answered {response.status_code}.")
    try:
        return str(response.json()["deploy"]["id"])
    except (ValueError, KeyError, TypeError):
        return "a deploy Render named no id for"


class Api:
    """The application's API, one call at a time, as a signed-in user's screens make them."""

    def __init__(self, client: httpx.Client) -> None:
        self.client = client

    def call(
        self,
        step: str,
        method: str,
        path: str,
        signed: Signed,
        *,
        status: int = 200,
        json: dict[str, Any] | None = None,
        params: dict[str, str] | None = None,
        version: int | None = None,
    ) -> Any:
        headers = dict(signed.headers)
        if version is not None:
            headers["If-Match"] = str(version)
        response = self._send(step, method, path, headers=headers, json=json, params=params)
        if response.status_code != status:
            raise RunStopped(f"{step}: the server answered {response.status_code}{_reason(response)}.")
        if not response.content:
            return None
        try:
            return response.json()
        except ValueError:
            raise RunStopped(f"{step}: the server answered {response.status_code} without JSON.") from None

    def _send(self, step: str, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            response = self.client.request(method, path, **kwargs)
        except httpx.TransportError as error:
            raise NoAnswer(f"{step}: no answer from the server ({type(error).__name__}).") from None
        except _TRANSPORT_ERRORS as error:
            raise RunStopped(f"{step}: the request failed ({type(error).__name__}).") from None
        if response.status_code in GATEWAY_STATUSES:
            raise NoAnswer(f"{step}: no answer from the server (Render answered {response.status_code}).")
        return response

    def try_sign_in(self, user: TestUser, password: str) -> Signed | None:
        """The user's session, or None when the server refuses the sign-in (its 401 says no more)."""

        step = f"Signing in as {user.label}"
        response = self._send(step, "POST", "/v1/auth/login", json={"email": user.email, "password": password})
        cookie = response.cookies.get(SESSION_COOKIE)
        # Each user's session travels in its own header: the client keeps none of its own.
        self.client.cookies.clear()
        if response.status_code == 401:
            return None
        if response.status_code != 200 or not cookie:
            raise RunStopped(f"{step}: the server answered {response.status_code}{_reason(response)}.")
        signed = Signed(user, {"Cookie": f"{SESSION_COOKIE}={cookie}"})
        signed.me = self.call(f"{step}: reading the session", "GET", "/v1/auth/me", signed)
        return signed

    def sign_in(self, user: TestUser, password: str) -> Signed:
        signed = self.try_sign_in(user, password)
        if signed is None:
            raise RunStopped(
                f"Signing in as {user.label}: the server refused the sign-in (401). Is {user.password_var} "
                "the password the last deploy set, or is a deploy making the business anew right now?"
            )
        return signed

    def session_ended(self, signed: Signed) -> bool:
        """Whether the session is over (401): its user was deactivated, as the archive does."""

        response = self._send("Reading the old session", "GET", "/v1/auth/me", headers=signed.headers)
        return response.status_code == 401


def _reason(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return ""
    error = body.get("error") if isinstance(body, dict) else None
    if not isinstance(error, dict):
        return ""
    details = error.get("details")
    reason = (details.get("reason") if isinstance(details, dict) else None) or error.get("code")
    return f" ({reason})" if isinstance(reason, str) and reason else ""


# --- the steps ---------------------------------------------------------------------------------------


def sign_in_all(api: Api, passwords: dict[str, str]) -> dict[str, Signed]:
    """The three users' sessions, each in the test Betrieb, which trades and is marked as the test one."""

    signed = {user.key: api.sign_in(user, passwords[user.key]) for user in USERS}
    manager = signed[MANAGER.key]
    business = manager.business
    if business["legalName"] != LEGAL_NAME:
        raise RunStopped(f"The Geschäftsführer's business is not «{LEGAL_NAME}».")
    if business["status"] != "active":
        raise RunStopped(f"«{LEGAL_NAME}» is not trading (status {business['status']}).")
    if not manager.me.get("mayDeliverEventsOnDemand"):
        raise RunStopped(
            f"The Geschäftsführer of «{LEGAL_NAME}» may not deliver events on demand: the business is not "
            "marked as Nexotec's test one."
        )
    for user in (SELLER, TECHNICIAN):
        if signed[user.key].business["id"] != business["id"]:
            raise RunStopped(f"{user.label.capitalize()} is not in the Geschäftsführer's business.")
    return signed


def laura(api: Api, signed: Signed) -> dict[str, Any]:
    step = "Finding the sample contact Laura Muster"
    found = api.call(step, "GET", "/v1/contacts", signed, params={"q": LAURA_EMAIL})["items"]
    matches = [contact for contact in found if contact.get("email") == LAURA_EMAIL]
    if len(matches) != 1:
        raise RunStopped(f"{step}: {len(matches)} contacts carry her address, not one.")
    contact: dict[str, Any] = matches[0]
    return contact


def offers_of(api: Api, seller: Signed, contact: dict[str, Any]) -> list[dict[str, Any]]:
    step = "Reading Laura Muster's offers"
    items: list[dict[str, Any]] = api.call(
        step, "GET", "/v1/sales/offers", seller, params={"contactId": contact["id"]}
    )["items"]
    if not items:
        raise RunStopped(f"{step}: she has none; the sample offer is missing.")
    return items


def open_offer(offers: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Laura Muster's offer without a contract, or None when an earlier run made one from it."""

    return next((offer for offer in offers if not offer.get("liveContractId")), None)


def _sample_offer_open(api: Api, sessions: dict[str, Signed]) -> bool:
    """Whether the new Betrieb's samples are written: Laura Muster and her open offer."""

    found = api.call(
        "Finding the sample contact Laura Muster",
        "GET",
        "/v1/contacts",
        sessions[MANAGER.key],
        params={"q": LAURA_EMAIL},
    )["items"]
    matches = [contact for contact in found if contact.get("email") == LAURA_EMAIL]
    if len(matches) != 1:
        return False
    offers = api.call(
        "Reading Laura Muster's offers",
        "GET",
        "/v1/sales/offers",
        sessions[SELLER.key],
        params={"contactId": matches[0]["id"]},
    )["items"]
    return open_offer(offers) is not None


def deliver_events(api: Api, manager: Signed) -> int:
    """The pending events, delivered on demand by the Geschäftsführer (every Betrieb's on staging)."""

    published = 0
    for _ in range(DELIVERY_ROUNDS):
        answer = api.call("Delivering the pending events", "POST", "/v1/platform/outbox/drain", manager)
        published += int(answer["published"])
        if not answer["morePending"]:
            return published
    raise RunStopped(f"Delivering the pending events: still more pending after {DELIVERY_ROUNDS} deliveries.")


def sale(api: Api, seller: Signed, manager: Signed, offer: dict[str, Any], report: Report) -> None:
    contract = api.call(
        "Making the contract from the offer",
        "POST",
        "/v1/sales/contracts",
        seller,
        status=201,
        json={"offerId": offer["id"]},
    )
    path = f"/v1/sales/contracts/{contract['id']}"
    confirmed = api.call(
        "Confirming the contract", "POST", path + "/confirm", seller, json={}, version=contract["version"]
    )
    delivered = deliver_events(api, manager)
    asked = api.call(
        "Asking for the invoice («Rechnung anfordern»)",
        "POST",
        path + "/request-invoice",
        seller,
        version=confirmed["version"],
    )
    if not asked.get("invoiceRequestedAt"):
        raise RunStopped("Asking for the invoice: the contract does not say the invoice was asked for.")
    report(
        f"Sale: the seller made contract {contract['contractNumber']} from offer {offer['offerNumber']} and "
        f"confirmed it; the Geschäftsführer delivered the pending events ({delivered}); the seller asked for "
        "the invoice («Rechnung anfordern»)."
    )


def mileage_at_arrival(api: Api, manager: Signed, vehicle_id: str) -> int:
    readings = api.call("Reading the car's mileage", "GET", f"/v1/vehicle-mdm/{vehicle_id}/odometer-readings", manager)
    values = [int(reading["value"]) for reading in readings]
    return max(values) + KM_SINCE_LAST_VISIT if values else FIRST_MILEAGE


def workshop_order(api: Api, manager: Signed, technician: Signed, contact: dict[str, Any], report: Report) -> None:
    business = f"/v1/dealerships/{manager.business['id']}"
    locations = [
        location
        for location in api.call("Reading the locations", "GET", business + "/locations", manager)["items"]
        if location.get("isActive", True)
    ]
    if not locations:
        raise RunStopped("Reading the locations: the business has no active location.")
    packages = api.call("Reading the service packages", "GET", business + "/aftersales/service-packages", manager)
    package = next((p for p in packages["items"] if p["name"] == SERVICE_PACKAGE), None)
    if package is None:
        raise RunStopped(f"Reading the service packages: «{SERVICE_PACKAGE}» is missing.")
    owned = api.call("Reading Laura Muster's cars", "GET", f"/v1/contacts/{contact['id']}/vehicles", manager)["items"]
    car = next((link["vehicle"] for link in owned if link["vehicle"].get("vin") == LAURA_CAR_VIN), None)
    if car is None:
        raise RunStopped("Reading Laura Muster's cars: her sample car is not hers.")
    mileage = mileage_at_arrival(api, manager, car["id"])

    order = api.call(
        "Opening the workshop order",
        "POST",
        "/v1/service-orders",
        manager,
        status=201,
        json={"locationId": locations[0]["id"], "contactId": contact["id"], "vehicleId": car["id"]},
    )
    path = f"/v1/service-orders/{order['id']}"

    def version() -> int:
        return int(api.call("Reading the workshop order", "GET", path, manager)["version"])

    order = api.call(
        "Adding the job", "POST", path + "/jobs", manager, status=201, json={"name": package["name"]}, version=version()
    )
    job = order["jobs"][0]["id"]
    api.call(
        "Putting the service package on the job",
        "POST",
        f"{path}/jobs/{job}/service-packages",
        manager,
        status=201,
        json={"servicePackageId": package["id"]},
        version=version(),
    )
    api.call(
        "Recording the customer's yes",
        "POST",
        path + "/answers",
        manager,
        status=201,
        json={"channel": "desk", "jobs": [{"jobId": job, "result": "accepted"}]},
        version=version(),
    )
    order = api.call(
        "Taking the car in («Fahrzeug ist da»)",
        "POST",
        path + "/arrival",
        manager,
        status=201,
        json={"mileage": mileage},
        version=version(),
    )
    labour = [p for job in order["jobs"] for p in job["positions"] if p["kind"] == "labour_time"]
    if not labour:
        raise RunStopped("Taking the car in: the order holds no labour to clock.")
    for position in labour:
        api.call(
            "Clocking in, as the technician",
            "POST",
            f"/v1/technician/positions/{position['id']}/clock",
            technician,
            status=201,
            json={},
        )
        api.call(
            "Reporting the work done, as the technician",
            "POST",
            f"/v1/technician/positions/{position['id']}/done",
            technician,
            json={},
            version=version(),
        )
    api.call(
        "Checking the car (quality check)",
        "POST",
        path + "/quality-checks",
        manager,
        status=201,
        json={"passed": True},
        version=version(),
    )
    for position in labour:
        billing = api.call("Reading the billing", "GET", path + "/billing", manager)
        api.call(
            "Choosing the time to bill",
            "PUT",
            f"{path}/positions/{position['id']}/time-to-bill",
            manager,
            json={"choice": "offered"},
            version=billing["version"],
        )
    billing = api.call("Reading the billing", "GET", path + "/billing", manager)
    if billing["stops"]:
        reasons = ", ".join(sorted({stop["reason"] for stop in billing["stops"]}))
        raise RunStopped(f"Setting «Rechnungsbereit»: the billing still stops at {reasons}.")
    api.call(
        "Setting «Rechnungsbereit»",
        "POST",
        path + "/ready-for-billing",
        manager,
        status=201,
        json={},
        version=billing["version"],
    )
    state = api.call("Reading the workshop order", "GET", path, manager)["state"]
    if state != "ready_for_billing":
        raise RunStopped(f"Setting «Rechnungsbereit»: the order is {state}.")
    report(
        f"Workshop order {order['orderNumber']}: the Geschäftsführer took Laura Muster's car in at {mileage} km for "
        f"«{SERVICE_PACKAGE}»; the technician clocked and finished its labour ({len(labour)}); the Geschäftsführer "
        "checked the car, chose the time to bill and set «Rechnungsbereit»."
    )


def ask_for_reset(api: Api, manager: Signed, report: Report) -> None:
    api.call("Asking for the reset", "POST", "/v1/platform/test-dealership/reset", manager, status=202)
    report("The Geschäftsführer asked for the reset of the business.")


def ask_for_reset_only(api: Api, passwords: dict[str, str], *, report: Report = print) -> None:
    """`--ask-for-reset`: the three sign-in checks of a run, then the reset asked for, and no deploy."""

    signed = sign_in_all(api, passwords)
    ask_for_reset(api, signed[MANAGER.key], report)
    report(NO_DEPLOY_ASKED)


def reset(
    api: Api,
    passwords: dict[str, str],
    old: dict[str, Signed],
    deploy: Deploy,
    report: Report,
    *,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
) -> dict[str, Signed]:
    """Start the deploy that carries the reset out, and wait for the new Betrieb: its users' sessions."""

    report(f"Started a staging deploy ({deploy()}): its seed archives the business and makes a new one.")
    deadline = clock() + DEPLOY_DEADLINE_SECONDS
    old_id = old[MANAGER.key].business["id"]

    def overdue(what: str) -> None:
        if clock() > deadline:
            raise RunStopped(
                f"Waiting for the reset: {what} within {DEPLOY_DEADLINE_SECONDS // 60} minutes of the deploy's "
                "start. Its log on Render says why."
            )

    def until(what: str, look: Callable[[], _Found | None]) -> _Found:
        """What `look` finds, looking again every POLL_SECONDS. Staging answering nothing (the deploy
        between its instances) is not yet."""

        while True:
            try:
                found = look()
                silent = False
            except NoAnswer:
                found, silent = None, True
            if found is not None:
                return found
            overdue("staging did not answer again" if silent else what)
            sleep(POLL_SECONDS)

    def sign_in_after(watched: Signed, refused: int) -> tuple[Signed, int]:
        """The Geschäftsführer's next session, once `watched` has ended, and the sign-ins refused so far."""

        until("the old business was not archived", lambda: api.session_ended(watched) or None)
        silent = False
        while True:
            if refused == SIGN_IN_ATTEMPTS:
                raise RunStopped(
                    f"Waiting for the reset: the Geschäftsführer could not sign in to a new business in "
                    f"{SIGN_IN_ATTEMPTS} attempts. The deploy's log on Render says why."
                )
            overdue(
                "staging did not answer the Geschäftsführer's sign-in again"
                if silent
                else "the Geschäftsführer could not sign in to a new business"
            )
            sleep(SIGN_IN_PAUSE_SECONDS)  # the seed makes the new users right after the archive
            try:
                signed = api.try_sign_in(MANAGER, passwords[MANAGER.key])
            except NoAnswer:
                silent = True
                continue  # no sign-in failed: only refusals slow the next ones down
            silent = False
            if signed is not None:
                return signed, refused
            refused += 1

    # The archive deactivates the old users, which ends their sessions (401). A session also ends at
    # midnight or when idle: a sign-in then reaches the old business again, and the run watches that one.
    manager, refused = sign_in_after(old[MANAGER.key], 0)
    while manager.business["id"] == old_id:
        manager, refused = sign_in_after(manager, refused)
    report("The old business is archived, and the Geschäftsführer signs in to a new one.")

    def trading() -> Signed | None:
        manager.me = api.call("Reading the Geschäftsführer's session", "GET", "/v1/auth/me", manager)
        return manager if manager.business["status"] == "active" else None

    if manager.business["status"] != "active":
        until("the new business was not trading", trading)
    # Only no answer is waited through here: a refused sign-in or a wrong business stops the run.
    sessions = until("staging did not answer the three sign-ins", lambda: sign_in_all(api, passwords))
    # The seed writes the samples after the activation.
    until("the new business's sample records were not there", lambda: _sample_offer_open(api, sessions) or None)
    report(
        f"The business is reset: a new «{LEGAL_NAME}» trades, the three users sign in to it, and Laura Muster's "
        "sample offer is open again."
    )
    return sessions


def run(
    api: Api,
    passwords: dict[str, str],
    *,
    deploy: Deploy | None,
    report: Report = print,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> None:
    """The run: sign in as all three, the sale, the workshop order, the reset. RunStopped names a step
    that did not pass."""

    signed = sign_in_all(api, passwords)
    report(f"Signed in as the Geschäftsführer, the seller and the technician of «{LEGAL_NAME}».")
    contact = laura(api, signed[MANAGER.key])
    offer = open_offer(offers_of(api, signed[SELLER.key], contact))
    if offer is None:
        report("An earlier run used this business and its reset has not been carried out yet.")
        ask_for_reset(api, signed[MANAGER.key], report)
        if deploy is None:
            raise RunStopped(f"The business waits for its reset. {NO_DEPLOY} Run again after it.")
        signed = reset(api, passwords, signed, deploy, report, sleep=sleep, clock=clock)
        contact = laura(api, signed[MANAGER.key])
        offer = open_offer(offers_of(api, signed[SELLER.key], contact))
        assert offer is not None, "reset() returns once the offer is open"

    sale(api, signed[SELLER.key], signed[MANAGER.key], offer, report)
    workshop_order(api, signed[MANAGER.key], signed[TECHNICIAN.key], contact, report)
    ask_for_reset(api, signed[MANAGER.key], report)
    if deploy is None:
        report(NO_DEPLOY)
        return
    reset(api, passwords, signed, deploy, report, sleep=sleep, clock=clock)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base-url", default=STAGING_BASE_URL, help="staging's (default) or a loopback address")
    parser.add_argument(
        "--ask-for-reset", action="store_true", help="only ask for the reset; the next deploy carries it out"
    )
    args = parser.parse_args(argv)
    base_url = args.base_url.rstrip("/")
    refusal = base_url_refusal(base_url)
    if refusal:
        print(refusal, file=sys.stderr)
        return 2
    missing = [user.password_var for user in USERS if not os.environ.get(user.password_var)]
    if missing:
        print(f"Not set: {', '.join(missing)} (secrets of the Claude Code environment).", file=sys.stderr)
        return 2
    passwords = {user.key: os.environ[user.password_var] for user in USERS}

    if args.ask_for_reset:
        with httpx.Client(base_url=base_url, timeout=60.0) as client:
            try:
                ask_for_reset_only(Api(client), passwords)
            except RunStopped as stopped:
                print(f"The run stopped. {stopped}", file=sys.stderr)
                return 1
        return 0

    deploy: Deploy | None = None
    hook = os.environ.get(DEPLOY_HOOK_VARIABLE, "")
    if hook and base_url == STAGING_BASE_URL:
        refusal = deploy_hook_refusal(hook)
        if refusal:
            print(refusal, file=sys.stderr)
            return 2

        def deploy_staging() -> str:
            return render_deploy(hook)  # the hook stays in this closure, never printed

        deploy = deploy_staging
    elif hook:
        print(f"{DEPLOY_HOOK_VARIABLE} is staging's: a run against {base_url} does not deploy.")

    with httpx.Client(base_url=base_url, timeout=60.0) as client:
        try:
            run(Api(client), passwords, deploy=deploy)
        except RunStopped as stopped:
            print(f"The run stopped. {stopped}", file=sys.stderr)
            return 1
    print("The run passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
