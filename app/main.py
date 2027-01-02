from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from app.api.v1 import api_v1_router
from app.checklist_registry import register_checklist_contributions
from app.configuration_copy_registry import register_configuration_copiers
from app.configuration_host_registry import register_configuration_hosts
from app.core.auth import get_jwks
from app.core.config import get_settings
from app.core.deployment_environment import require_valid_deployment_environment
from app.core.errors import NotFoundError, register_error_handlers
from app.core.heap_freeze import freeze_start_up_heap
from app.core.nul_guard import NulCharacterGuard
from app.core.object_store import get_object_store
from app.core.observability import (
    ObservabilityMiddleware,
    configure_logging,
    configure_sentry,
    configure_tracing,
)
from app.db import SessionLocal
from app.due_handler_registry import register_due_handlers
from app.export_registry import register_exporters
from app.integration.public import start_business_profile_photo_runner, stop_business_profile_photo_runner
from app.message_type_registry import register_message_types
from app.ownership_registry import register_ownership_providers
from app.planned_people_registry import register_planned_people_reader
from app.platform.administration.services import data_export_runner
from app.platform.identity.services.password_hashing import start_verify_timing
from app.platform.identity.session_guard import enforce_live_session, enforce_open_dealership
from app.platform.reference.services.mailer import get_mailer
from app.setting_registry import register_settings
from app.status_registry import register_status_providers

configure_logging()
configure_sentry()
# KAN-200: every context's ownership provider, so the deactivation step can
# ask the registry (app.core.ownership) and import no context itself.
register_ownership_providers()
register_configuration_copiers()
register_configuration_hosts()
# KAN-1873: whom planning plans, so worktime shows a planner the kind of their absences.
register_planned_people_reader()
# KAN-218: every context's exporter, so the export and offboarding ask the
# registry (app.core.export) and import no context themselves.
register_exporters()
# KAN-223: every context's status-page contribution, so the status page asks
# the registry (app.core.status) and imports no context itself.
register_status_providers()
# KAN-217: every module's contact message types, so the send dialog asks
# platform's registry and platform imports no module.
register_message_types()
# KAN-805: every area's setting declarations, so the settings store and the
# administration ask platform's registry and platform imports no area.
register_settings()
# KAN-963 (ADR-266): the setup-checklist items a context above platform owns, so the
# checklist asks core's registry and platform imports no context.
register_checklist_contributions()
# KAN-1921 (ADR-427): every context's due handler, as the worker registers them: the drain on demand
# (POST /v1/platform/outbox/drain) runs a due pass in this process.
register_due_handlers()


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """KAN-738: the data export is produced and expired in this process,
    beside the object store's disk (app/platform/administration/services/data_export_runner.py).
    The tests' TestClient never enters the lifespan; they call `run_once`."""

    data_export_runner.start(SessionLocal)
    # KAN-784 (ADR-209): the Business Profile photos are uploaded here too,
    # for the same reason — the worker cannot read the disk.
    start_business_profile_photo_runner(SessionLocal)
    # KAN-384: what one login's argon2id verify costs on the instance a deploy
    # lands on, logged once per start (a daemon thread: the start never waits).
    start_verify_timing()
    # KAN-1226: the objects start-up built are never walked by a full collection again,
    # so a request no longer pays a ~460 ms pause for them (`app/core/heap_freeze.py`).
    freeze_start_up_heap()
    try:
        yield
    finally:
        stop_business_profile_photo_runner()
        data_export_runner.stop()


# KAN-196 (FR-AU-17/18): every request carrying a session token is checked
# against its `session` row — revoked, idle or past its absolute end is 401
# before any route runs. An app-level dependency, not middleware: it resolves
# the database through get_db like every route, so the tests' override
# reaches it, and it runs before the route's own dependencies.
# KAN-218 (FR-A-45): after it, the archive gate — an offboarded Betrieb's
# principals get 404 everywhere.
app = FastAPI(
    title="DMS Platform",
    version="0.1.0",
    dependencies=[Depends(enforce_live_session), Depends(enforce_open_dealership)],
    lifespan=lifespan,
)

configure_tracing(app)
register_error_handlers(app)
# KAN-499: an unknown DMS_ENVIRONMENT, or an unset one outside pytest and local
# development, fails the start — before the mailer and the object store read it.
require_valid_deployment_environment()
# KAN-196: resolved here, not on the first invitation — a deployed service
# (anything but `development`, KAN-397) with the `logging` mail sender must
# fail its start, not its first reset.
get_mailer()
# KAN-200: the same for the object store — the local directory store is not
# a production store (KAN-402); the start fails, not the first signature.
get_object_store()
# KAN-387: a NUL in the path, query or body is a 422 before any route runs
# (Postgres text cannot hold one). Added before the observability middleware,
# so the refusal is logged and carries the correlation id. The login front
# door is exempt: its refusal must be the uniform 401 (FR-AU-07/16), and an
# address with a NUL names no account (identity.find_user_by_email).
app.add_middleware(NulCharacterGuard, exempt_paths=("/v1/auth/login",))
app.add_middleware(ObservabilityMiddleware)
app.include_router(api_v1_router)


