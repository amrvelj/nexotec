"""Reusable field validators shared across entity schemas (Dealership today;
Contact/Vehicle reuse the same Swiss address/phone shape per the addendum).
"""

import datetime as dt
import re
from decimal import Decimal
from typing import Annotated, Any

from pydantic import AfterValidator, BeforeValidator, GetJsonSchemaHandler
from pydantic.json_schema import JsonSchemaValue
from pydantic_core import PydanticCustomError

from app.core.constants import CANTON_CODES
from app.core.errors import UnprocessableEntityError

_E164_RE = re.compile(r"^\+[1-9]\d{6,14}$")
_POSTAL_CODE_RE = re.compile(r"^\d{4}$")
# Swiss addresses routinely carry a letter suffix ("12a", "4B"). The Contact
# PRD source sheet said "only numbers allowed", which rejects real addresses
# — Contact PRD decision D-10 relaxes it to digits + optional short suffix.
# The separator is one plain space, never `\s` (KAN-778): `\s` also matched a
# newline or a tab, so «12\n» was stored and printed with a line break. The
# value is refused rather than stripped — a house number is never silently
# rewritten. [0-9], not \d: \d also matches other scripts' digits (KAN-197).
_HOUSE_NUMBER_RE = re.compile(r"^[0-9]{1,5} ?[A-Za-z]{0,3}$")
# Non-CH postal codes have no single shape (DE 5 digits, FR 5, IT 5, AT 4,
# LI 4, NL "1234 AB", UK alphanumeric). Validate only that it is plausible
# rather than inventing per-country rules we cannot maintain (D-11).
_FOREIGN_POSTAL_CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 \-]{1,11}$")
# ISO 3779: 17 chars, uppercase alphanumeric excluding I/O/Q (visually
# confusable with 1/0). No US NHTSA check-digit (FMVSS 115 position-9
# algorithm) — that's US-specific, not universally applicable to Swiss/EU
# VINs ("ISO 3779 check-digit where applicable" per the Swiss addendum).
# Malformed input is rejected outright, never silently normalized/uppercased.
_VIN_RE = re.compile(r"^[A-HJ-NPR-Z0-9]{17}$")

# Swiss UID (Unternehmens-Identifikationsnummer), format CHE-123.456.789.
# The 9th digit is a mod-11 check digit over the first 8 (Contact PRD D-16):
# weighted sum, remainder from 11; a computed check digit of 10 is never
# issued, and 11 maps to 0.
# [0-9], not \d: \d also matches other scripts' digits (full-width "１"), which
# would store a second spelling of the same UID past the unique index (KAN-197).
_UID_RE = re.compile(r"^CHE-[0-9]{3}\.[0-9]{3}\.[0-9]{3}$")
_UID_WEIGHTS = (5, 4, 3, 2, 7, 6, 5, 4)

# IBAN (ISO 13616): 2-letter country code, 2 check digits, up to 30 more
# alphanumerics — 15..34 characters once whitespace is stripped. Validity
# is the ISO 7064 mod-97 test (Contact PRD, Commercial Standing): move the
# first four characters to the end, map A..Z -> 10..35, the integer value
# mod 97 must equal 1. This is a *format* check only — an IBAN here is a
# payout destination for a refund or a trade-in, never a payment instrument
# Nexotec operates (ADR-037).
_IBAN_RE = re.compile(r"^[A-Z]{2}\d{2}[A-Z0-9]{11,30}$")

_DEFAULT_COUNTRY_CALLING_CODE = "41"


def uid_check_digit(first_eight: str) -> int | None:
    """Return the valid check digit for the first 8 UID digits, or None when
    the combination is unissuable (computed remainder yields 10). Exposed so
    tests and data-migration tooling can generate valid UIDs rather than
    hard-coding magic numbers.
    """

    total = sum(int(d) * w for d, w in zip(first_eight, _UID_WEIGHTS))
    check = 11 - (total % 11)
    if check == 10:
        return None
    return 0 if check == 11 else check


