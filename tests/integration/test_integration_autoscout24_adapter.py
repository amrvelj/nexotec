"""KAN-27 (WP-7, ADR-062), KAN-925: the AutoScout24 (AS24i v34.0) adapter —
the one marketplace channel with a specification on file. The field names
and codes below are the specification's (§4.8); its wording is never
quoted (the repository is public).
"""

import datetime as dt
from decimal import Decimal

import pytest

from app.integration.adapters.autoscout24 import (
    _AUFBAU_BY_BODY_STYLE,
    AutoScout24Adapter,
    _field_row,
    build_feed_file,
)
from app.integration.adapters.marketplace_base import (
    MarketplaceListing,
    MarketplaceListingError,
    MarketplaceTransmissionError,
)


def _listing(**overrides) -> MarketplaceListing:
    defaults = {
        "stock_item_id": "11111111-1111-1111-1111-111111111111",
        "make": "Volkswagen",
        "model": "Golf GTI",
        "body_style": "Kombi",
        "condition": "used",
        "exterior_colour": "Blau metallic",
        "odometer_km": 42000,
        "price": Decimal("19900.00"),
        "first_registration_date": dt.date(2021, 3, 1),
        "model_year": None,
        "image_urls": [],
    }
    defaults.update(overrides)
    return MarketplaceListing(**defaults)


class FakeFtpClient:
    def __init__(self):
        self.stored: list[tuple[str, bytes]] = []
        self.quit_called = False

    def storbinary(self, cmd: str, fp) -> str:
        self.stored.append((cmd, fp.read()))
        return "226 Transfer complete"

    def quit(self) -> str:
        self.quit_called = True
        return "221 Goodbye"


# --- _field_row / build_feed_file (§4.8.1 mandatory fields) ----------------


def test_field_row_maps_every_field():
    row = _field_row(_listing(), kundennummer="EFAG-042")
    assert row == {
        "Kundennummer": "EFAG-042",
        "FahrzeugNr": "11111111-1111-1111-1111-111111111111",
        "VehicleType": "10",
        "Marke": "Volkswagen",
        "Typ": "Golf GTI",
        "ModellBez": "",
        "Aufbau": "Kombi",
        "Aussenfarbe": "Blau metallic",
        "Fahrzeugart": "Occasion",
        "InvSetzJahr": "01.03.2021",
        "Kilometer": "42000",
        "Preis": "19900.00",
        "Ausstattung": "",
        "Zusatztitel": "",
        "Bemerkungen": "",
        "Zustandsbeschreibung": "",
        "Hauptbild": "",
        "Zusatzbilder": "",
    }


# --- KAN-925: make, model, designation, vehicle type, texts ----------------


def test_a_multi_word_make_goes_whole_with_its_model_and_designation():
    listing = _listing(make="Alfa Romeo", model="Giulia", model_detail="2.0 Veloce Q4")
    row = _field_row(listing, kundennummer="EFAG-042")
    assert (row["Marke"], row["Typ"], row["ModellBez"]) == ("Alfa Romeo", "Giulia", "2.0 Veloce Q4")


@pytest.mark.parametrize(
    "kind,expected", [("passenger_car", "10"), ("light_commercial", "20"), (None, "10")]
)
def test_vehicle_type_follows_the_canonical_vehicle_kind(kind, expected):
    row = _field_row(_listing(vehicle_kind=kind), kundennummer="EFAG-042")
    assert row["VehicleType"] == expected


def test_a_motorcycle_is_refused_until_motoscout24_is_connected():
    with pytest.raises(MarketplaceListingError) as exc:
        _field_row(_listing(vehicle_kind="motorcycle"), kundennummer="EFAG-042")
    assert exc.value.field == "VehicleType"


def test_a_kind_autoscout24_has_no_code_for_is_refused_by_name():
    with pytest.raises(MarketplaceListingError) as exc:
        _field_row(_listing(vehicle_kind="spaceship"), kundennummer="EFAG-042")
    assert exc.value.field == "VehicleType"


