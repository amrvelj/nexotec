"""Architecture test (KAN-1144): no route captures another route's requests.

FastAPI tries routes in the order they were included and answers with the first whose pattern
matches the path and method. A path with a parameter included before a literal one —
`/v1/sales/offers/{offer_id}` before `/v1/sales/offers/export` — answers the literal path's
requests itself (`export` is a fine `offer_id`), so the literal route is never reached. Nothing
else catches it: the captured route's own tests fail only if they happen to call it.

The guard walks every route in FastAPI's matching order — `fastapi.routing.iter_route_contexts`,
which since FastAPI 0.141 is the one public way to see the routes behind an included router
(`app.routes` lists `_IncludedRouter` wrappers) — and, for each route, builds a sample path (each
parameter filled with a sample of its converter) and asks whether an EARLIER route sharing a method
matches it. `test_the_model_is_what_fastapi_dispatches` holds this model to FastAPI's own dispatch
on a planted shadow, so a FastAPI upgrade that changes the order fails here, loudly.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from fastapi import APIRouter, FastAPI
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient
from starlette.routing import BaseRoute, compile_path

from app.main import app, mount_frontend

# A sample of each Starlette path converter; none is a literal segment of any route.
_SAMPLES = {
    "str": "zz-sample",
    "int": "7",
    "float": "7.5",
    "uuid": "0190a7a0-0000-7000-8000-000000000001",
    "path": "zz-sample/zz-deeper",
}
_PARAMETER = re.compile(r"{([a-zA-Z_][a-zA-Z0-9_]*)(?::([a-zA-Z_][a-zA-Z0-9_]*))?}")


@dataclass(frozen=True)
class _Route:
    path: str
    methods: frozenset[str]
    pattern: re.Pattern[str]


def _routes(routes: Sequence[BaseRoute]) -> list[_Route]:
    """Every HTTP route in the order FastAPI tries them, with its full path (prefixes included)."""

    found = []
    for context in iter_route_contexts(routes):
        if not context.methods:  # a WebSocket route or a mount: none in this app (see below)
            continue
        # `path` is the full path with its converters (`{x:path}`); `path_format` drops them.
        pattern, _, _ = compile_path(context.path)
        found.append(_Route(context.path, frozenset(context.methods), pattern))
    return found


def _sample(path: str) -> str:
    return _PARAMETER.sub(lambda match: _SAMPLES[match.group(2) or "str"], path)


def _shadows(routes: Iterable[_Route]) -> list[str]:
    """`<method> <later path>  is answered by  <earlier path>` for every capture."""

    seen: list[_Route] = []
    found = []
    for route in routes:
        sample = _sample(route.path)
        for method in sorted(route.methods):
            earlier = next((r for r in seen if method in r.methods and r.pattern.fullmatch(sample)), None)
            if earlier is not None:
                found.append(f"{method} {route.path}  is answered by  {earlier.path}")
        seen.append(route)
    return found


def test_no_route_shadows_another():
    shadows = _shadows(_routes(app.routes))
    assert shadows == [], (
        "A route captures another's requests (KAN-1144): include the literal path's router before the "
        "parameter's, or rename the path.\n" + "\n".join(shadows)
    )


def test_the_guard_sees_every_route():
    # Not vacuous: the routes behind the included routers are walked, not only the wrappers.
    routes = _routes(app.routes)
    assert len(routes) > 400
    assert any(route.path == "/v1/healthz" for route in routes)
    # A route without methods is skipped above; the only one there may be is the SPA's `/assets` mount
    # (`mount_frontend`, present when a build exists), which serves files under its own prefix only.
    skipped = [context.path for context in iter_route_contexts(app.routes) if not context.methods]
    assert set(skipped) <= {"/assets"}, skipped


def test_the_production_table_with_the_spa_mounted_has_no_shadow(tmp_path):
    # Production serves the built SPA after every API route (`app.main.mount_frontend`, KAN-990): its
    # `/assets` mount and the `/{full_path:path}` catch-all come last, so they may answer only what no
    # API route answers. Mounted here on a temporary build, appended in that order.
    # When this checkout holds a build (`scripts/dev/check`'s frontend lane makes one), `app` mounted it
    # at import: its table is the production one already, and a second mount would only shadow itself.
    served = _routes(app.routes)
    if not any(route.path == "/{full_path:path}" for route in served):
        (tmp_path / "index.html").write_text("<!doctype html>")
        (tmp_path / "assets").mkdir()
        frontend = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
        mount_frontend(frontend, tmp_path)
        served += _routes(frontend.routes)

    assert any(route.path == "/{full_path:path}" for route in served)
    assert _shadows(served) == []


# --- red before green, on planted shadows -------------------------------------------------------------


def _planted(*, literal_first: bool) -> FastAPI:
    by_id = APIRouter(prefix="/offers")
    by_name = APIRouter(prefix="/offers")

    @by_id.get("/{offer_id}")
    def one_offer(offer_id: str) -> dict[str, str]:
        return {"answered": "one_offer"}

    @by_name.get("/export")
    def export() -> dict[str, str]:
        return {"answered": "export"}

    outer = APIRouter(prefix="/v1/sales")
    for router in (by_name, by_id) if literal_first else (by_id, by_name):
        outer.include_router(router)
    planted = FastAPI()
    planted.include_router(outer)
    return planted


def test_the_guard_reports_a_planted_shadow():
    assert _shadows(_routes(_planted(literal_first=False).routes)) == [
        "GET /v1/sales/offers/export  is answered by  /v1/sales/offers/{offer_id}",
    ]
    assert _shadows(_routes(_planted(literal_first=True).routes)) == []


def test_the_model_is_what_fastapi_dispatches():
    # FastAPI's own dispatch agrees with the guard's order: shadowed, the literal path is answered by
    # the parameter's endpoint; in the right order, by its own.
    shadowed = TestClient(_planted(literal_first=False)).get("/v1/sales/offers/export").json()
    ordered = TestClient(_planted(literal_first=True)).get("/v1/sales/offers/export").json()
    assert (shadowed, ordered) == ({"answered": "one_offer"}, {"answered": "export"})


def test_a_path_converter_is_kept():
    # A `{x:path}` parameter spans segments; read as `{x}` it would match one only.
    planted = FastAPI()
    planted.get("/files/{rest:path}")(lambda rest: None)
    planted.get("/files/a/b")(lambda: None)
    assert _shadows(_routes(planted.routes)) == ["GET /files/a/b  is answered by  /files/{rest:path}"]


def test_a_method_the_routes_do_not_share_is_no_shadow():
    routes = [
        _Route("/a/{x}", frozenset({"GET"}), compile_path("/a/{x}")[0]),
        _Route("/a/b", frozenset({"POST"}), compile_path("/a/b")[0]),
        _Route("/a/{y}", frozenset({"GET"}), compile_path("/a/{y}")[0]),
    ]
    assert _shadows(routes) == ["GET /a/{y}  is answered by  /a/{x}"]
