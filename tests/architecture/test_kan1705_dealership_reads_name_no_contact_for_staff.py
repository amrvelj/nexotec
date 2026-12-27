"""KAN-1705 (D-A-52): Nexotec staff working in a Betrieb read its Verwaltung and
none of its customer data — without a support session nobody at the dealer
allowed it and no log says it was read.

A Betrieb's **work** — articles, suppliers, «Teile ohne Auftrag», the planner — is shut to staff as a
whole by the module gate (KAN-1711, ADR-NEW-1711): `shut_to_staff` reads that off the route, so a new
one is judged by itself and none is named here. Every other route below a Betrieb's id
(`/v1/dealerships/{…}/…`) staff pass by its role gates, so there the guard is on what the answers
carry: this walks them, reads and writes alike, and fails on a response model that carries a
contact — a field whose name holds a party's word (`contact`, `customer`, `supplier`, …: an id, a
label, a copy of the name), or the label of a reference to another context's record, which may be
built from a contact — unless the route, or the field, is named below with its reason. It judges
names, not values: a contact's name under a field called otherwise is not seen (the review of
KAN-1705 found the planner's reference label that way; KAN-1720). A route that hides the contact from
staff is named with the test that proves it; one still open would be named with its ticket.
"""

import typing
from collections.abc import Iterable
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.core.permissions import ModuleCode, require_administration_entitlement, require_entitlement
from app.main import app
from tests.route_walk import api_routes
from tests.staff_gate_walk import names_a_betrieb, shut_to_staff

# path -> why a staff session gets no contact from it.
_NAMED = {
    "/v1/dealerships/{dealership_id}/labour-rate-agreements": (
        "contactId and contactLabel are null for staff: "
        "tests/cross_context/test_kan1705_staff_read_no_agreement_contact.py"
    ),
    "/v1/dealerships/{dealership_id}/labour-rate-agreements/{agreement_id}/withdraw": (
        "contactId and contactLabel are null for staff: "
        "tests/cross_context/test_kan1705_staff_read_no_agreement_contact.py"
    ),
}

# (model, field) -> why the field holds no contact of the Betrieb, on whichever route it is answered.
_NOT_A_CONTACT = {
    ("LocationRead", "contact_person"): "the location's own person, typed by the Betrieb in Verwaltung",
    ("LeadRoutingRead", "recipient_user_id"): "a user of the Betrieb who receives its leads",
    ("LeadRoutingRead", "recipient_role"): "a role of the Betrieb that receives its leads",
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
    if (model.__name__, name) in _NOT_A_CONTACT:
        return False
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


def _betrieb_answers(routes: Iterable[Any] = app.routes, *, shut: bool) -> dict[str, list[str]]:
    """The contact fields of every answer below a Betrieb's id, by path — of the routes the module
    gate shuts to staff, or of the others."""

    answers: dict[str, list[str]] = {}
    for path, route in api_routes(routes):
        if names_a_betrieb(path) and shut_to_staff(path, route) is shut:
            fields = [f for model in _models(route.response_model) for f in _contact_fields(model, set())]
            answers.setdefault(path, []).extend(field for field in fields if field not in answers.get(path, []))
    return answers


def test_no_betrieb_answer_hands_staff_a_contact_unless_named():
    answers = _betrieb_answers(shut=False)
    assert len(answers) > 80, "the walk saw too few routes: it would pass whatever they answer"

    unnamed = {path: fields for path, fields in answers.items() if fields and path not in _NAMED}

    assert unnamed == {}, (
        "These routes of a Betrieb carry a contact, which Nexotec staff may not read (D-A-52, KAN-1705). A route of "
        "the Betrieb's work belongs behind `require_entitlement`, which shuts it to staff; one of its Verwaltung hides "
        f"the contact by `reaches_work_of`, and is named in _NAMED with the test that proves it: {unnamed}"
    )


def test_every_named_route_still_exists_carries_a_contact_and_is_open_to_staff():
    answers = _betrieb_answers(shut=False)

    stale = sorted(path for path in _NAMED if not answers.get(path))

    assert stale == [], f"Named routes that are gone, shut to staff or carry no contact — take them off _NAMED: {stale}"


def test_every_field_said_to_be_no_contact_is_still_answered():
    seen: set[type[BaseModel]] = set()
    for path, route in api_routes(app.routes):
        if names_a_betrieb(path):
            for model in _models(route.response_model):
                _contact_fields(model, seen)
    answered = {(model.__name__, name) for model in seen for name in model.model_fields}

    assert sorted(set(_NOT_A_CONTACT) - answered) == []


def test_the_work_that_names_a_contact_is_shut_and_needs_no_name_here():
    """KAN-1711: the three reads that handed staff a name, and the suppliers, found by the walk itself."""

    shut = {path for path, fields in _betrieb_answers(shut=True).items() if fields}

    assert shut >= {
        "/v1/dealerships/{dealership_id}/parts/articles/{article_id}",
        "/v1/dealerships/{dealership_id}/parts/without-order",
        "/v1/dealerships/{dealership_id}/parts/suppliers",
        "/v1/dealerships/{dealership_id}/parts/suppliers/{contact_id}",
        "/v1/dealerships/{dealership_id}/planning/day",
    }, shut


class _Named(BaseModel):
    supplier_name: str


def test_a_new_route_is_judged_by_itself():
    """Behind the working gate it is shut; behind Verwaltung's gate, behind none, or with the Betrieb's
    id under a name the gate does not read, its contact is found."""

    router = APIRouter()
    working = [Depends(require_entitlement(ModuleCode.AFTERSALES))]
    verwaltung = [Depends(require_administration_entitlement(ModuleCode.AFTERSALES))]
    for path, gate in (
        ("/v1/dealerships/{dealership_id}/work", working),
        ("/v1/dealerships/{dealership_id}/verwaltung", verwaltung),
        ("/v1/dealerships/{dealership_id}/no-gate", []),
        ("/v1/dealerships/{betrieb}/work-by-another-name", working),
    ):
        router.add_api_route(path, lambda: None, methods=["GET"], response_model=_Named, dependencies=gate)

    assert set(_betrieb_answers(router.routes, shut=True)) == {"/v1/dealerships/{dealership_id}/work"}
    assert _betrieb_answers(router.routes, shut=False) == {
        "/v1/dealerships/{dealership_id}/verwaltung": ["supplier_name"],
        "/v1/dealerships/{dealership_id}/no-gate": ["supplier_name"],
        "/v1/dealerships/{betrieb}/work-by-another-name": ["supplier_name"],
    }