@pytest.mark.parametrize("field,overrides", [("Marke", {"make": ""}), ("Typ", {"model": "  "})])
def test_a_listing_naming_no_make_or_no_model_is_refused_by_field(field, overrides):
    with pytest.raises(MarketplaceListingError) as exc:
        _field_row(_listing(**overrides), kundennummer="EFAG-042")
    assert exc.value.field == field


def test_the_three_public_texts_are_sent_and_the_dealers_remark_is_not_a_column():
    listing = _listing(
        title="Erstbesitz, Service neu", description="Gepflegtes Fahrzeug.", condition_text="Kleiner Kratzer hinten."
    )
    row = _field_row(listing, kundennummer="EFAG-042")
    assert row["Zusatztitel"] == "Erstbesitz, Service neu"
    assert row["Bemerkungen"] == "Gepflegtes Fahrzeug."
    assert row["Zustandsbeschreibung"] == "Kleiner Kratzer hinten."
    assert not any("ndlerbemerkungen" in name for name in row)
    header = build_feed_file([], kundennummer="EFAG-042").decode("utf-8")
    assert "ndlerbemerkungen" not in header


@pytest.mark.parametrize("line_break", ["\r\n", "\r", "\n", "\x85", "\u2028", "\u2029"])
def test_every_line_break_in_a_text_becomes_a_space_so_one_car_stays_one_line(line_break):
    listing = _listing(description=f"Erste Zeile{line_break}Zweite Zeile")
    row = _field_row(listing, kundennummer="EFAG-042")
    assert row["Bemerkungen"] == "Erste Zeile Zweite Zeile"
    lines = build_feed_file([listing], kundennummer="EFAG-042").decode("utf-8").split("\r\n")
    assert lines[-1] == "" and len(lines) == 3


def test_a_separator_in_a_text_never_shifts_the_columns_and_control_characters_are_dropped():
    listing = _listing(title="Top; Zustand\x07\x7f", description="A\tB; C\x00\x9b\x80")
    row = _field_row(listing, kundennummer="EFAG-042")
    assert row["Zusatztitel"] == "Top, Zustand"
    assert row["Bemerkungen"] == "A B, C"
    header, line, _ = build_feed_file([listing], kundennummer="EFAG-042").decode("utf-8").split("\r\n")
    assert line.count(";") == header.count(";")


def test_the_header_is_the_fixed_column_order():
    header = build_feed_file([], kundennummer="EFAG-042").decode("utf-8").split("\r\n")[0]
    assert header == (
        "Kundennummer;FahrzeugNr;VehicleType;Marke;Typ;ModellBez;Aufbau;Aussenfarbe;Fahrzeugart;"
        "InvSetzJahr;Kilometer;Preis;Ausstattung;Zusatztitel;Bemerkungen;Zustandsbeschreibung;"
        "Hauptbild;Zusatzbilder;"
    )


@pytest.mark.parametrize(
    "condition,expected",
    [("new", "Neu"), ("used", "Occasion"), ("demo", "Vorführmodell"), ("tagesz", "Tageszulassung")],
)
def test_fahrzeugart_maps_every_stock_item_condition(condition, expected):
    listing = _listing(condition=condition, first_registration_date=dt.date(2020, 1, 1))
    row = _field_row(listing, kundennummer="EFAG-042")
    assert row["Fahrzeugart"] == expected


def test_new_car_with_no_first_registration_uses_the_real_model_year():
    # §4.8.1: a new car without a first registration sends its model year
    # instead — only a real one, never a fabricated stand-in.
    listing = _listing(condition="new", first_registration_date=None, model_year=2026)
    row = _field_row(listing, kundennummer="EFAG-042")
    assert row["InvSetzJahr"] == "2026"


def test_new_car_with_no_first_registration_and_no_model_year_is_a_listing_error():
    # No fabricated "today's year" fallback — a made-up InvSetzJahr would
    # be silently wrong data on a public listing, worse than refusing to
    # publish it. In production MarketplaceListing.model_year is always
    # None today (StockItem has no model-year field yet), so a NEW car
    # with no first_registration_date genuinely cannot publish until that
    # follow-up lands — disclosed, not silently guessed around.
    listing = _listing(condition="new", first_registration_date=None, model_year=None)
    with pytest.raises(MarketplaceListingError, match="InvSetzJahr"):
        _field_row(listing, kundennummer="EFAG-042")


