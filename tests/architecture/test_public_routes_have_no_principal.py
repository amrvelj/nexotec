"""KAN-1504 (ADR-519; slice 10, O-1, O-2, check 1152): every route a caller without a login reaches.

Rule 7 takes the tenant from the token. A route whose dependency tree holds no principal
(`get_current_principal`, and every `require_*` gate built on it) has no token to take it from, so
each one is listed here with the reason it may answer a stranger. A new unauthenticated route fails
the first test until it is listed — the list is the decision, made where a reviewer sees it.

The public pages are ADR-519's ruled exception to rule 7: under `/v1/public/` only, without a
principal, the tenant from one server-side lookup of the page's code (later also of a hashed
visitor-link token, which travels in a header, never the path). So every route there takes the
page's code as its one path parameter and no id of a Betrieb, a location, a resource or another
page's service anywhere — in the path, the query, a header, a cookie or the body, however deep.
"""

from __future__ import annotations

import re
import typing
import uuid

from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute
from pydantic import BaseModel

from app.core.auth import get_current_principal
from tests.route_walk import api_routes

PUBLIC_PREFIX = "/v1/public/"
# The page's code: the only thing a public route's path names (ADR-519).
PUBLIC_PATH_PARAMETERS = frozenset({"pageCode"})

# (method, path) -> why a stranger may call it.
UNAUTHENTICATED: dict[tuple[str, str], str] = {
    ("GET", "/v1/healthz"): "the host's liveness probe: a static reply",
    ("GET", "/v1/readyz"): "the host's readiness probe: SELECT 1",
    ("GET", "/.well-known/jwks.json"): "the public keys a verifier checks our tokens with",
    ("GET", "/v1/i18n/{language}"): "Nexotec's own UI strings, which the sign-in screens need before a session",
    ("GET", "/v1/document-links/current"): "the secure document link: the hashed token in a header is the authority",
    ("GET", "/v1/document-links/current/sender"): "the secure document link's sender, by the same token",
    ("GET", "/v1/document-links/current/logo"): "the secure document link's sender's logo, by the same token",
    ("POST", "/v1/integrations/messaging/twilio-status"): "Twilio's delivery reports, verified by its signature",
    (
        "GET",
        "/v1/integrations/messaging/{connection_id}/meta-webhook",
    ): "Meta's subscription handshake, by the verify token",
    (
        "POST",
        "/v1/integrations/messaging/{connection_id}/meta-webhook",
    ): "Meta's delivery reports, verified by its signature",
    ("POST", "/v1/auth/login"): "the front door: sign-in",
    ("POST", "/v1/auth/mfa/verify"): "the front door: the second factor, by the challenge",
    ("POST", "/v1/auth/mfa/passkey/options"): "the front door: the passkey challenge",
    ("POST", "/v1/auth/mfa/passkey/verify"): "the front door: the passkey answer",
    ("POST", "/v1/auth/password-reset/request"): "the front door: asking for a reset (202 whatever the address)",
    ("POST", "/v1/auth/password-reset/confirm"): "the front door: the reset, by its single-use token",
    ("POST", "/v1/auth/invitations/accept"): "the front door: the invitation, by its single-use token",
    ("POST", "/v1/auth/logout"): "signing out, which an ended session may still do",
    ("GET", "/v1/public/booking/{pageCode}"): "online booking's page probe (KAN-1504, ADR-519)",
}
# Served only where a built SPA exists (`app.main.mount_frontend`): the SPA's own files.
ONLY_WITH_A_BUILT_SPA: dict[tuple[str, str], str] = {
    ("GET", "/{full_path:path}"): "the SPA's index.html and root files"
}

# A field named like the id of something: `locationId`, `dealership_id`, `X-Betrieb-Id`, `id` — not `paid`.
_ID_NAME = re.compile(r"(?:^|[_-])(?:id|Id|ID)$|[a-z0-9]I[dD]$")


def _has_principal(dependant: Dependant) -> bool:
    return dependant.call is get_current_principal or any(_has_principal(d) for d in dependant.dependencies)


def unauthenticated_routes(routes) -> dict[tuple[str, str], APIRoute]:
    return {
        (method, path): route
        for path, route in api_routes(routes)
        if not _has_principal(route.dependant)
        for method in sorted(route.methods)
    }


def _fields(dependant: Dependant):
    """Every request field of the route, its dependencies' included: (where, field)."""

    for where in ("path_params", "query_params", "header_params", "cookie_params", "body_params"):
        for field in getattr(dependant, where):
            yield where, field
    for sub in dependant.dependencies:
        yield from _fields(sub)


