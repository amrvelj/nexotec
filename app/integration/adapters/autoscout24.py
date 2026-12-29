"""AutoScout24Adapter (KAN-27, WP-7, ADR-062; KAN-925) — the AS24i
interface, version 34.0, the one marketplace channel (KAN-72 struck
Carmarket and Autolina, KAN-1081 retired them), its specification on file
(Anto's Drive). The repository is public: the specification is never quoted
here — only its field names, codes and section numbers, and (KAN-925 PR-2,
Anto) its Anhang 5.2 code table.

**The transport is FTP** (§4.4): one text file, delivered whole, replaces
everything the account lists. **Full delivery** (§4.2): an object missing
from the file is deleted at AutoScout24 with its statistics and URL. This
is why `marketplace_transmission.py` never sends a partial set: a partial
set would unpublish everything it left out.

**The FTP connection is opened lazily, inside `transmit_feed`.**
`validate_listing` does no I/O: it needs only `self._connection.config`.
Resolving the adapter to validate must never open a socket or a secret.

**The columns** (`_FIELD_ORDER`; names from §4.8.1 and §4.8.2): the
specification lets the sender choose the order once and asks that it not
change afterwards (§4.3 rules 1 and 6), so the list is fixed here, final
from KAN-925 on — the picture columns `Hauptbild` and `Zusatzbilder`
(§4.8.2, §4.5) included, sent empty until the picture delivery lands
(KAN-925 PR-3b).
- `Marke` / `Typ` (§4.8.1) / `ModellBez` (§4.8.2) (KAN-925): the make,
  the model and the additional model designation as text, non-Eurotax mode. They come from
  the car's configuration — its brand, model group and variant — else from
  its vehicle record; never from splitting the stock item's label (which
  broke every multi-word make). Stock refuses to publish a car naming no
  make or model (`listing_identity.marketplace_blocking_conditions`).
- `VehicleType` (KAN-925): from the canonical `vehicle_kind` — the
  configuration's, else the vehicle record's catalogue variant's: a car 10,
  a light commercial vehicle 20; unknown reads as a car, the shape of every
  stock item before the configurator. **A
  motorcycle is refused** (Anto, 2026-12-03): AutoScout24 lists motorcycles
  on MotoScout24, which has its own mandatory fields and is not connected.
- `Zusatztitel`, `Bemerkungen`, `Zustandsbeschreibung` (KAN-925): the
  dealer's texts from the channel's publishing row. `Händlerbemerkungen`
  (the dealers-only remark) is never sent by this adapter. The file has one
  language; the texts go as typed.
- `Ausstattung` is mandatory and still sent empty: the equipment mapping to
  Anhang 5.2's codes is KAN-925 PR-2. AS24i reports unreadable records only
  by a later e-mail (§3.4/§4.4), never in the FTP answer, so nothing here
  can see a rejection.
- `Aufbau` (KAN-1310) is text (§4.8.1), whose accepted words AutoScout24 keeps
  on its own site, not in the interface: the canonical `body_style` code is
  sent as the German word of `_AUFBAU_BY_BODY_STYLE`; a text of a car without
  a configuration goes as typed. Both are to be confirmed with AutoScout24 at
  onboarding, where it maps the sender's values (§3.2).

**Free text in a `;`-separated file** (§4.3 rule 3; `_sanitise`): the
separator may not appear inside a value and the format has no quoting, so
`;` becomes `,`; every line break (CR, LF, NEL, U+2028, U+2029) becomes
`TEXT_NEWLINE_REPLACEMENT`, because one record is one line; a tab becomes a
space; every other control character (C0, DEL, C1) is dropped. Encoding and line ending are not specified: UTF-8
and CRLF (`FEED_ENCODING`, `FEED_LINE_ENDING`), to be confirmed with
AutoScout24 at onboarding.
"""

import io
import uuid
from collections.abc import Callable
from typing import Protocol, cast

from sqlalchemy.orm import Session

from app.integration.adapters.base import ProviderAdapter
from app.integration.adapters.marketplace_base import (
    MarketplaceListing,
    MarketplaceListingError,
    MarketplaceTransmissionError,
    TransmissionResult,
    marketplace_refuses_vehicle_kind,
)
from app.integration.models.connection import IntegrationConnection
from app.integration.models.secret_ref import SecretSlot
from app.integration.services import secrets_backend
from app.integration.services.metering import provider_request

