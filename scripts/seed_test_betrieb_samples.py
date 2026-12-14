"""The sample records of the test Betrieb (KAN-962 PR-4, ADR-310 as amended): its contacts, customer
cars, a trade-in valuation, stock cars, an open offer and a confirmed contract, written through the
application's own API by `seed_test_betrieb.py`, signed in as the Geschäftsführer, once the setup
checklist is complete but for the starting sets.

A module of its own beside the seed (the source-file limit, KAN-617), imported by it as a sibling,
as `python scripts/seed_test_betrieb.py` finds it. It holds no request client and no session of its
own: every request goes through the seed's (`Api`), and it reads nothing of another context but
through its `public` door (ADR-047: here vehicle's, for the catalogue).

- **What.** Four contacts (Laura Muster and Marc Exemple, who writes in French; the fleet customer
  Beispiel Logistik AG; the importer Muster Import AG, a supplier), three customer cars with a plate
  and an owner, Marc Exemple's car valued by hand for a part-exchange, four stock cars with prices -
  one ordered and not yet bought (pipeline), a demonstration car and a used car bought from the
  importer, and a new car bought and reserved for Beispiel Logistik AG by a confirmed contract - and
  Laura Muster's open offer for the used car, owned by the seller. Nothing is sold: the invoice that
  takes a car out of stock comes with a delivery of events, which the seed never makes.
- **The cars' make and model** (Anto, 2026-12-14) come from the catalogue the platform already
  holds: the first passenger car of each model group, the brands in turn, as ids and model years
  through `vehicle.public` - variant master data, global under auto-i-dat's written permission and
  readable by every Betrieb with or without a contract (ADR-013, ADR-075), stored by other Betriebe's
  lookups. This Betrieb looks no car up, opens no browse and uses no licensed detail (options,
  colours, images); nothing printed names a car of the catalogue. Where the catalogue holds none (a
  local database), the stock cars and the valuation are named by hand, and the customer cars carry
  no make and model: a vehicle record takes them from the catalogue only (KAN-949).
- **Once.** Each record is found by its key - a contact by its e-mail address, a car by its VIN, an
  offer and a contract by their customer and car - and written once: what the Betrieb has since done
  with it stands, an ended plate or owner included; a step the seed left half done is finished. The
  two first halves of a two-step write (a configuration before its stock car or valuation, an empty
  offer before it is filled in) carry an `Idempotency-Key` made of the request, as the screens send
  one, so a run within a day that sends the same request takes up the half it left. One left longer,
  or one whose request has changed since (the catalogue grew and gives the car another variant), is
  what the screens leave too: a configuration no host took is purged after 30 days (KAN-270).
- **Invented.** People and companies at an address under .example (no mail reaches anybody) and no
  telephone number (one could be somebody's); VINs «NXTKAN962…», a car no manufacturer built. The
  plates are invented too, so a real car may carry the same number; nothing of its holder is stored.
"""

import datetime as dt
from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy.orm import Session

from app.core.relative_dates import today_in_session_zone
from app.vehicle.public import CatalogueVariantPick, catalogue_variants_across_brands


class Api(Protocol):
    """The seed's client, signed in as the Geschäftsführer: a status other than `ok` is a refusal
    (`seed_test_betrieb._Refused`), and `once` names a request sent with an `Idempotency-Key`."""

    def call(
        self, step: str, method: str, path: str, *, ok: int = 200, once: str | None = None, **request: Any
    ) -> Any: ...

    def find(self, step: str, path: str) -> Any | None: ...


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


def catalogue_cars(db: Session) -> list[CatalogueVariantPick]:
    """The passenger cars the sample cars are matched to, in the order they are given out: only those
    whose model years have begun by the year of the earliest day a sample car may be registered on
    (the first purchase), so no car is registered before it is built. Empty where the catalogue holds
    none."""

    first_purchase = max(spec.bought[0] for spec in STOCK_CARS if spec.bought)
    earliest = today_in_session_zone()[0] - dt.timedelta(days=first_purchase)
    return catalogue_variants_across_brands(db, vehicle_kind="passenger_car", begun_by_year=earliest.year)