def normalise_phone(value: str | None) -> str:
    """Reduce a phone number to comparable digits so that '079 123 45 67',
    '+41791234567' and '0041791234567' all resolve to the same string
    (Contact PRD FR-01). Used for search and duplicate matching only —
    the stored value stays exactly as the caller supplied it in E.164.
    """

    digits = re.sub(r"\D", "", value or "")
    if not digits:
        return ""
    if digits.startswith("00"):
        return digits[2:]
    if digits.startswith("0"):
        return _DEFAULT_COUNTRY_CALLING_CODE + digits[1:]
    return digits


def _validate_canton(value: str) -> str:
    if value not in CANTON_CODES:
        raise ValueError(f"'{value}' is not a valid Swiss canton code.")
    return value


def _validate_e164_phone(value: str) -> str:
    if not _E164_RE.fullmatch(value):
        raise ValueError("Phone number must be in E.164 format, e.g. '+41791234567'.")
    return value


def _validate_postal_code(value: str) -> str:
    if not _POSTAL_CODE_RE.fullmatch(value):
        raise ValueError("Postal code must be 4 numeric digits.")
    return value


def validate_postal_code_for_country(value: str, country: str) -> str:
    """Postal-code rules depend on the country (D-11). Enforcing the Swiss
    4-digit rule unconditionally blocked cross-border contacts (DE/FR/IT/
    AT/LI), who are routine for Swiss dealerships near a border.
    """

    if country.upper() == "CH":
        return _validate_postal_code(value)
    if not _FOREIGN_POSTAL_CODE_RE.fullmatch(value):
        raise ValueError(f"'{value}' is not a plausible postal code for country '{country}'.")
    return value


def _validate_house_number(value: str) -> str:
    if not _HOUSE_NUMBER_RE.fullmatch(value):
        raise ValueError("House number must be digits with an optional short letter suffix, e.g. '42' or '12a'.")
    return value


def _validate_vin(value: str) -> str:
    if not _VIN_RE.fullmatch(value):
        raise ValueError(
            "VIN must be exactly 17 uppercase alphanumeric characters (excluding I, O, Q), no whitespace."
        )
    return value


def is_valid_vin(value: str | None) -> bool:
    """Non-raising companion to the `Vin` type — for callers that need to
    branch on VIN validity rather than reject a request (the legacy-vehicle
    migration classifies a malformed VIN as `rejected`, it does not 500)."""

    return value is not None and _VIN_RE.fullmatch(value) is not None


def iban_is_valid(value: str) -> bool:
    """Non-raising ISO 7064 mod-97 check over a whitespace-stripped,
    upper-cased IBAN. Exposed for callers that branch rather than reject."""

    compact = re.sub(r"\s", "", value or "").upper()
    if not _IBAN_RE.fullmatch(compact):
        return False
    rearranged = compact[4:] + compact[:4]
    digits = "".join(str(ord(ch) - 55) if ch.isalpha() else ch for ch in rearranged)
    return int(digits) % 97 == 1


def _validate_iban(value: str) -> str:
    compact = re.sub(r"\s", "", value).upper()
    if not iban_is_valid(compact):
        raise ValueError(
            "IBAN is not valid — it must be an ISO 13616 IBAN whose ISO 7064 mod-97 check passes, "
            "e.g. 'CH93 0076 2011 6238 5295 7'."
        )
    return compact


# QR-IBAN (SIX, Swiss QR-bill Implementation Guidelines §3.5.1): a Swiss or
# Liechtenstein IBAN whose institution identification (IID, positions 5–9)
# lies in 30000..31999. A QR-IBAN and a plain IBAN are not interchangeable
# — the QR-IBAN takes the 27-digit QR reference, the plain IBAN a creditor
# reference or none — so KAN-203 tells them apart on save, not on print.
_QR_IID_RANGE = range(30000, 32000)


def is_qr_iban(compact_iban: str) -> bool:
    """True when a (compact, upper-cased, mod-97-valid) CH/LI IBAN carries a
    QR-IID. A foreign IBAN is never a QR-IBAN."""

    if compact_iban[:2] not in ("CH", "LI") or len(compact_iban) != 21:
        return False
    return int(compact_iban[4:9]) in _QR_IID_RANGE