# KAN-925: the canonical `vehicle_kind` codes (the platform's reference
# list) AutoScout24 takes, and its own vehicle-type code for each. A car
# whose kind is unknown is a car.
_PROVIDER_CODE = "autoscout24"
_VEHICLE_TYPE_BY_KIND = {"passenger_car": "10", "light_commercial": "20"}
_VEHICLE_TYPE_UNKNOWN_KIND = "10"

_FAHRZEUGART_BY_CONDITION = {
    "new": "Neu",
    "used": "Occasion",
    "demo": "Vorführmodell",
    "tagesz": "Tageszulassung",
}

# KAN-1310: the canonical `body_style` codes (the platform's reference list) in AutoScout24's German
# words. A hatchback goes as «Limousine», what auto-i-dat calls one too (its codes name no hatchback; a Golf is
# a «Limousine»).
# A body added to that list needs its word here. A migration that seeds one without its word fails
# tests/integration/test_kan1626_aufbau_covers_the_seeded_body_styles.py; one a platform admin adds at run
# time holds the car back on this channel (`names_body_style`, KAN-1665, a blocking condition in Stock).
_AUFBAU_BY_BODY_STYLE = {
    "sedan": "Limousine",
    "hatchback": "Limousine",
    "suv": "SUV",
    "estate": "Kombi",
    "convertible": "Cabriolet",
    "coupe": "Coupé",
    "van": "Van",
    "pickup": "Pick-up",
}


def names_body_style(body_style: str) -> bool:
    """Whether the file has a word for this canonical `body_style` code (KAN-1665). Stock asks it before it
    publishes a car whose body is a code of the reference list, so a code a platform admin adds to the list
    at run time is held back by a blocking condition instead of going out as its raw code."""

    return body_style in _AUFBAU_BY_BODY_STYLE

# Chosen once and kept (§4.3 rules 1 and 6): a change is an explicit,
# reviewed edit here, agreed with AutoScout24 first once the account is
# configured.
_FIELD_ORDER = (
    "Kundennummer",
    "FahrzeugNr",
    "VehicleType",
    "Marke",
    "Typ",
    "ModellBez",
    "Aufbau",
    "Aussenfarbe",
    "Fahrzeugart",
    "InvSetzJahr",
    "Kilometer",
    "Preis",
    "Ausstattung",
    "Zusatztitel",
    "Bemerkungen",
    "Zustandsbeschreibung",
    "Hauptbild",
    "Zusatzbilder",
)

# Not specified by AS24i; agreed at onboarding (KAN-925's open questions).
FEED_ENCODING = "utf-8"
FEED_LINE_ENDING = "\r\n"
TEXT_NEWLINE_REPLACEMENT = " "

_LINE_BREAKS = ("\r\n", "\r", "\n", "\x85", "\u2028", "\u2029")


def _sanitise(value: str | None) -> str:
    """One value made safe for one field of one record: the separator
    replaced, every line break turned into `TEXT_NEWLINE_REPLACEMENT`, a tab
    into a space, any other control character (C0, DEL, C1) dropped, the
    ends trimmed."""

    if not value:
        return ""
    text = value.replace(";", ",")
    for line_break in _LINE_BREAKS:
        text = text.replace(line_break, TEXT_NEWLINE_REPLACEMENT)
    text = text.replace("\t", " ")
    return "".join(ch for ch in text if not _is_control(ch)).strip()


def _is_control(ch: str) -> bool:
    return ch < " " or "\x7f" <= ch <= "\x9f"


def vehicle_type_for(listing: MarketplaceListing) -> str:
    """AutoScout24's vehicle type for the listing's canonical kind; a
    refused kind or one AutoScout24 has no code for is a listing error."""

    kind = listing.vehicle_kind
    if kind is None:
        return _VEHICLE_TYPE_UNKNOWN_KIND
    if marketplace_refuses_vehicle_kind(_PROVIDER_CODE, kind):
        raise MarketplaceListingError(
            stock_item_id=listing.stock_item_id, field="VehicleType",
            message=f"AutoScout24 does not take a {kind}: MotoScout24 is not connected.",
        )
    code = _VEHICLE_TYPE_BY_KIND.get(kind)
    if code is None:
        raise MarketplaceListingError(
            stock_item_id=listing.stock_item_id, field="VehicleType",
            message=f"No AutoScout24 vehicle type for the vehicle kind '{kind}'.",
        )
    return code