def test_used_car_with_no_first_registration_is_a_listing_error():
    listing = _listing(condition="used", first_registration_date=None)
    with pytest.raises(MarketplaceListingError, match="InvSetzJahr"):
        _field_row(listing, kundennummer="EFAG-042")


def test_missing_kundennummer_is_a_listing_error():
    with pytest.raises(MarketplaceListingError, match="Kundennummer"):
        _field_row(_listing(), kundennummer="")


def test_missing_aufbau_is_a_listing_error():
    with pytest.raises(MarketplaceListingError, match="Aufbau"):
        _field_row(_listing(body_style=None), kundennummer="EFAG-042")


def test_missing_aussenfarbe_is_a_listing_error():
    with pytest.raises(MarketplaceListingError, match="Aussenfarbe"):
        _field_row(_listing(exterior_colour=""), kundennummer="EFAG-042")


def test_missing_odometer_is_a_listing_error():
    # A missing/cleared odometer reading must fail validation the same
    # way a missing colour does — never silently transmit "0 km".
    with pytest.raises(MarketplaceListingError, match="Kilometer"):
        _field_row(_listing(odometer_km=None), kundennummer="EFAG-042")


def test_semicolon_in_free_text_is_sanitised_never_reaches_the_delimiter():
    # §4.3 rule 3: the separator may not appear inside a value.
    listing = _listing(make="Mercedes; Benz")
    row = _field_row(listing, kundennummer="EFAG-042")
    assert ";" not in row["Marke"]
    assert row["Marke"] == "Mercedes, Benz"


def test_embedded_newline_in_free_text_is_sanitised_never_breaks_the_record_delimiter():
    # The file's own record separator is CRLF (build_feed_file joins rows
    # on "\r\n") — an embedded newline in free text would otherwise split
    # one logical row into two physical lines.
    listing = _listing(body_style="Kombi\nExtra line", make="VW\rW")
    row = _field_row(listing, kundennummer="EFAG-042")
    assert "\n" not in row["Aufbau"]
    assert "\r" not in row["Marke"]


def test_build_feed_file_is_a_header_row_plus_one_semicolon_terminated_row_per_listing():
    payload = build_feed_file([_listing()], kundennummer="EFAG-042")
    text = payload.decode("utf-8")
    lines = text.strip("\r\n").split("\r\n")
    assert len(lines) == 2
    assert lines[0].startswith("Kundennummer;FahrzeugNr;")
    assert lines[0].endswith(";")
    assert lines[1].endswith(";")
    assert "EFAG-042" in lines[1]


def test_build_feed_file_with_one_bad_listing_raises_before_any_row_is_built_for_the_others():
    # The whole file build fails atomically — never a file with N-1 rows
    # silently missing the bad one (that would unpublish it at AS24i).
    good = _listing()
    bad = _listing(stock_item_id="22222222-2222-2222-2222-222222222222", exterior_colour="")
    with pytest.raises(MarketplaceListingError):
        build_feed_file([good, bad], kundennummer="EFAG-042")


def test_build_feed_file_with_zero_listings_is_still_a_valid_header_only_file():
    # AS24i's own full-delivery semantics: a delivery with nothing
    # published is a legitimate "delete everything" file, not a no-op.
    payload = build_feed_file([], kundennummer="EFAG-042")
    text = payload.decode("utf-8")
    lines = text.strip("\r\n").split("\r\n")
    assert len(lines) == 1
    assert lines[0].startswith("Kundennummer;")


# --- AutoScout24Adapter (FTP transport) -------------------------------------


class _FakeConnection:
    def __init__(self, config):
        self.config = config
        self.id = "connection-1"