def _validate_plain_iban(value: str) -> str:
    compact = _validate_iban(value)
    if is_qr_iban(compact):
        raise ValueError(
            "This is a QR-IBAN (IID 30000–31999) — enter it as the QR-IBAN; the IBAN field takes the ordinary account IBAN."
        )
    return compact


def _validate_qr_iban(value: str) -> str:
    compact = _validate_iban(value)
    if not is_qr_iban(compact):
        raise ValueError(
            "This is not a QR-IBAN — a QR-IBAN is a Swiss IBAN whose institution number (positions 5–9) lies in 30000–31999."
        )
    return compact


def _validate_swiss_uid(value: str) -> str:
    normalised = value.strip().upper()
    if not _UID_RE.fullmatch(normalised):
        raise ValueError("UID must be in the format 'CHE-123.456.789'.")
    digits = normalised[4:].replace(".", "")
    expected = uid_check_digit(digits[:8])
    if expected is None or expected != int(digits[8]):
        raise ValueError(f"'{value}' is not a valid Swiss UID — the check digit does not match.")
    return normalised


def validate_swiss_uid(value: str) -> str:
    """The pure UID rule (format CHE-123.456.789, mod-11 check digit): the
    normalised value, or ValueError. Public for KAN-197: the dealership's UID
    is validated with the same function as a contact's, and the migration
    tooling's frozen copy is checked against it."""

    return _validate_swiss_uid(value)


# The VAT number is the UID with the official suffix in one of the three
# languages (D-A-22; Anto, 2026-10-17): "CHE-123.456.789 MWST" · "… TVA" ·
# "… IVA", stored as entered. The space is optional on input and always
# present after normalisation.
_VAT_NUMBER_RE = re.compile(r"^CHE-[0-9]{3}\.[0-9]{3}\.[0-9]{3} ?(MWST|TVA|IVA)$")


def _validate_swiss_vat_number(value: str) -> str:
    normalised = " ".join(value.strip().upper().split())
    match = _VAT_NUMBER_RE.fullmatch(normalised)
    if not match:
        raise ValueError("VAT number must be in the format 'CHE-123.456.789 MWST' (or TVA / IVA).")
    uid = _validate_swiss_uid(normalised[:15])
    return f"{uid} {match.group(1)}"


CantonCode = Annotated[str, AfterValidator(_validate_canton)]
E164Phone = Annotated[str, AfterValidator(_validate_e164_phone)]
Iban = Annotated[str, AfterValidator(_validate_iban)]
PlainIban = Annotated[str, AfterValidator(_validate_plain_iban)]
QrIban = Annotated[str, AfterValidator(_validate_qr_iban)]
HouseNumber = Annotated[str, AfterValidator(_validate_house_number)]
SwissPostalCode = Annotated[str, AfterValidator(_validate_postal_code)]
SwissUid = Annotated[str, AfterValidator(_validate_swiss_uid)]
SwissVatNumber = Annotated[str, AfterValidator(_validate_swiss_vat_number)]
Vin = Annotated[str, AfterValidator(_validate_vin)]


def normalise_vin(value: str) -> str:
    """KAN-244 (Anto, option A): upper-cased, every whitespace character
    removed — a VIN typed in lower case or pasted in groups is the same VIN.
    The one spelling rule: request bodies apply it through `NormalisedVin`,
    a read that takes a VIN as a query parameter calls it directly (KAN-355)."""

    return re.sub(r"\s", "", value).upper()


def _normalise_vin(value: Any) -> Any:
    """`NormalisedVin`'s before-validator: anything still wrong with the
    normalised value is left for `Vin` to refuse (422)."""

    if isinstance(value, str):
        return normalise_vin(value)
    return value


# A VIN a person typed: normalised first, then vehicle-mdm's own rule (17
# characters, uppercase letters and digits, never I, O or Q), so every
# lookup and every vehicle-mdm write compares one spelling (FR-V-15: one
# VIN, one car). The one type for every request field that carries a typed
# VIN — stock create (KAN-244), trade-in and valuation (KAN-331), the
# configuration (KAN-338). `Vin` itself still refuses an unnormalised
# value: it guards vehicle-mdm's own fields, which are never normalised.
NormalisedVin = Annotated[Vin, BeforeValidator(_normalise_vin)]