def _field_row(listing: MarketplaceListing, *, kundennummer: str) -> dict[str, str]:
    if not kundennummer:
        raise MarketplaceListingError(
            stock_item_id=listing.stock_item_id, field="Kundennummer",
            message="Connection has no config.kundennummer set.",
        )
    vehicle_type = vehicle_type_for(listing)
    if not _sanitise(listing.make):
        raise MarketplaceListingError(stock_item_id=listing.stock_item_id, field="Marke", message="Marke is required.")
    if not _sanitise(listing.model):
        raise MarketplaceListingError(stock_item_id=listing.stock_item_id, field="Typ", message="Typ is required.")
    if not listing.body_style:
        raise MarketplaceListingError(stock_item_id=listing.stock_item_id, field="Aufbau", message="Aufbau is required.")
    if not listing.exterior_colour:
        raise MarketplaceListingError(
            stock_item_id=listing.stock_item_id, field="Aussenfarbe", message="Aussenfarbe is required."
        )
    if listing.odometer_km is None:
        raise MarketplaceListingError(
            stock_item_id=listing.stock_item_id, field="Kilometer", message="Kilometer is required."
        )

    fahrzeugart = _FAHRZEUGART_BY_CONDITION.get(listing.condition)
    if fahrzeugart is None:
        raise MarketplaceListingError(
            stock_item_id=listing.stock_item_id, field="Fahrzeugart",
            message=f"No AS24i Fahrzeugart mapping for condition '{listing.condition}'.",
        )

    if listing.first_registration_date is not None:
        inv_setz_jahr = listing.first_registration_date.strftime("%d.%m.%Y")
    elif listing.condition == "new" and listing.model_year is not None:
        # §4.8.1: a new car, which may not be registered yet, sends its
        # model year instead. Only the real model year — never today's year
        # as a stand-in, which would be wrong data on a public listing.
        inv_setz_jahr = str(listing.model_year)
    else:
        raise MarketplaceListingError(
            stock_item_id=listing.stock_item_id, field="InvSetzJahr",
            message="InvSetzJahr is required — no first_registration_date and no model_year available.",
        )

    return {
        "Kundennummer": kundennummer,
        "FahrzeugNr": listing.stock_item_id,
        "VehicleType": vehicle_type,
        "Marke": _sanitise(listing.make),
        "Typ": _sanitise(listing.model),
        "ModellBez": _sanitise(listing.model_detail),
        "Aufbau": _sanitise(_AUFBAU_BY_BODY_STYLE.get(listing.body_style, listing.body_style)),
        "Aussenfarbe": _sanitise(listing.exterior_colour),
        "Fahrzeugart": fahrzeugart,
        "InvSetzJahr": inv_setz_jahr,
        "Kilometer": str(listing.odometer_km),
        "Preis": str(listing.price),
        # Mandatory, sent empty until the equipment mapping (KAN-925 PR-2).
        "Ausstattung": "",
        "Zusatztitel": _sanitise(listing.title),
        "Bemerkungen": _sanitise(listing.description),
        "Zustandsbeschreibung": _sanitise(listing.condition_text),
        # Empty until the picture delivery (KAN-925 PR-3b).
        "Hauptbild": "",
        "Zusatzbilder": "",
    }


def build_feed_file(listings: list[MarketplaceListing], *, kundennummer: str) -> bytes:
    """The complete `;`-delimited text file (§4.3): one header line of
    the field names, one line per listing, every field `;`-terminated even
    when empty (rule 4)."""

    rows = [_field_row(listing, kundennummer=kundennummer) for listing in listings]
    lines = [";".join(_FIELD_ORDER) + ";"]
    for row in rows:
        lines.append(";".join(row[name] for name in _FIELD_ORDER) + ";")
    return (FEED_LINE_ENDING.join(lines) + FEED_LINE_ENDING).encode(FEED_ENCODING)


class FtpClient(Protocol):
    """The subset of `ftplib.FTP` this adapter actually uses — a
    structural Protocol, not `ftplib.FTP` itself, so tests supply a
    hand-written fake with no real socket."""

    def storbinary(self, cmd: str, fp) -> str: ...
    def quit(self) -> str: ...