def _registered(preferred: dt.date, car: CatalogueVariantPick | None, latest: dt.date) -> dt.date:
    """The first registration: the preferred date, moved into the catalogue car's model years where it
    lies outside them, and never after `latest` (today, or the day a stock car was bought)."""

    year = preferred.year
    if car is not None and car.model_year_from is not None:
        year = max(year, car.model_year_from)
    if car is not None and car.model_year_to is not None:
        year = min(year, car.model_year_to)
    return min(preferred.replace(year=year), latest)


def _configuration(variant_id: object | None, by_hand: TypedCar, mode: str, **observed: Any) -> dict[str, Any]:
    """A configuration body as the configurator sends it: the catalogue car, chosen from the catalogue,
    or the car named by hand."""

    if variant_id is not None:
        chosen: dict[str, Any] = {
            "source": "provider",
            "matchMethod": "catalogue_browse",
            "catalogueVariantId": str(variant_id),
        }
    else:
        chosen = by_hand.configuration()
    return {**chosen, "mode": mode, **{key: value for key, value in observed.items() if value is not None}}


def _one(items: list[dict[str, Any]], **match: Any) -> dict[str, Any] | None:
    return next((item for item in items if all(item.get(key) == value for key, value in match.items())), None)


def _sample_contacts(api: Api) -> dict[str, dict[str, Any]]:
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
    api: Api, contacts: dict[str, dict[str, Any]], catalogue: list[CatalogueVariantPick | None]
) -> dict[str, dict[str, Any]]:
    """Each customer car: the record (matched to a catalogue car where there is one), its plate, its
    owner. A plate or an owner the car ever had - the seed's, ended or not - is left as it stands. By
    VIN."""

    today = today_in_session_zone()[0]
    cars: dict[str, dict[str, Any]] = {}
    for spec, car in zip(CUSTOMER_CARS, catalogue, strict=True):
        owner = contacts[spec.owner]
        registered = _registered(spec.registered, car, today)
        body: dict[str, Any] = {"vin": spec.vin, "firstRegistrationDate": registered.isoformat()}
        if car is not None:
            body["catalogueVariantId"] = str(car.variant_id)
        answer = api.call(f"Adding the car {spec.vin}", "POST", "/v1/vehicle-mdm", json=body)
        vehicle = answer["vehicle"]
        if answer["created"]:
            named = "matched to the catalogue" if vehicle["catalogueVariantId"] else "the catalogue holds no car"
            print(f"Added the customer car {vehicle['vehicleNumber']} ({named}).")
        if vehicle["firstRegistrationDate"]:  # the car's own, should a later catalogue give another
            registered = dt.date.fromisoformat(vehicle["firstRegistrationDate"])
        if not api.call(f"Reading the plates of {spec.vin}", "GET", f"/v1/vehicle-mdm/{vehicle['id']}/plates"):
            plate = api.call(
                f"Adding the plate of {spec.vin}",
                "POST",
                f"/v1/vehicle-mdm/{vehicle['id']}/plates",
                ok=201,
                json={"plate": spec.plate, "canton": spec.canton, "validFrom": registered.isoformat()},
            )
            print(f"Gave {vehicle['vehicleNumber']} the plate {plate['plate']}.")
        owned = api.call(
            f"Reading the cars of {owner['contactNumber']}",
            "GET",
            f"/v1/contacts/{owner['id']}/vehicles",
            params={"include_closed": "true"},
        )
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


