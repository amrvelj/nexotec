"""KAN-1873 (Z-D-11, Z-RULE-4): a reader who is neither the person, the superior, a manager nor who plans
the person never receives the category of an absence, from no route.

- The shapes: a field that can say what an absence is stands in a response only on the routes listed here,
  so a later read cannot carry one unseen.
- The answers: with a sickness on record, one approved and one refused, entered as the app enters it, so that
  its history, its audit rows and its facts stand too, every GET of the app the fixture can fill is asked as
  each colleague and as staff, and neither the category nor the note nor the reason of
  the refusal is in any body.
"""

import re
import typing
import uuid

import pytest
from pydantic import BaseModel

from app.core.auth import AccessRole, Principal, create_access_token, get_current_principal
from app.core.permissions import ModuleCode
from app.main import app
from app.planning.public import planned_user_ids
from app.planning.schemas.bookings import PlannerAbsenceLabelRead, PlannerAbsenceRead
from app.platform.organisation.models.dealership import Dealership
from app.platform.organisation.services.entitlement import list_active_modules, set_entitlements
from app.worktime.schemas import absences as shapes
from app.worktime.services import absences, viewers
from app.worktime.services.absence_periods import PeriodEntry
from app.worktime.services.absences import AbsenceEntry, Actor
from tests.cross_context.test_kan1873_who_sees_a_category import House
from tests.route_walk import api_routes
from tests.token_support import dealer_group_of
from tests.worktime_absence_support import FRI, THU, TODAY

A = AccessRole
BASE = "/v1/dealerships/{dealership_id}/worktime"


# --- the shapes ----------------------------------------------------------------------------------

# The whole absence: only to who may open it (`absence_views.may_open`), and what every write answers.
WHOLE = {
    f"GET {BASE}/people/{{user_id}}/absences",
    f"POST {BASE}/people/{{user_id}}/absences",
    f"GET {BASE}/absences/{{absence_id}}",
    f"PUT {BASE}/absences/{{absence_id}}",
    *(
        f"POST {BASE}/absences/{{absence_id}}/{act}"
        for act in (
            "withdrawal", "approval", "refusal", "change-request", "change-request/withdrawal",
            "change-request/approval", "change-request/refusal",
        )
    ),
}
# The label that is empty for who may not know (`absence_views.label_for`).
LABELLED = {
    f"GET {BASE}/away",
    f"GET {BASE}/people/{{user_id}}/absence-preview",
    # KAN-1876: a person's day, opened to the same three as the whole absence.
    f"GET {BASE}/people/{{user_id}}/days",
    f"POST {BASE}/people/{{user_id}}/presences",
    f"POST {BASE}/presences/{{presence_id}}/corrections",
    # KAN-1878: the same day, answered to who marked a break of it.
    f"PUT {BASE}/people/{{user_id}}/days/{{day}}/breaks/{{break_id}}",
}
# KAN-1874: the planner's day, whose own label is empty for who does not plan the person (`planning/services/
# absence_labels.py`; tests/planning/test_kan1874_planner_api.py).
PLANNED = {"GET /v1/dealerships/{dealership_id}/planning/day"}
# The kinds there are, about nobody.
KINDS = {
    f"GET {BASE}/absence-choices",
    f"GET {BASE}/absence-categories",
    f"POST {BASE}/absence-categories",
    f"PUT {BASE}/absence-categories/{{category_id}}",
    f"POST {BASE}/absence-categories/{{category_id}}/confirmation",
    # KAN-1882: the kinds a closure's holidays may be entered in, for a manager only.
    f"GET {BASE}/closures/{{closure_id}}/holidays",
    f"POST {BASE}/closures/{{closure_id}}/holidays",
}
_TELLS = re.compile(r"categor|^kind$|^note$|reason|label$|^colour$|translations$")
# People's and places' names, which say nothing about an absence.
_NAMES = {"user_label", "location_label"}


def _models(annotation, seen=None) -> set[type[BaseModel]]:
    """Every model a response can hold, however deep."""

    seen = set() if seen is None else seen
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        if annotation not in seen:
            seen.add(annotation)
            for field in annotation.model_fields.values():
                _models(field.annotation, seen)
        return seen
    for argument in typing.get_args(annotation):
        _models(argument, seen)
    return seen