def build_real_ftp_client(*, host: str, username: str, password: str) -> FtpClient:
    import ftplib

    client = ftplib.FTP(host, timeout=30)
    client.login(user=username, passwd=password)
    return client


class AutoScout24Adapter:
    def __init__(
        self,
        *,
        db: Session,
        connection: IntegrationConnection,
        ftp_client_factory: Callable[[], FtpClient],
        actor_id: uuid.UUID | None,
        purpose: str,
    ) -> None:
        self._db = db
        self._connection = connection
        # A FACTORY, not a constructed client: opening the real FTP
        # connection (and resolving its password) only happens inside
        # transmit_feed, when there is actually something to send.
        # validate_listing never calls this — resolving this adapter
        # purely to validate (app.integration.public.resolve_adapter,
        # which does no logging/circuit-breaker work) must never open a
        # socket or touch a secret it doesn't end up using.
        self._ftp_client_factory = ftp_client_factory
        self._actor_id = actor_id
        self._purpose = purpose

    def validate_listing(self, listing: MarketplaceListing) -> None:
        _field_row(listing, kundennummer=self._connection.config.get("kundennummer", ""))

    def transmit_feed(self, listings: list[MarketplaceListing]) -> TransmissionResult:
        kundennummer = self._connection.config.get("kundennummer", "")
        payload = build_feed_file(listings, kundennummer=kundennummer)
        filename = self._connection.config.get("feedFilename", "autoscout24.txt")
        # A STABLE filename, not one per run (§4.3 point 5 allows any
        # extension/name, but full-delivery only makes sense against one
        # file AS24i keeps re-importing — a new name every run would leave
        # AS24i importing whichever file it last saw, never "replace with
        # this," which is the entire ADR-062 safety property this module
        # exists to preserve).
        def upload() -> None:
            ftp = self._ftp_client_factory()
            try:
                ftp.storbinary(f"STOR {filename}", io.BytesIO(payload))
            finally:
                ftp.quit()

        try:
            # KAN-486: one delivery is one request to AutoScout24 and one
            # call-log row.
            with provider_request("FtpUpload") as request:
                request.attempt(upload)
        except MarketplaceTransmissionError:
            raise
        except Exception as exc:
            # Any real transport/auth failure (ftplib's own error types,
            # a timeout, a plain connection error, ...) must surface as
            # MarketplaceTransmissionError — the ONE exception type
            # marketplace_transmission.py's own except clause recognises
            # as "delivery failed, mark everything FAILED and stop."
            # Letting the raw exception through instead would escape
            # unrecognised and propagate past that handler entirely.
            raise MarketplaceTransmissionError(f"AutoScout24 FTP transmission failed: {exc}") from exc
        return TransmissionResult(transmitted_count=len(listings))


def _build_real_adapter(
    db: Session, connection: IntegrationConnection, actor_id: uuid.UUID | None, purpose: str
) -> "AutoScout24Adapter":
    def ftp_client_factory() -> FtpClient:
        host = connection.config.get("ftpHost")
        username = connection.config.get("ftpUsername")
        if not host or not username:
            raise ValueError(f"Connection {connection.id} has no config.ftpHost/config.ftpUsername set.")
        password = secrets_backend.resolve_secret(connection_id=connection.id, slot=SecretSlot.PASSWORD.value)
        return build_real_ftp_client(host=host, username=username, password=password)

    return AutoScout24Adapter(
        db=db, connection=connection, ftp_client_factory=ftp_client_factory, actor_id=actor_id, purpose=purpose
    )


def _register() -> None:
    # Imported lazily, same reasoning as auto_i_dat_ident.py's own
    # _register(): nothing in adapters/ should import gateway.py at
    # module scope.
    from app.integration.services.gateway import register_adapter_factory

    # The registry's own factory type is written against ProviderAdapter
    # (vehicle-data adapters) — it is genuinely polymorphic at runtime
    # (services/marketplace_transmission.py casts the other direction,
    # back to MarketplaceAdapter, when consuming it), so this is the one
    # place that cast is unavoidable rather than a sign of a real type
    # error.
    factory = cast(Callable[[Session, IntegrationConnection, uuid.UUID | None, str], ProviderAdapter], _build_real_adapter)
    register_adapter_factory(_PROVIDER_CODE, factory)


_register()
