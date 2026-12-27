"""KAN-1705 (D-A-52): Nexotec staff working in a Betrieb read its Verwaltung and
none of its customer data — without a support session nobody at the dealer
allowed it and no log says it was read.

Staff pass the role and module gates of a Betrieb's routes, so the guard is on
what the answers carry: this walks every GET whose path starts with a Betrieb's
id (`/v1/dealerships/{…}/…`) and fails on a response model that carries a
contact — a field whose name holds a party's word (`contact`, `customer`, `supplier`, …: an id, a
label, a copy of the name), or the label of a reference to another context's record, which may be
built from a contact — unless the read is named below with its reason. It judges names, not values:
a contact's name under a field called otherwise is not seen (the review of KAN-1705 found the
planner's reference label that way). A read that hides the
contact from staff is named with the test that proves it; one still open is
named with its ticket, and leaves the list when that ticket is fixed.
"""

import re
import typing

from pydantic import BaseModel

from app.main import app
from tests.route_walk import api_routes

_BETRIEB_PATH = re.compile(r"^/v1/dealerships/\{[^}]+\}/")

# path -> why a staff session gets no contact from it.
_NAMED = {
    "/v1/dealerships/{dealership_id}/labour-rate-agreements": (
        "contactId and contactLabel are null for staff: "
        "tests/cross_context/test_kan1705_staff_read_no_agreement_contact.py"
    ),
    "/v1/dealerships/{dealership_id}/locations": (
        "contactPerson is the location's own person, typed by the Betrieb in Verwaltung, not a contact record"
    ),
    "/v1/dealerships/{dealership_id}/locations/{location_id}": (
        "contactPerson is the location's own person, typed by the Betrieb in Verwaltung, not a contact record"
    ),
    "/v1/dealerships/{dealership_id}/parts/suppliers": (
        "read from Contact by the token's group, which for staff is not the Betrieb's: an empty list"
    ),
    "/v1/dealerships/{dealership_id}/parts/suppliers/{contact_id}": (
        "read from Contact by the token's group, which for staff is not the Betrieb's: 404"
    ),
    "/v1/dealerships/{dealership_id}/parts/articles/{article_id}": (
        "OPEN, KAN-1711: the supplier's name and id copied onto the article reach staff"
    ),
    "/v1/dealerships/{dealership_id}/parts/without-order": (
        "OPEN, KAN-1711: the supplier's name and id copied onto the booking reach staff"
    ),
    "/v1/dealerships/{dealership_id}/planning/day": (
        "OPEN, KAN-1711: a workshop booking's reference label is «<order number> · <customer>» (Aftersales'"
        " appointment.reference_of) and reaches staff"
    ),
    "/v1/dealerships/{dealership_id}/publishing-profile": (
        "lead routing's recipient is a user or a role of the Betrieb, not a contact"
    ),
}


def _models(annotation) -> list[type[BaseModel]]:
    args = typing.get_args(annotation)
    if not args:
        return [annotation] if isinstance(annotation, type) and issubclass(annotation, BaseModel) else []
    return [model for arg in args for model in _models(arg)]


# Words a field holding a party's id, name or copy of its label is called by; and a reference to
# another context's record (`…ReferenceRead`: type, id and the owner's label), whose label can be
# built from a contact (the planner's booking names its order «AU-0001 · <customer>»).
_PARTY_WORDS = ("contact", "customer", "buyer", "keeper", "orderer", "recipient", "supplier")


def _carries_a_contact(model: type[BaseModel], name: str) -> bool:
    lowered = name.lower()
    if any(word in lowered for word in _PARTY_WORDS):
        return True
    return lowered == "label" and model.__name__.endswith("ReferenceRead")


def _contact_fields(model: type[BaseModel], seen: set, prefix: str = "") -> list[str]:
    if model in seen:
        return []
    seen.add(model)
    found = []
    for name, field in model.model_fields.items():
        if _carries_a_contact(model, name):
            found.append(prefix + name)
        for inner in _models(field.annotation):
            found += _contact_fields(inner, seen, f"{prefix}{name}.")
    return found


def _betrieb_reads() -> dict[str, list[str]]:
    reads = {}
    for path, route in api_routes(app.routes):
        if "GET" in route.methods and _BETRIEB_PATH.match(path):
            fields = [f for model in _models(route.response_model) for f in _contact_fields(model, set())]
            reads[path] = fields
    return reads


def test_no_betrieb_read_hands_staff_a_contact_unless_named():
    reads = _betrieb_reads()
    assert len(reads) > 50, "the walk saw too few routes: it would pass whatever they answer"

    unnamed = {path: fields for path, fields in reads.items() if fields and path not in _NAMED}

    assert unnamed == {}, (
        "These reads of a Betrieb carry a contact, which Nexotec staff may not read (D-A-52, KAN-1705): hide it "
        f"from a staff session, or name the read in _NAMED with the reason: {unnamed}"
    )


def test_every_named_read_still_exists_and_carries_a_contact():
    reads = _betrieb_reads()

    stale = sorted(path for path in _NAMED if not reads.get(path))

    assert stale == [], f"Named reads that no longer exist or carry no contact — take them off _NAMED: {stale}"