# KAN-1313: a Stammnummer is nine digits, stored without separators
# (`683535588`) and printed as the Fahrzeugausweis prints it (`683.535.588`).
# A person types it either way, so request bodies accept the dots and spaces
# of the printed form and store the nine digits: one spelling per car, the
# separators the search box removes (`app.vehicle.services.search`). A hyphen
# is not one of them here (the provider's parser also drops it): a person types
# the number as the Fahrzeugausweis prints it. Anything else is refused with a
# sentence that names the form. [0-9], not \d (KAN-197).
_STAMMNUMMER_RE = re.compile(r"^[0-9]{9}$")
_STAMMNUMMER_SEPARATORS_RE = re.compile(r"[.\s]")


def normalise_stammnummer(value: str) -> str:
    """The Stammnummer without the dots and spaces of its printed form."""

    return _STAMMNUMMER_SEPARATORS_RE.sub("", value)


def _normalise_stammnummer(value: Any) -> Any:
    if isinstance(value, str):
        return normalise_stammnummer(value)
    return value


def _validate_stammnummer(value: str) -> str:
    if not _STAMMNUMMER_RE.fullmatch(value):
        raise ValueError("Stammnummer must be nine digits, e.g. '123.456.789' or '123456789'.")
    return value


# The request type of every field that carries a typed Stammnummer.
NormalisedStammnummer = Annotated[str, BeforeValidator(_normalise_stammnummer), AfterValidator(_validate_stammnummer)]


# KAN-353 (Anto, 2026-10-18, option C): a car first registered before 1981
# can carry a chassis number that is not a 17-character VIN (ISO 3779 dates
# from 1981). The VIN field of a valuation and of a configuration accepts one
# — 1 to 17 letters and digits, I, O and Q included — only together with a
# first registration before this date. It is normalised as a VIN is
# (upper-cased, whitespace removed; other punctuation is refused), stored and
# printed that way — one spelling per car, never "as entered" (KAN-391, Anto,
# option A: "chassis number and VIN is the same") — and never
# finds, creates or links a vehicle-mdm record (ADR-045: one VIN, one car).
# Every other value is a VIN and keeps the strict rule.
PRE_ISO_VIN_CUTOFF = dt.date(1981, 1, 1)
_CHASSIS_NUMBER_RE = re.compile(r"^[A-Z0-9]{1,17}$")


def _validate_vin_or_chassis_number(value: str) -> str:
    if not _CHASSIS_NUMBER_RE.fullmatch(value):
        raise ValueError(
            "VIN must be exactly 17 uppercase alphanumeric characters (excluding I, O, Q); for a car first "
            "registered before 1981, a chassis number of 1 to 17 letters and digits."
        )
    return value


# The request type of a VIN field that may hold such a chassis number:
# normalised as `NormalisedVin` is, shape-checked here, and judged against the
# first registration by `require_vin_or_pre_1981_chassis_number` once the
# date is known (on an update, the stored one counts).
NormalisedVinOrChassisNumber = Annotated[
    str, BeforeValidator(_normalise_vin), AfterValidator(_validate_vin_or_chassis_number)
]


def is_chassis_number_spelling(value: str) -> bool:
    """The one stored spelling of a pre-1981 chassis number (KAN-353,
    KAN-391): 1 to 17 uppercase letters and digits — what
    `NormalisedVinOrChassisNumber` lets through. KAN-748's repair asks it of a
    value stored before KAN-338."""

    return bool(_CHASSIS_NUMBER_RE.fullmatch(value))


def is_chassis_number(value: str | None) -> bool:
    """A non-empty value that is not a valid VIN: a pre-1981 chassis number.
    Such a value is never looked up in vehicle-mdm by itself: since KAN-535 a
    bought car's record is found by the number together with its make
    (`vehicle.public.resolve_vehicle_mdm_by_chassis_number`)."""

    return bool(value) and not is_valid_vin(value)