def _served():
    for path, route in api_routes(app.routes):
        for method in sorted(route.methods - {"HEAD", "OPTIONS"}):
            yield f"{method} {path}", route


def _routes_with(*models) -> set[str]:
    return {key for key, route in _served() if _models(route.response_model) & set(models)}


def test_the_whole_absence_is_answered_only_where_it_may_be_opened():
    parts = [
        shapes.WorktimeAbsenceRead, shapes.WorktimeAbsenceKind, shapes.WorktimeAbsenceHistoryDetails,
        shapes.WorktimeAbsenceCategoryThen, shapes.WorktimeAbsenceHistoryRead, shapes.WorktimeAbsenceOpenChange,
    ]
    for part in parts:
        assert _routes_with(part) == WHOLE, part.__name__


def test_no_other_response_can_carry_a_category():
    assert _routes_with(shapes.WorktimeAbsenceLabelRead) == LABELLED
    assert _routes_with(PlannerAbsenceLabelRead) == PLANNED
    assert set(PlannerAbsenceRead.model_fields) == {"starts_at", "ends_at", "state", "label"}
    found = set()
    for key, route in _served():
        for model in _models(route.response_model):
            absent = model.__module__.startswith(("app.worktime.", "app.planning.")) and (
                "absence" in model.__name__.lower() or "away" in model.__name__.lower()
            )
            if absent and any(_TELLS.search(name) and name not in _NAMES for name in model.model_fields):
                found.add(key)
    assert found == WHOLE | LABELLED | PLANNED | KINDS


def test_what_everybody_is_told_names_no_absence():
    """`away` is the only absence read of a colleague: no id, no note, no name of a category beside the label."""

    assert set(shapes.WorktimeAwayDay.model_fields) == {"day", "part", "starts_at", "ends_at", "state", "label"}
    assert set(shapes.WorktimeAwayPerson.model_fields) == {"user_id", "user_label", "department", "days"}
    assert set(shapes.WorktimeAwayColleague.model_fields) == {"user_label", "label"}
    assert set(shapes.WorktimeAbsenceLabelRead.model_fields) == {"name", "name_translations", "colour"}


def test_no_worktime_response_holds_a_block_nobody_typed():
    """What a model does not name, the tests above cannot see."""

    def untyped(annotation) -> bool:
        if annotation in (typing.Any, dict, list, object):
            return True
        return any(untyped(argument) for argument in typing.get_args(annotation))

    walked, found = 0, []
    for key, route in _served():
        if not route.endpoint.__module__.startswith("app.worktime."):
            continue
        walked += 1
        if route.response_model is None:
            assert route.status_code == 204, key
        for model in _models(route.response_model):
            found += [f"{model.__name__}.{name}" for name, field in model.model_fields.items() if untyped(field.annotation)]
    assert walked >= 30 and found == []


# --- the answers ---------------------------------------------------------------------------------

CATEGORY, FRENCH = "Zebrakrankheit", "Maladie du zèbre"
NOTE, REASON = "Okapi im Wartezimmer", "Der Tapir fehlt auch schon"
# The two lists of the kinds themselves: about nobody.
_KIND_LISTS = {f"{BASE}/absence-choices", f"{BASE}/absence-categories"}


@pytest.fixture()
def house(client, db_session, monkeypatch):
    monkeypatch.setattr(viewers, "_planned_people", planned_user_ids)
    monkeypatch.setattr(absences, "today", lambda: TODAY)
    found = House(client, db_session)
    # Every module, so that every module's reads answer.
    set_entitlements(
        db_session, dealership=db_session.get(Dealership, found.id), modules=set(ModuleCode), actor_id=found.boss_id
    )
    found.sickness.name, found.sickness.name_translations = CATEGORY, {"fr": FRENCH}
    found.sickness.needs_approval = True
    db_session.commit()
    sandra = Actor(found.sandra, is_manager=False)

    def asked(user_id, day, decide, **fields):
        row = absences.enter(
            db_session, dealership_id=found.id, actor=Actor(user_id, is_manager=False), user_id=user_id,
            entry=AbsenceEntry(found.sickness.id, PeriodEntry(day, day), NOTE),
        )
        row = decide(db_session, dealership_id=found.id, actor=sandra, absence_id=row.id, expected_version=1, **fields)
        db_session.commit()
        return row

    found.rows = [asked(who, THU, absences.approve) for who in (found.marco, found.vera)]
    found.refused = asked(found.marco, FRI, absences.refuse, refusal_reason=REASON)
    return found