def _id_problems(name: str, annotation: object, seen: set[type]) -> list[str]:
    """`name` and every field inside `annotation`, however deep, that is typed UUID or named an id."""

    problems = [name] if _ID_NAME.search(name.rsplit(".", 1)[-1]) else []
    if annotation is uuid.UUID:
        problems.append(f"{name}: UUID")
    if isinstance(annotation, type) and issubclass(annotation, BaseModel) and annotation not in seen:
        seen.add(annotation)
        for field_name, info in annotation.model_fields.items():
            for label in {field_name, info.alias or field_name}:
                problems += _id_problems(f"{name}.{label}", info.annotation, seen)
    for argument in typing.get_args(annotation):  # list[...], X | None, Annotated[...]
        problems += _id_problems(name, argument, seen)
    return sorted(set(problems))


def public_route_problems(routes) -> tuple[int, list[str]]:
    checked, problems = 0, []
    for path, route in api_routes(routes):
        if not path.startswith(PUBLIC_PREFIX):
            continue
        checked += 1
        where = f"{sorted(route.methods)} {path}"
        if _has_principal(route.dependant):
            problems.append(f"{where}: a public route carries a principal")
        path_names = {field.alias for field in route.dependant.path_params}
        if path_names != PUBLIC_PATH_PARAMETERS:
            problems.append(f"{where}: path parameters {sorted(path_names)}, expected {sorted(PUBLIC_PATH_PARAMETERS)}")
        for kind, field in _fields(route.dependant):
            for found in _id_problems(field.alias or field.name, field.field_info.annotation, set()):
                problems.append(f"{where}: {kind} {found} names an id")
    return checked, problems


def test_every_route_without_a_principal_is_listed_with_its_reason():
    from app.main import app

    found = unauthenticated_routes(app.routes)
    optional = {key for key in found if key in ONLY_WITH_A_BUILT_SPA}
    assert len(found) - len(optional) >= len(UNAUTHENTICATED) > 10  # the walk sees routes: not vacuous
    assert set(found) - optional == set(UNAUTHENTICATED)


def test_every_public_route_takes_the_pages_code_and_no_id():
    from app.main import app

    checked, problems = public_route_problems(app.routes)
    assert checked >= 1
    assert problems == []


def test_every_route_under_the_public_prefix_is_listed_and_nothing_public_lives_elsewhere():
    """A stranger's route outside `/v1/public/` is only one of the reasoned entries above; a booking
    page's route is always under it (O-2: one prefix, one architecture test)."""

    public = {key for key in UNAUTHENTICATED if key[1].startswith(PUBLIC_PREFIX)}
    assert public, "the list names no public page's route"
    from app.main import app

    served = {(method, path) for (method, path) in unauthenticated_routes(app.routes) if path.startswith(PUBLIC_PREFIX)}
    assert served == public


class _Wish(BaseModel):
    service_id: uuid.UUID
    note: str


class _Booking(BaseModel):
    wishes: list[_Wish]
    when: str


def test_the_guard_sees_an_unlisted_route_and_an_id_on_a_public_route():
    """Proved red: a stranger's route nobody listed, and each way a public route can name an id."""

    from fastapi import APIRouter, Body, Depends, FastAPI, Header, Path, Query

    def location_of(location: uuid.UUID = Query()):
        return location

    router = APIRouter(prefix="/v1")

    @router.get("/unlisted")
    def unlisted():
        return None

    @router.get("/public/booking/{pageCode}/resources/{resource_id}")
    def by_resource(page_code: str = Path(alias="pageCode"), resource_id: str = Path()):
        return None

    @router.get("/public/booking/{pageCode}/slots")
    def slots(
        page_code: str = Path(alias="pageCode"),
        location=Depends(location_of),
        dealership_id: str = Query(alias="dealershipId"),
    ):
        return None

    @router.post("/public/booking/{pageCode}/bookings")
    def book(
        page_code: str = Path(alias="pageCode"), body: _Booking = Body(), betrieb: str = Header(alias="X-Betrieb-Id")
    ):
        return None

    @router.get("/public/booking/{pageCode}/signed-in")
    def signed_in(page_code: str = Path(alias="pageCode"), principal=Depends(get_current_principal)):
        return None

    fake = FastAPI()
    fake.include_router(router)

    assert ("GET", "/v1/unlisted") in unauthenticated_routes(fake.routes)
    checked, problems = public_route_problems(fake.routes)
    assert checked == 4
    assert problems == [
        "['GET'] /v1/public/booking/{pageCode}/resources/{resource_id}: path parameters ['pageCode', 'resource_id'], expected ['pageCode']",
        "['GET'] /v1/public/booking/{pageCode}/resources/{resource_id}: path_params resource_id names an id",
        "['GET'] /v1/public/booking/{pageCode}/slots: query_params dealershipId names an id",
        "['GET'] /v1/public/booking/{pageCode}/slots: query_params location: UUID names an id",
        "['POST'] /v1/public/booking/{pageCode}/bookings: header_params X-Betrieb-Id names an id",
        "['POST'] /v1/public/booking/{pageCode}/bookings: body_params body.wishes.service_id names an id",
        "['POST'] /v1/public/booking/{pageCode}/bookings: body_params body.wishes.service_id: UUID names an id",
        "['GET'] /v1/public/booking/{pageCode}/signed-in: a public route carries a principal",
    ]