def require_vin_or_pre_1981_chassis_number(vin: str | None, first_registration: dt.date | None) -> None:
    """422 `chassis_number_requires_pre_1981_registration` unless `vin` is
    empty, a valid VIN, or a chassis number with a first registration before
    1981-01-01 (KAN-353)."""

    if not is_chassis_number(vin):
        return
    if first_registration is not None and first_registration < PRE_ISO_VIN_CUTOFF:
        return
    raise UnprocessableEntityError(
        "Not a valid VIN. A chassis number that is not a 17-character VIN is accepted only for a car first "
        "registered before 1981 - enter that first registration.",
        details={"field": "vin", "reason": "chassis_number_requires_pre_1981_registration"},
    )


# KAN-827: a decimal request field takes a decimal string, never a JSON
# number. The JSON decoder reads a number as a float before pydantic makes a
# `Decimal` of it, so `99999999999999.99` arrives as `99999999999999.98`: a
# Rappen lost without an error (ADR-215). A string reaches `Decimal(str)`
# exactly. A JSON integer is refused as well, so a client meets one rule for
# every amount instead of learning which numbers happen to survive.
# `Field` constraints (`ge`, `max_digits`, `decimal_places`) still apply: the
# refusal runs before pydantic's own Decimal validation.
# A point may end or begin the figure ("12.", ".5"): an input mid-entry hands
# those over, and Decimal reads them exactly.
_DECIMAL_STRING_PATTERN = r"^-?([0-9]+(\.[0-9]*)?|\.[0-9]+)$"


_DECIMAL_STRING_RE = re.compile(_DECIMAL_STRING_PATTERN)


def _refuse_json_number(value: Any) -> Any:
    if isinstance(value, Decimal):
        return value
    if isinstance(value, str):
        # The pattern the schema advertises, enforced: no exponent, no
        # surrounding spaces, no thousands separator, one decimal point.
        if not _DECIMAL_STRING_RE.fullmatch(value):
            raise PydanticCustomError(
                "decimal_string_format",
                'A decimal amount is written as digits with an optional minus and one decimal point, e.g. "1234.50".',
            )
        return value
    raise PydanticCustomError(
        "decimal_string_type",
        'A decimal amount is sent as a string, e.g. "1234.50" - a JSON number passes through a float '
        "and can lose a Rappen.",
    )


class _DecimalStringSchema:
    """The OpenAPI shape of a `DecimalStr`: a string only, so `schema.d.ts`
    types it `string`. Pydantic's own Decimal schema is `anyOf: [number,
    string]`; its number branch (which carries `minimum` and the like) is
    dropped, and the string branch gets the decimal pattern."""

    def __get_pydantic_json_schema__(self, core_schema: Any, handler: GetJsonSchemaHandler) -> JsonSchemaValue:
        handler(core_schema)
        return {"type": "string", "format": "decimal", "pattern": _DECIMAL_STRING_PATTERN}


DecimalStr = Annotated[Decimal, BeforeValidator(_refuse_json_number), _DecimalStringSchema()]


# KAN-1111: a Kontrollschild typed outside the plate register (a valuation's
# plate, a configuration's) is kept in the register's one spelling when it is
# a Swiss plate — the canton, a space, 1 to 6 digits without a leading zero:
# «ZH 348117», as `vehicle/services/plate.py::normalise_kontrollschild`
# stores it and the SPA's `shared/plate.ts::formatPlate` prints it. Anything
# else (a foreign or trade plate) is kept as typed, trimmed: the register is
# the place that refuses, never a valuation.
_SWISS_PLATE_RE = re.compile(r"^([A-Z]{2})([1-9]\d{0,5})$")


def compact_plate(value: str) -> str:
    """The plate without case, spaces, dots or dashes — what two spellings of
    one plate share («zh-348 117» and «ZH 348117» → «ZH348117»)."""

    return re.sub(r"[\s.\-]", "", value.upper())


def normalise_plate_spelling(value: str | None) -> str | None:
    if value is None:
        return None
    typed = value.strip()
    match = _SWISS_PLATE_RE.fullmatch(compact_plate(typed))
    if match and match.group(1) in CANTON_CODES:
        return f"{match.group(1)} {match.group(2)}"
    return typed or None