def _headers(house, *roles, user_id=None, manager=False, tenant_id=None) -> dict[str, str]:
    tenant_id = tenant_id or house.id
    token = create_access_token(
        user_id=user_id or uuid.uuid4(), tenant_id=tenant_id, group_id=dealer_group_of(tenant_id),
        roles=frozenset(roles), is_dealer_manager=manager, entitlements=list_active_modules(house.db, tenant_id),
        entitlements_version=house.db.get(Dealership, tenant_id).entitlements_version,
    )
    return {"Authorization": f"Bearer {token}"}


def _queries(route) -> dict[str, str]:
    """The required query parameters, filled as far as their name says with what."""

    values = {"from": THU.isoformat(), "to": THU.isoformat(), "firstDay": THU.isoformat(), "lastDay": THU.isoformat()}
    found = {}
    for param in route.dependant.query_params:
        if param.field_info.is_required() or param.alias in values:
            found[param.alias] = values.get(param.alias, THU.isoformat() if "ate" in param.alias else str(uuid.uuid4()))
    return found


def _gets(house):
    known = {
        "dealership_id": house.id, "user_id": house.marco, "absence_id": house.rows[0].id, "category_id": house.sickness.id,
        "location_id": house.seat,
    }
    yield f"{BASE}/absences/{{absence_id}}", f"/v1/dealerships/{house.id}/worktime/absences/{house.refused.id}", {}
    for path, route in api_routes(app.routes):
        if "GET" not in route.methods or route.endpoint.__name__ == "spa_catch_all" or path in _KIND_LISTS:
            continue
        params = _queries(route)
        if "locationId" in params:
            params["locationId"] = str(house.seat)
        if "categoryId" in params:
            params["categoryId"] = str(house.sickness.id)
        yield path, re.sub(r"{(\w+)(?::\w+)?}", lambda m: str(known.get(m[1], uuid.uuid4())), path), params


def _tells(response) -> list[str]:
    text = response.text
    return [word for word in (CATEGORY, FRENCH, NOTE, REASON, "z\\u00e8bre") if word in text]


def _colleagues(house) -> dict[str, dict[str, str]]:
    return {
        **{role.value: _headers(house, role) for role in (A.SALES, A.INVENTORY, A.TECHNICIAN, A.FINANCE, A.PARTS, A.AUDITOR)},
        "staff": _headers(house, A.PLATFORM_ADMIN, manager=True),
    }


def test_a_reader_not_entitled_gets_abwesend_from_every_route(client, house):
    told, answered, asked = [], set(), 0
    for name, headers in _colleagues(house).items():
        for path, url, params in _gets(house):
            response = client.get(url, params=params, headers=headers)
            asked += 1
            if response.status_code == 200:
                answered.add(path)
            told += [f"{name}: GET {path} says {word}" for word in _tells(response)]
    assert told == []
    # Not empty: the routes answered, and the one that tells of the absence among them.
    assert asked > 1500 and len(answered) > 120, (asked, len(answered))
    assert f"{BASE}/away" in answered


def test_the_colleague_is_told_abwesend_and_staff_nothing(client, house):
    url, params = f"/v1/dealerships/{house.id}/worktime/away", {"from": THU.isoformat(), "to": THU.isoformat()}
    for name, headers in _colleagues(house).items():
        response = client.get(url, params=params, headers=headers)
        if name == "staff":
            assert response.status_code == 404
            continue
        labels = [day["label"] for person in response.json()["items"] for day in person["days"]]
        assert labels == [{"name": None, "nameTranslations": None, "colour": None}] * 2, name