def _trade_in(api: Api, contacts: dict[str, dict[str, Any]], cars: dict[str, dict[str, Any]]) -> None:
    """Marc Exemple's car valued for a part-exchange: its record configuration, as identifying it
    makes one, and the valuation by hand."""

    spec = next(car for car in CUSTOMER_CARS if car.vin == TRADE_IN["vin"])
    vehicle, owner = cars[spec.vin], contacts[spec.owner]
    valuations = api.call("Searching for the trade-in valuation", "GET", "/v1/valuations", params={"q": spec.vin})
    if _one(valuations["items"], vehicleVin=spec.vin) is not None:
        return
    configuration = api.find(
        f"Reading the configuration of {spec.vin}", f"/v1/vehicle-mdm/{vehicle['id']}/configuration"
    )
    if configuration is None:
        configuration = api.call(
            f"Recording the configuration of {spec.vin}",
            "POST",
            "/v1/configurations",
            ok=201,
            once=f"configuration:{spec.vin}",
            json=_configuration(
                vehicle["catalogueVariantId"],
                spec.by_hand,
                "record",
                vin=spec.vin,
                firstRegistrationDate=vehicle["firstRegistrationDate"],
                mileageKm=TRADE_IN["mileageKm"],
                licencePlate=f"{spec.canton} {spec.plate}",
            ),
        )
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
    api: Api, supplier: dict[str, Any], location_id: str, catalogue: list[CatalogueVariantPick | None]
) -> dict[str, dict[str, Any]]:
    """Each stock car: its configuration, the car in stock with its prices, and its purchase from the
    importer where it is bought. By key."""

    today = today_in_session_zone()[0]
    stock: dict[str, dict[str, Any]] = {}
    for spec, car in zip(STOCK_CARS, catalogue, strict=True):
        found = api.call(
            f"Searching for the stock car {spec.vin}", "GET", "/v1/inventory/stock-items", params={"q": spec.vin}
        )
        item = _one(found["items"], vin=spec.vin)
        bought_on = today - dt.timedelta(days=spec.bought[0]) if spec.bought else today
        registered = _registered(spec.registered, car, bought_on) if spec.registered else None
        if item is None:
            configuration = api.call(
                f"Configuring the stock car {spec.vin}",
                "POST",
                "/v1/configurations",
                ok=201,
                once=f"configuration:{spec.vin}",
                json=_configuration(
                    car.variant_id if car else None,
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
            item = api.call(
                f"Booking the purchase of {spec.vin}",
                "POST",
                f"/v1/inventory/stock-items/{item['id']}/purchase",
                json={
                    "supplierContactId": supplier["id"],
                    "supplierIsVatRegistered": True,
                    "purchasePrice": spec.bought[1],
                    "purchaseDate": bought_on.isoformat(),
                },
                headers={"If-Match": str(item["version"])},
            )
            print(f"Booked the purchase of {item['stockNumber']} from {supplier['contactNumber']}.")
        stock[spec.key] = item
    return stock


def _open_offer(api: Api, customer: dict[str, Any], car: dict[str, Any], seller_id: str) -> dict[str, Any] | None:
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
        offer = api.call(
            "Starting the sample offer",
            "POST",
            "/v1/sales/offers",
            ok=201,
            once=f"offer:{customer['id']}:{car['id']}",
        )
        offer = api.call(
            "Filling in the sample offer",
            "PATCH",
            f"/v1/sales/offers/{offer['id']}",
            json={
                "contactId": customer["id"],
                "vehicleSource": "stock",
                "stockItemId": car["id"],
                "ownerUserId": seller_id,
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


def _signed_contract(api: Api, customer: dict[str, Any], car: dict[str, Any], seller_id: str) -> None:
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
        offer = _open_offer(api, customer, car, seller_id)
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


def add_sample_records(api: Api, location_id: str, seller_id: str, catalogue: list[CatalogueVariantPick]) -> None:
    """The sample records, each written once (the module's docstring says how)."""

    if not catalogue:
        print("The catalogue holds no passenger car: the sample cars are named by hand.")
    needed = len(CUSTOMER_CARS) + len(STOCK_CARS)
    picked: list[CatalogueVariantPick | None] = [
        catalogue[i % len(catalogue)] if catalogue else None for i in range(needed)
    ]
    contacts = _sample_contacts(api)
    cars = _customer_cars(api, contacts, picked[: len(CUSTOMER_CARS)])
    _trade_in(api, contacts, cars)
    stock = _stock_cars(api, contacts["importer"], location_id, picked[len(CUSTOMER_CARS) :])
    _open_offer(api, contacts[OPEN_OFFER[0]], stock[OPEN_OFFER[1]], seller_id)
    _signed_contract(api, contacts[SIGNED_CONTRACT[0]], stock[SIGNED_CONTRACT[1]], seller_id)