# Root, unversioned — the standard discovery path (RFC 8414 / OIDC
# Discovery convention), not /v1/.well-known/... A verifier resolving JWKS
# generically has no reason to know this API is versioned at all.
@app.get("/.well-known/jwks.json", include_in_schema=False)
def jwks() -> dict:
    return get_jwks()


# Credentialed CORS for the frontend dev server (issue #8 cookie session) —
# allow_credentials requires an explicit origin list, not "*".
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Staging/prod single-origin fallback: serve the built frontend from this
# same FastAPI service so the SameSite=strict session cookie (app/api/v1/
# auth.py) stays valid — a separate static-site origin would be cross-site
# to the browser and the cookie would silently never be sent. Only mounted
# when a built `frontend/apps/dms/dist` is actually present, so local
# API-only dev and the test suite (no frontend build step) are unaffected.
# Path moved from frontend/dist when frontend/ became an npm workspace
# (apps/dms + packages/ui-kit) — see frontend/package.json.
_FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "apps" / "dms" / "dist"


# KAN-990: how long a browser may keep what this service serves of the built SPA.
# Vite names every file under `assets/` after a hash of its content, so a name
# never holds other bytes: the browser keeps it for a year and does not ask
# again. `index.html` names the current hashed files, so it is revalidated on
# every use (`no-cache` stores it and asks «still this one?»; it is not
# `no-store`) — otherwise a browser would go on loading a previous release.
HASHED_ASSET_CACHE_CONTROL = "public, max-age=31536000, immutable"
REVALIDATE_CACHE_CONTROL = "no-cache"


class HashedAssetFiles(StaticFiles):
    """`StaticFiles` for the build's `assets/` folder: every file it serves —
    200, and the 304 that answers a conditional request — is marked immutable.
    A name it does not hold raises its 404 before this runs, so a miss is
    never marked."""

    def file_response(self, *args: Any, **kwargs: Any) -> Response:
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = HASHED_ASSET_CACHE_CONTROL
        return response


def spa_file_response(dist: Path, full_path: str) -> FileResponse:
    """What the SPA catch-all answers. A file Vite copied from `public/` to
    the dist root — the Web Push service worker `sw.js` (KAN-216), the
    favicon — is served as itself: a service worker answered with
    index.html cannot register. One path segment only, so nothing outside
    the dist root is reachable; everything else is index.html, revalidated
    on every use (KAN-990). A root file's name carries no hash, so none is
    marked immutable."""

    if full_path and "/" not in full_path and "\\" not in full_path and full_path not in {".", ".."}:
        candidate = dist / full_path
        if candidate.is_file() and candidate.name != "index.html":
            # The browser re-checks the worker on every navigation.
            headers = {"Cache-Control": REVALIDATE_CACHE_CONTROL} if candidate.name == "sw.js" else None
            return FileResponse(candidate, headers=headers)
    return FileResponse(dist / "index.html", headers={"Cache-Control": REVALIDATE_CACHE_CONTROL})


def mount_frontend(application: FastAPI, dist: Path) -> None:
    """Serve the built SPA in `dist` from `application`: its hashed files under
    `/assets`, and index.html for every other path that is not the API's. A
    function, so a test can mount a temporary build (KAN-990)."""

    application.mount("/assets", HashedAssetFiles(directory=dist / "assets"), name="frontend-assets")

    @application.get("/{full_path:path}", include_in_schema=False)
    def spa_catch_all(full_path: str) -> FileResponse:
        # SPA client-side routing: any non-API, non-asset path resolves to
        # index.html and React Router takes it from there. `include_router`'s
        # prefix isn't a hard boundary in Starlette — it flattens routes and
        # keeps evaluating — so an unmatched /v1/* path would otherwise fall
        # through to here and "succeed" with an HTML page instead of 404ing.
        # Excluded explicitly so a typo'd API call still gets the same JSON
        # error shape as every other 404 in this API.
        if full_path == "v1" or full_path.startswith("v1/"):
            raise NotFoundError(f"No route found for /{full_path}.")
        return spa_file_response(dist, full_path)


if _FRONTEND_DIST.is_dir():
    mount_frontend(app, _FRONTEND_DIST)