def test_transmit_feed_uploads_via_storbinary_to_a_stable_filename():
    ftp = FakeFtpClient()
    connection = _FakeConnection({"kundennummer": "EFAG-042"})
    adapter = AutoScout24Adapter(db=None, connection=connection, ftp_client_factory=lambda: ftp, actor_id=None, purpose="test")

    result = adapter.transmit_feed([_listing()])

    assert result.transmitted_count == 1
    assert len(ftp.stored) == 1
    cmd, payload = ftp.stored[0]
    assert cmd == "STOR autoscout24.txt"
    assert b"EFAG-042" in payload
    assert ftp.quit_called is True


def test_transmit_feed_uses_the_configured_feed_filename_when_set():
    ftp = FakeFtpClient()
    connection = _FakeConnection({"kundennummer": "EFAG-042", "feedFilename": "efag_stock.txt"})
    adapter = AutoScout24Adapter(db=None, connection=connection, ftp_client_factory=lambda: ftp, actor_id=None, purpose="test")

    adapter.transmit_feed([_listing()])

    assert ftp.stored[0][0] == "STOR efag_stock.txt"


def test_transmit_feed_quits_the_ftp_session_even_if_storbinary_raises():
    class RaisingFtpClient(FakeFtpClient):
        def storbinary(self, cmd, fp):
            raise ConnectionError("boom")

    ftp = RaisingFtpClient()
    connection = _FakeConnection({"kundennummer": "EFAG-042"})
    adapter = AutoScout24Adapter(db=None, connection=connection, ftp_client_factory=lambda: ftp, actor_id=None, purpose="test")

    with pytest.raises(MarketplaceTransmissionError, match="boom"):
        adapter.transmit_feed([_listing()])
    assert ftp.quit_called is True


def test_a_raw_transport_error_is_wrapped_never_left_to_propagate_as_is():
    # marketplace_transmission.py's own except clause only recognises
    # MarketplaceTransmissionError (and the gateway's own errors) — a raw
    # ftplib/connection error escaping unwrapped would fall through
    # uncaught instead of marking the affected rows FAILED.
    class TimingOutFtpClient(FakeFtpClient):
        def storbinary(self, cmd, fp):
            raise TimeoutError("connection timed out")

    ftp = TimingOutFtpClient()
    connection = _FakeConnection({"kundennummer": "EFAG-042"})
    adapter = AutoScout24Adapter(db=None, connection=connection, ftp_client_factory=lambda: ftp, actor_id=None, purpose="test")

    with pytest.raises(MarketplaceTransmissionError):
        adapter.transmit_feed([_listing()])


def test_validate_listing_raises_without_ever_constructing_the_ftp_client():
    factory_calls = []

    def ftp_client_factory():
        factory_calls.append(1)
        return FakeFtpClient()

    connection = _FakeConnection({"kundennummer": "EFAG-042"})
    adapter = AutoScout24Adapter(db=None, connection=connection, ftp_client_factory=ftp_client_factory, actor_id=None, purpose="test")

    with pytest.raises(MarketplaceListingError):
        adapter.validate_listing(_listing(exterior_colour=""))
    # No FTP connection was ever opened just to validate.
    assert factory_calls == []


# --- Aufbau (KAN-1310): the canonical body code in AutoScout24's words ---------------------

# The `body_style` list as the platform ships it.
_AUFBAU = {
    "sedan": "Limousine",
    "hatchback": "Limousine",
    "suv": "SUV",
    "estate": "Kombi",
    "convertible": "Cabriolet",
    "coupe": "Coupé",
    "van": "Van",
    "pickup": "Pick-up",
}


@pytest.mark.parametrize(
    ("body_style", "aufbau"),
    [*_AUFBAU.items(), ("Kastenwagen lang", "Kastenwagen lang")],  # the own text of a car without a configuration
)
def test_a_body_code_goes_out_as_a_word_and_a_typed_text_as_typed(body_style, aufbau):
    assert _field_row(_listing(body_style=body_style), kundennummer="EFAG-042")["Aufbau"] == aufbau


def test_every_shipped_body_style_has_its_aufbau():
    assert _AUFBAU_BY_BODY_STYLE == _AUFBAU