def test_who_may_know_reads_it(client, house):
    """The twins of the test above: without them it would pass on a read that tells nobody."""

    def told(headers) -> dict[str, str | None]:
        params = {"from": THU.isoformat(), "to": THU.isoformat()}
        answer = client.get(f"/v1/dealerships/{house.id}/worktime/away", params=params, headers=headers)
        return {person["userLabel"]: person["days"][0]["label"]["name"] for person in answer.json()["items"]}

    marco, vera = "Marco Rossi", "Vera Verkauf"
    both = {marco: CATEGORY, vera: CATEGORY}
    assert told(_headers(house, A.TECHNICIAN, user_id=house.marco)) == {marco: CATEGORY, vera: None}
    assert told(_headers(house, A.SALES, user_id=house.sandra)) == both
    assert told(_headers(house, A.SALES, user_id=house.boss_id, manager=True)) == both
    # Who plans Marco reads it of him and not of Vera, whom nobody plans.
    planner = _headers(house, A.AFTERSALES)
    assert told(planner) == {marco: CATEGORY, vera: None}
    # And opens neither: the note is not theirs.
    for path in (f"absences/{house.rows[0].id}", f"people/{house.marco}/absences"):
        assert client.get(f"/v1/dealerships/{house.id}/worktime/{path}", headers=planner).status_code == 404
    hers = client.get(
        f"/v1/dealerships/{house.id}/worktime/absences/{house.rows[0].id}", headers=_headers(house, A.SALES, user_id=house.sandra)
    )
    assert {CATEGORY, FRENCH, NOTE} <= set(_tells(hers))
    refused = client.get(
        f"/v1/dealerships/{house.id}/worktime/absences/{house.refused.id}", headers=_headers(house, A.SALES, user_id=house.sandra)
    )
    assert {CATEGORY, FRENCH, NOTE, REASON} <= set(_tells(refused))


@pytest.mark.parametrize("roles", [frozenset(), frozenset({A.PLATFORM_ADMIN})], ids=["the_users", "staffs"])
def test_a_support_session_reads_that_somebody_is_away_and_no_more(client, house, roles):
    """D-A-05, ADR-496: it reaches the Betrieb's work, acting for the manager, and is told no category; it opens
    nobody's absence and writes none. No token carries `acting_for` yet, so the principal is given."""

    house.db.expire_all()
    principal = Principal(
        user_id=uuid.uuid4(), tenant_id=house.id, group_id=dealer_group_of(house.id), memberships=frozenset({house.id}),
        active_location_id=None, roles=roles, is_dealer_manager=True, entitlements=list_active_modules(house.db, house.id),
        entitlements_version=house.db.get(Dealership, house.id).entitlements_version,
        amr=frozenset({"pwd", "otp", "mfa"}), mfa=True, acting_for=house.boss_id,
    )
    base, one, his = f"/v1/dealerships/{house.id}/worktime", f"absences/{house.rows[0].id}", f"people/{house.marco}"
    days = {"from": THU.isoformat(), "to": THU.isoformat()}
    period = {"firstDay": FRI.isoformat(), "lastDay": FRI.isoformat()}
    whole = {
        "categoryId": str(house.sickness.id), **period, "weekdays": None, "excludedDays": [], "part": "whole",
        "startsAt": None, "endsAt": None, "note": None,
    }
    app.dependency_overrides[get_current_principal] = lambda: principal
    try:
        away = client.get(f"{base}/away", params=days)
        assert [day["label"]["name"] for person in away.json()["items"] for day in person["days"]] == [None, None]
        assert _tells(away) == []
        assert client.get(f"{base}/people-i-lead").json() == {"items": [], "all": False}
        preview = {"categoryId": whole["categoryId"], **period}
        for path, params in ((one, {}), (f"{his}/absences", {}), (f"{his}/absence-preview", preview)):
            assert client.get(f"{base}/{path}", params=params).status_code == 404, path
        for method, path, body in (
            ("POST", f"{his}/absences", whole), ("PUT", one, whole), ("POST", f"{one}/withdrawal", None),
            ("POST", f"{one}/approval", None), ("POST", f"{one}/refusal", {"reason": "nein"}),
            ("POST", f"{one}/change-request", {"period": None}), ("POST", f"{one}/change-request/approval", None),
        ):
            assert client.request(method, f"{base}/{path}", json=body, headers={"If-Match": "2"}).status_code == 404, path
        told = [
            path for path, url, params in _gets(house)
            if path.startswith(BASE) and _tells(client.get(url, params=params))
        ]
        assert told == []
    finally:
        app.dependency_overrides.pop(get_current_principal, None)
