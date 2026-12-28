"""AutoIDatIdentAdapter — the identAPI transport (KAN-488, ADR-111).

The identAPI is a REST / json:api service behind the OAuth 2.0 Bearer tokens
``autoi_oauth.py`` obtains. Its host is the connection's environment's
(``autoi_oauth.ENVIRONMENTS``, KAN-765): ``https://api.ident.autoi.ch`` for a
production connection, auto-i-dat's test environment
``https://api.ident.test.autoi.ch`` for a sandbox one. This module is
the **transport**: one choke point, ``_request``, through which every request
to the identAPI passes, metered as one ``integration_call_log`` row per attempt
under the operation's own name (KAN-486), retried once through
``resilience.call_with_retry`` for a timeout or a 5xx only, and translated
into the context's own failure vocabulary at that one place:

====== ==================================================================
status becomes
====== ==================================================================
401    the token is dropped and requested once more; a second 401 is a
       ``ProviderRejectedError``
403    ``ProviderNotEntitledError`` — the request was declined; auto-i's
       public OpenAPI calls no 403 «not licensed», so the entitlement
       probes record it as «could not be checked» (KAN-918, ADR-251)
400    ``ProviderRequestError`` with the json:api ``title``
422    ``ProviderRequestError`` — syntactically fine, not processable
5xx    ``ProviderTransportError`` (retried once, then raised)
timeout ``ProviderTimeoutError`` (``CallStatus.TIMEOUT`` in the log)
====== ==================================================================

**Credentials** (Integrations & API Credentials rules 3 and 4): the client id
is the connection's ``config.clientId``; the client secret is resolved from
slot ``client_secret`` only when a token has to be requested, in memory, and
every resolution is audit-logged (``secret_resolved``) — one row per token
request, not per API call, because the token is the credential in flight.

**The user — production only** (auto-i's User Enrollment Grant): a token
names the Nexotec user who is working, so a production adapter is built with
the acting user — read through ``platform.public`` from the gateway's
``actor_id`` — and a call with no signed-in user, on a connection with no
Betrieb, or by a user who does not act in it has no token and is refused as a
configuration error before anything is sent. **A sandbox connection names no
user** (the Client Credentials Grant, KAN-765): it reads nobody from
``platform``, sends no user data, shares one token among its users and is
never refused for want of a user. ``actor_id`` stays on the adapter in both
environments, for the ``secret_resolved`` audit rows.

**Built here** (KAN-488, KAN-547, KAN-548, KAN-211, KAN-549, KAN-552):
``fetch_code_captions`` / ``fetch_captions`` (the access check of *Test
connection*, and the code vocabulary in four languages), the six entitlement
probes (``services/entitlement_probes.py``), identification by Stammnummer,
plate, VIN, Typenschein and Werkscode (Vehicle Build / Vehicle Catalog), one
variant by FzKey, the Typenschein + Neupreis match (Vehicle Match), the
catalogue's brand list and brand tree (KAN-548, KAN-892 — the filtered
variant list, the model-group list and its distinct facets, which auto-i-dat
refuses external clients, were retired in KAN-892 PR-3), the details loaded on open (the variant with
its colours, options, tyres, images, the energy label — ADR-123) and the
valuation (current value and the residual table). Every body is read by ``identapi_parse.py``; no code is
interpreted here. This is the whole ``ProviderAdapter`` Protocol: the SOAP-era
operations it once carried left with the SOAP adapter (KAN-550).
"""

from __future__ import annotations

import datetime as dt
import logging
import uuid
from collections.abc import Callable, Hashable, Mapping, Sequence
from typing import Any
from urllib.parse import quote

import httpx
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.integration.adapters import identapi_parse as parse
from app.integration.adapters.autoi_oauth import (
    NO_USER_TO_ENROL_REASON,
    AutoiEnvironment,
    AutoiOAuthClient,
    EnrolledUser,
    Grant,
    build_http_client,
    environment_for,
    invalidate_tokens,
    is_timeout,
    transport_error,
)
from app.integration.adapters.base import (
    BestMatchResult,
    BuiltVehicleData,
    CaptionData,
    CatalogueBrandData,
    CatalogueTreeData,
    EnergyLabelData,
    ResidualTableData,
    VariantColoursData,
    VariantImageData,
    VariantMasterData,
    VariantOptionData,
    VariantTyreSpecData,
    VehicleValuationData,
)
from app.integration.errors import (
    ProviderAnswerEmptyError,
    ProviderAnswerOutOfScopeError,
    ProviderConfigurationError,
    ProviderMemberRequiredError,
    ProviderNotEntitledError,
    ProviderRejectedError,
    ProviderRequestError,
    ProviderTransportError,
)
from app.integration.models.connection import IntegrationConnection
from app.integration.models.secret_ref import SecretSlot
from app.integration.services import secrets_backend
from app.integration.services.metering import ProviderRequest, provider_request
from app.integration.services.resilience import call_with_retry

logger = logging.getLogger(__name__)

CLIENT_ID_CONFIG_KEY = "clientId"

# Operation names as they appear in `integration_call_log.capability` — the
# identAPI path with its slashes folded, so a dealer's usage view reads like
# auto-i's own statistics (KAN-486).
OP_CAPTION_CODE = "caption_code"
OP_VEHICLECATALOG = "vehiclecatalog"
OP_VEHICLEBUILD = "vehiclebuild"
OP_VEHICLEMATCH = "vehiclematch"
OP_VEHICLEOPTION_CATALOG = "vehicleoption_catalog"
# KAN-552: the current value and the predefined residual table — one request each.
OP_VEHICLEVALUATION = "vehiclevaluation"
OP_RESIDUALVALUE_TABLE = "residualvalue_table"
# The four languages a valuation's screen and print messages are asked in.
VALUATION_LANGUAGES = ("de", "fr", "it", "en")
# KAN-549 (Anto, 2026-11-09, option A): the VIN rung is Vehicle Build by
# `vin`; it is named apart from `vehiclebuild` so the call log tells a VIN
# lookup — the licence option `vin` — from a plate or Stammnummer lookup.
OP_VEHICLE_VIN = "vehicle_vin"
OP_TYRESANDRIMS_TYPEAPPROVAL = "tyresandrims_typeapproval"
OP_ENERGYLABEL_INFO = "energylabel_info"
OP_IMAGE_VEHICLE = "image_vehicle"
# KAN-892: a brand's structured catalogue tree, `GET /vehiclecatalog/brands` —
# named apart from `vehiclecatalog` so the call log tells a tree fetch (stored
# and shared, ADR-112 as amended) from a live browse query.
OP_VEHICLECATALOG_BRANDS = "vehiclecatalog_brands"
# The language the tree is asked in: the provider's names (model, version) are
# stored as delivered, with the French beside them (`modelFr`, `versionFr`).
CATALOGUE_TREE_LANGUAGE = "de"
# KAN-211 (ADR-123): the most option pages `fetch_options` follows for one car.
OPTIONS_PAGE_CAP = 30

# Probe inputs — the examples auto-i's own public OpenAPI document uses in
# its "Try me" links (https://api.ident.autoi.ch/docs). Catalogue identifiers
# and type-approval numbers, never a registered vehicle's Stammnummer or
# plate; not an account value (KAN-491). The VIN is the documentation's
# sample VIN too. KAN-918: the options and valuation probes send their
# feature's own request — `/vehicleoption/catalog/autoi/136838/modelyear/2010`
# and `/residualvalue/184748/2024?firstAdmission=2023-10-01&kilometreState=18000`,
# the document's examples for those two paths.
PROBE_FZ_KEY_CATALOG = "152567"
PROBE_FZ_KEY_OPTIONS = "136838"
PROBE_MODEL_YEAR_OPTIONS = 2010
PROBE_FZ_KEY_RESIDUAL = "184748"
PROBE_MODEL_YEAR_RESIDUAL = 2024
PROBE_FIRST_ADMISSION_RESIDUAL = dt.date(2023, 10, 1)
PROBE_KILOMETRES_RESIDUAL = 18000
PROBE_TYPE_APPROVAL_TYRES = "1AA157"
PROBE_TYPE_APPROVAL_ENERGY = "1MG788"
PROBE_VIN = "WVWZZZAUZGP532394"

# The identAPI's page size — fixed by the provider ("Max Page size is 10").
# Every search asks for exactly one page of it (ADR-112 (4)).
PROVIDER_PAGE_SIZE = 10

# json:api query parameters as a list of pairs: `exfilter` repeats.
_Params = Sequence[tuple[str, str]]

# A catalogue lookup's one page (ADR-112 (4)), page 0: read as the provider
# counting pages from 0. On staging, `page[number]=1` answered `totalCount` 1
# with no row (KAN-977's log line), and a request without `page[number]` was
# declined (403, KAN-1014). Not yet confirmed by a staging open (KAN-1021).
_FIRST_PAGE: _Params = (("page[size]", str(PROVIDER_PAGE_SIZE)), ("page[number]", "0"))


class _NotFoundBody(dict[str, Any]):
    """The empty body `_accept` stands in for a 404 when the caller reads one
    as «nothing found» — a type of its own so a caller can tell it from a 200
    with no row (KAN-977), which is not the same answer."""


def _meta_shape(meta: object) -> str:
    """json:api `meta`'s member names, with the value only of a number (a
    count) — never a string, which could echo what was asked (KAN-977). Any
    number is shown, so a numeric echo (a year, a numeric key) would be too:
    nothing secret, and what the adapter logs elsewhere anyway."""

    if not isinstance(meta, Mapping):
        return "none" if meta is None else type(meta).__name__
    shown = []
    for name in sorted(str(key) for key in meta)[:20]:
        value = meta.get(name)
        number = isinstance(value, int | float) and not isinstance(value, bool)
        shown.append(f"{name}={value}" if number else name)
    return ", ".join(shown) or "empty"


class _Unauthorized(ProviderRejectedError):
    """Internal: the identAPI answered 401 — `_request` drops the token and
    tries once more; only the second 401 leaves this module."""


class AutoIDatIdentAdapter:
    def __init__(
        self,
        *,
        db: Session,
        connection: IntegrationConnection,
        http: httpx.Client,
        oauth: AutoiOAuthClient,
        actor_id: uuid.UUID | None,
        purpose: str,
        environment: AutoiEnvironment,
        user: EnrolledUser | None,
        no_user_reason: str | None = None,
    ) -> None:
        self._db = db
        self._connection = connection
        self._http = http
        self._oauth = oauth
        self._actor_id = actor_id
        self._purpose = purpose
        self._user = user
        self._no_user_reason = no_user_reason
        self._environment = environment
        self._base_url = environment.api_base_url.rstrip("/")

    # -- credentials ------------------------------------------------------

    def _client_id(self) -> str:
        client_id = self._connection.config.get(CLIENT_ID_CONFIG_KEY)
        if not client_id or not isinstance(client_id, str):
            raise ProviderConfigurationError(
                f"Connection {self._connection.id} has no config.{CLIENT_ID_CONFIG_KEY} — "
                "enter the client id auto-i-dat issued for the service account."
            )
        return client_id

    def _resolve_client_secret(self) -> str:
        try:
            value = secrets_backend.resolve_secret(connection_id=self._connection.id, slot=SecretSlot.CLIENT_SECRET.value)
        except Exception as exc:
            # The secrets manager's own errors, most usefully "no such secret":
            # a connection created and tested before the secret was set. Class
            # name only; the SDK's message may name the path it was reading.
            raise ProviderConfigurationError(
                f"The '{SecretSlot.CLIENT_SECRET.value}' credential of this connection could not be read "
                f"({type(exc).__name__}) — set it and test again."
            ) from exc
        record_audit_event(
            self._db,
            entity_type="integration_secret_ref",
            entity_id=self._connection.id,
            tenant_id=self._connection.tenant_id,
            action="secret_resolved",
            actor_id=self._actor_id,
            reason=f"slot={SecretSlot.CLIENT_SECRET.value} purpose={self._purpose}",
        )
        return value

    def _cache_key(self) -> Hashable:
        return (self._connection.version, self._connection.rotated_at)

    def _enrols_a_user(self) -> bool:
        return self._environment.grant is Grant.USER_ENROLLMENT

    def _access_token(self) -> str:
        if self._enrols_a_user() and self._user is None:
            raise ProviderMemberRequiredError(self._no_user_reason or NO_ACTOR_REASON)
        return self._oauth.access_token(
            connection_id=self._connection.id,
            cache_key=self._cache_key(),
            user=self._user,
            client_id=self._client_id(),
            resolve_client_secret=self._resolve_client_secret,
        )

    # -- the one choke point ------------------------------------------------

    def _request(
        self,
        operation: str,
        method: str,
        path: str,
        params: Mapping[str, str | int | bool] | _Params | None = None,
        *,
        empty_on_404: bool = False,
        judge: Callable[[dict[str, Any]], None] | None = None,
        _retry_auth: bool = True,
    ) -> dict[str, Any]:
        """Every identAPI request. The token is obtained (and, if it has to
        be requested, metered as its own `oauth_token` row) before the
        request's own `provider_request` block opens, so a login failure is
        never filed under the operation. Inside the block: one attempt per
        row, a timeout or 5xx retried once, and the answer judged before the
        block closes so a refused answer is this request's own `ERROR` —
        `judge`, when given, reads the accepted body inside the block too and
        raises to refuse it (KAN-892: a tree answer that ignored its scope)."""

        token = self._access_token()
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        url = f"{self._base_url}{path}"
        try:
            with provider_request(operation, is_timeout=is_timeout) as request:
                response = call_with_retry(
                    lambda: request.attempt(lambda: self._send(request, operation, method, url, params, headers))
                )
                body = self._accept(operation, response, empty_on_404=empty_on_404)
                if judge is not None:
                    judge(body)
                return body
        except _Unauthorized:
            if not _retry_auth:
                raise ProviderRejectedError(
                    f"{operation}: the identAPI refused the access token twice (HTTP 401) — "
                    "check the client id and the client secret of this connection."
                ) from None
            # Production drops only this user's token; a sandbox connection's
            # one shared token is the connection's (user id None).
            invalidate_tokens(
                self._connection.id, self._user.user_id if self._enrols_a_user() and self._user else None
            )
            return self._request(
                operation, method, path, params, empty_on_404=empty_on_404, judge=judge, _retry_auth=False
            )

    def _send(
        self,
        request: ProviderRequest,
        operation: str,
        method: str,
        url: str,
        params: Mapping[str, str | int | bool] | _Params | None,
        headers: dict[str, str],
    ) -> httpx.Response:
        """The one place `self._http` is used. A transport failure or a 5xx
        is a `ProviderTransportError` (what `call_with_retry` retries); any
        other answer is returned for `_accept` to judge, unretried. Every
        answer's status — and a refusal's json:api `title`, never its
        `detail` — goes on this attempt's call-log row first (KAN-767)."""

        try:
            query: list[tuple[str, str | int | float | bool | None]] | None = None
            if params:
                pairs = params.items() if isinstance(params, Mapping) else params
                query = [(key, str(value)) for key, value in pairs]
            response = self._http.request(method, url, params=query, headers=headers)
        except Exception as exc:
            raise transport_error(f"{operation}: the request to the identAPI failed ({type(exc).__name__}).", exc) from exc
        request.note_response(
            response.status_code,
            provider_error=_json_api_title_text(response) if response.status_code >= 400 else None,
        )
        if response.status_code >= 500:
            raise ProviderTransportError(f"{operation}: the identAPI answered HTTP {response.status_code}.")
        return response

    @staticmethod
    def _accept(operation: str, response: httpx.Response, *, empty_on_404: bool) -> dict[str, Any]:
        status = response.status_code
        if status == 401:
            raise _Unauthorized(f"{operation}: HTTP 401")
        if status == 403:
            raise ProviderNotEntitledError(operation, provider_error=_json_api_title_text(response))
        if status in (400, 422):
            raise ProviderRequestError(
                f"{operation}: the identAPI refused the request (HTTP {status}){_json_api_title(response)}.",
                http_status=status, provider_error=_json_api_title_text(response),
            )
        if status == 404 and empty_on_404:
            # Not in the OpenAPI document's response list for any endpoint —
            # an inference: read as "nothing found" for a lookup (the probes),
            # which is what json:api's `dataIsEmpty` expresses on a 200. The
            # access check never asks for it: a 404 on `/caption/code` is a
            # retired path, not a connected account (KAN-488 review F5).
            return _NotFoundBody(data=[], meta={"totalCount": 0, "dataIsEmpty": True})
        if status != 200:
            raise ProviderTransportError(f"{operation}: the identAPI answered HTTP {status}.")
        try:
            body = response.json()
        except ValueError as exc:
            raise ProviderTransportError(f"{operation}: the identAPI answered with a body that is not JSON.") from exc
        if not isinstance(body, dict):
            raise ProviderTransportError(f"{operation}: the identAPI answered with a body that is not a json:api object.")
        return body

    # -- what is built today ----------------------------------------------------

    def fetch_code_captions(self, lang: str = "de") -> dict[str, Any]:
        """`GET /caption/code?lang=` — every coded vocabulary of the API in
        one language. Succeeds for any licence, which is what makes it the
        access check of *Test connection* (ADR-111 §3 makes it the code map's
        source in KAN-547)."""

        return self._request(OP_CAPTION_CODE, "GET", "/caption/code", {"lang": lang})

    # The six entitlement probes — one documented call per licence option
    # (`services/entitlement_probes.py`), each the request its feature sends
    # (KAN-918). Each returns the json:api body; what a refusal means is the
    # probe service's to judge.

    def probe_ident_basis(self) -> dict[str, Any]:
        # The catalogue read every identification and open sends (first page).
        return self._vehicle_catalog_body("autoi", PROBE_FZ_KEY_CATALOG)

    def probe_ausstattung(self) -> dict[str, Any]:
        # The options tab's first page (KAN-918), never the all-years list no feature asks.
        return self._options_page(PROBE_FZ_KEY_OPTIONS, model_year=PROBE_MODEL_YEAR_OPTIONS, page_number=1)

    def probe_bewertung(self) -> dict[str, Any]:
        # The valuation's residual-table request (KAN-918), with its required query.
        return self._residual_table_body(
            fz_key=PROBE_FZ_KEY_RESIDUAL, model_year=PROBE_MODEL_YEAR_RESIDUAL,
            first_registration=PROBE_FIRST_ADMISSION_RESIDUAL, mileage_km=PROBE_KILOMETRES_RESIDUAL, option_keys=[],
        )

    def probe_vin(self) -> dict[str, Any]:
        # The request the VIN rung sends (KAN-549, option A): the `vin` row
        # that gates the rung is the answer of that same request.
        return self._vehicle_build_body("vin", PROBE_VIN, operation=OP_VEHICLE_VIN)

    def probe_pneu(self) -> dict[str, Any]:
        return self._tyre_specs_body(PROBE_TYPE_APPROVAL_TYRES)

    def probe_energielabel(self) -> dict[str, Any]:
        return self._energy_label_body(PROBE_TYPE_APPROVAL_ENERGY)

    # -- identification (KAN-547) --------------------------------------------------

    def fetch_captions(self, lang: str) -> list[CaptionData]:
        return parse.parse_captions(self.fetch_code_captions(lang))

    def _vehicle_build(
        self, identifier_type: str, identifier: str, *, operation: str = OP_VEHICLEBUILD
    ) -> list[BuiltVehicleData]:
        """`GET /vehiclebuild/{type}/{id}?needAutoiKeyIfExists`: the registered
        vehicle(s) and, where the provider resolved one, the catalogue variant
        each belongs to — one answer, one row in the call log. A 404 and an
        empty `data` both read as "nothing registered under this identifier"."""

        return parse.parse_built_vehicles(self._vehicle_build_body(identifier_type, identifier, operation=operation))

    def _vehicle_build_body(self, identifier_type: str, identifier: str, *, operation: str) -> dict[str, Any]:
        return self._request(
            operation,
            "GET",
            f"/vehiclebuild/{identifier_type}/{quote(identifier, safe='')}",
            [("needAutoiKeyIfExists", "true")],
            empty_on_404=True,
        )

    def identify_by_vrn(self, stammnummer: str) -> list[BuiltVehicleData]:
        return self._vehicle_build("vrn", stammnummer)

    def identify_by_plate(self, plate: str) -> list[BuiltVehicleData]:
        return self._vehicle_build("licenseplate", plate)

    def identify_by_vin(self, vin: str) -> list[BuiltVehicleData]:
        """KAN-549: `GET /vehiclebuild/vin/{vin}?needAutoiKeyIfExists`, one
        `vehicle_vin` row — the built car with its catalogue variant and spec
        block, like the plate and Stammnummer lookups. Behind the licence
        option `vin` (not in the test licence, ADR-113): the caller asks only
        when the connection's probed `vin` row is granted."""

        return self._vehicle_build("vin", vin, operation=OP_VEHICLE_VIN)

    def _vehicle_catalog(self, identifier_type: str, identifier: str) -> list[VariantMasterData]:
        """`GET /vehiclecatalog/{type}/{id}` — the first provider page (10)
        of catalogue variants; no further page is ever fetched (ADR-112 (4))."""

        return parse.parse_variants(self._vehicle_catalog_body(identifier_type, identifier))

    def _vehicle_catalog_body(self, identifier_type: str, identifier: str) -> dict[str, Any]:
        return self._request(
            OP_VEHICLECATALOG,
            "GET",
            f"/vehiclecatalog/{identifier_type}/{identifier}",
            _FIRST_PAGE,
            empty_on_404=True,
        )

    def find_variants_by_type_approval(self, type_approval_number: str) -> list[VariantMasterData]:
        return self._vehicle_catalog("typeapproval", type_approval_number)

    def find_variants_by_werkscode(self, werkscode: str) -> list[VariantMasterData]:
        return self._vehicle_catalog("factorycode", werkscode)

    def fetch_variant(self, fz_key: str) -> VariantMasterData | None:
        return next((v for v in self._vehicle_catalog("autoi", fz_key) if v.fz_key == fz_key), None)

    def find_best_match(
        self,
        *,
        typ_sch_nr: str,
        neupreis: int,
        modell_bez: str | None = None,
        eurotax_code: str | None = None,
        getriebe: str | None = None,
        tueren: int | None = None,
    ) -> BestMatchResult:
        """`GET /vehiclematch/typeapproval/{nr}/{newPriceCatalog}` (FR-C-02
        step 5). The provider's `matchCode` is 1 for an exact match and 2 for
        the best of several — the two codes the configuration records; a
        match the provider could not make (`None`, or no vehicle in the
        answer) is raised as `KeyError`, which the waterfall reads as "no
        best match", exactly as the mock does."""

        params: list[tuple[str, str]] = []
        if modell_bez:
            params.append(("version", modell_bez))
        if eurotax_code:
            params.append(("eurotaxCode", eurotax_code))
        if getriebe:
            params.append(("gearbox", getriebe))
        if tueren is not None:
            params.append(("doors", str(tueren)))
        body = self._request(
            OP_VEHICLEMATCH, "GET", f"/vehiclematch/typeapproval/{typ_sch_nr}/{int(neupreis)}", params, empty_on_404=True
        )
        items = parse.data_items(body)
        match = items[0] if items else None
        matched = match.get("vehicle") if match else None
        vehicle = parse.parse_variant(matched) if isinstance(matched, dict) else None
        code = match.get("matchCode") if match else None
        if vehicle is None or not isinstance(code, int) or isinstance(code, bool) or code not in (1, 2):
            raise KeyError(f"The identAPI found no match for Typenschein {typ_sch_nr!r} at {int(neupreis)}.")
        return BestMatchResult(vehicle=vehicle, match_code=code)

    # -- catalogue browse (KAN-548) -------------------------------------------------

    @staticmethod
    def _vehicle_type_segment(vehicle_kind_code: str) -> str:
        segment = parse.VEHICLE_TYPE_SEGMENTS.get(vehicle_kind_code)
        if segment is None:
            raise ProviderRequestError(
                f"{vehicle_kind_code!r} is not an identAPI vehicle type (01 passenger, 02 utility, 03 moto)."
            )
        return segment

    def list_catalogue_brands(self, *, vehicle_kind_code: str) -> list[CatalogueBrandData]:
        segment = self._vehicle_type_segment(vehicle_kind_code)
        return parse.parse_brands(self._request(OP_VEHICLECATALOG, "GET", f"/vehiclecatalog/brand/{segment}"))

    def fetch_catalogue_tree(self, *, vehicle_kind_code: str, brand: str) -> CatalogueTreeData:
        """KAN-892 — the tree of ONE brand and ONE vehicle type, one request:
        `GET /vehiclecatalog/brands?brand=<brand>&vehicleType=<segment>&lang=de&modelGeneration=true`.
        auto-i-dat lets this brand-level data be stored and shared (its mail
        of 2026-12-01; ADR-112 as amended); the all-brands form (`?brand`
        without a value) would be the whole catalogue and `extended` is
        licence-protected, so a blank brand is refused here, before anything
        is sent, and `extended` is never a parameter. `modelGeneration` (KAN-917;
        Anto, 2026-12-02, amending ADR-112) asks for the model groups the tree
        otherwise leaves out for most models; it widens nothing — the same
        brand, the same type, one request.

        The answer is judged inside the request's metering block, so a refused
        one is this request's own `ERROR` row: an answer with no block of this
        brand, or with vehicle types none of them this one, or one that says it
        is paged (`links.next` — a part must never be stored as the whole tree)
        is a `ProviderAnswerOutOfScopeError`, never charged to the breaker (one
        brand answered out of scope must not switch off identification). A 404
        and an empty `data` both read as an empty tree — the provider's coherent
        «nothing for this brand», never charged either; the caller decides what
        an empty tree is worth (it is never a snapshot)."""

        segment = self._vehicle_type_segment(vehicle_kind_code)
        scoped = " ".join(brand.split()) if brand else ""
        if not scoped:
            raise ProviderRequestError(
                "A catalogue tree is fetched for one brand: the identAPI is never asked for every brand at once "
                "(KAN-892, ADR-112 (4))."
            )
        params = [
            ("brand", scoped),
            ("vehicleType", segment),
            ("lang", CATALOGUE_TREE_LANGUAGE),
            ("modelGeneration", "true"),
        ]
        read: list[CatalogueTreeData] = []

        def judge(body: dict[str, Any]) -> None:
            if parse.has_next_page(body):
                raise ProviderAnswerOutOfScopeError(
                    f"{OP_VEHICLECATALOG_BRANDS}: the tree came paged — a part is never stored as the whole (KAN-892)."
                )
            try:
                read.append(parse.parse_catalogue_tree(body, brand=scoped, vehicle_kind_code=vehicle_kind_code))
            except parse.CatalogueTreeScopeError as exc:
                raise ProviderAnswerOutOfScopeError(f"{OP_VEHICLECATALOG_BRANDS}: {exc} — not stored (KAN-892).") from exc

        self._request(OP_VEHICLECATALOG_BRANDS, "GET", "/vehiclecatalog/brands", params, empty_on_404=True, judge=judge)
        return read[-1]

    # -- KAN-211 (ADR-123): the details loaded once per Betrieb on open ------------

    def fetch_variant_with_colours(self, fz_key: str) -> VariantColoursData:
        """`GET /vehiclecatalog/autoi/{fzKey}` — one request for the variant's
        master data and its colour options (`colorOptionsData`, on the same
        row; the identAPI has no colour endpoint). A 404 is a missing key,
        raised as the loader expects (`KeyError`). A 200 with no row is not
        (KAN-977): it is `ProviderAnswerEmptyError`, judged inside the block,
        and the log names the answer's members and `meta`'s counts.

        KAN-917: an answer **with** rows, none of them carrying the FzKey
        asked, is not a missing key: reading it as one told the dealer
        «auto-i-dat führt diese Variante nicht mehr» after a 200 (the ticket
        has the evidence). It is judged
        inside the request's block as `ProviderAnswerOutOfScopeError` (the
        row `ERROR`, the breaker not charged), and the log names the first
        row's field names only — never a value — so the shape can be read."""

        read: list[VariantColoursData | None] = []

        def judge(body: dict[str, Any]) -> None:
            rows = parse.data_items(body)
            answer = parse.parse_variant_with_colours(body, fz_key=fz_key)
            if answer is None and rows:
                logger.warning(
                    "%s: %d row(s) answered for one FzKey, none matching; the first row's fields: %s",
                    OP_VEHICLECATALOG, len(rows), ", ".join(sorted(str(name) for name in rows[0])[:80]),
                )
                raise ProviderAnswerOutOfScopeError(
                    f"{OP_VEHICLECATALOG}: {len(rows)} row(s) answered, none with the FzKey asked (KAN-917)."
                )
            if not rows and not isinstance(body, _NotFoundBody):
                # KAN-977: a 200 with no row is no vanished key — on staging
                # the same FzKey's options and images loaded in the same open.
                # Its member names and meta's counts (never a value) say what
                # came back, for auto-i.
                logger.warning(
                    "%s: no row answered for one FzKey; the answer's members: %s; meta: %s",
                    OP_VEHICLECATALOG, ", ".join(sorted(str(name) for name in body)[:20]), _meta_shape(body.get("meta")),
                )
                raise ProviderAnswerEmptyError(
                    f"{OP_VEHICLECATALOG}: HTTP 200 with no row for the FzKey asked (KAN-977).", http_status=200
                )
            read.append(answer)

        self._request(
            OP_VEHICLECATALOG,
            "GET",
            f"/vehiclecatalog/autoi/{quote(fz_key, safe='')}",
            _FIRST_PAGE,
            empty_on_404=True,
            judge=judge,
        )
        answer = read[-1] if read else None
        if answer is None:
            raise KeyError(f"The identAPI knows no catalogue variant with FzKey {fz_key!r}.")
        return answer

    def fetch_options(self, fz_key: str, *, model_year: int) -> list[VariantOptionData]:
        """`GET /vehicleoption/catalog/autoi/{fzKey}/modelyear/{year}` — every
        option of the one car the user opened (Anto, 2026-11-08: all options,
        searchable). The endpoint carries json:api paging (10 a page), so this
        is the one bounded walk over `page[number]` in the codebase (ADR-123,
        allow-listed by name in `test_no_bulk_catalogue_retrieval.py`): it
        follows `links.next` for this FzKey alone, never past
        `OPTIONS_PAGE_CAP` pages, each page its own call-log row. Model year 0
        is the provider's "currently available equipment" for a car still in
        production."""

        options: list[VariantOptionData] = []
        for page_number in range(1, OPTIONS_PAGE_CAP + 1):
            body = self._options_page(fz_key, model_year=model_year, page_number=page_number)
            page = parse.parse_options(body)
            options.extend(page)
            has_next = parse.has_next_page(body)
            # KAN-1023: one line per page — the page asked, the rows it held and
            # `meta`'s counts (KAN-977's shape: counts, never a value) — so the
            # stored options can be read against the provider's `totalCount`.
            logger.info(
                "options of FzKey %s: page[number]=%d answered %d rows, links.next %s, meta: %s",
                fz_key, page_number, len(page), "present" if has_next else "absent", _meta_shape(body.get("meta")),
            )
            if not page or not has_next:
                break
        else:
            logger.warning(
                "options of FzKey %s stopped at the page cap (%d pages): the list is cut off", fz_key, OPTIONS_PAGE_CAP
            )
        return options

    def _options_page(self, fz_key: str, *, model_year: int, page_number: int) -> dict[str, Any]:
        """One page of `fetch_options`' request — the options probe sends page 1 of it."""

        return self._request(
            OP_VEHICLEOPTION_CATALOG,
            "GET",
            f"/vehicleoption/catalog/autoi/{quote(fz_key, safe='')}/modelyear/{int(model_year)}",
            [
                ("lang", "de"),
                ("stringify", "true"),
                ("page[size]", str(PROVIDER_PAGE_SIZE)),
                ("page[number]", str(page_number)),
            ],
            empty_on_404=True,
        )

    def fetch_tyre_specs(self, *, type_approval_number: str) -> list[VariantTyreSpecData]:
        """`GET /tyresandrims/typeapproval/{nr}` — one request; without a
        `tyreType` filter the answer carries both seasons, each row naming
        its own (so no request per season)."""

        return parse.parse_tyre_specs(self._tyre_specs_body(type_approval_number))

    def _tyre_specs_body(self, type_approval_number: str) -> dict[str, Any]:
        return self._request(
            OP_TYRESANDRIMS_TYPEAPPROVAL,
            "GET",
            f"/tyresandrims/typeapproval/{quote(type_approval_number, safe='')}",
            [("lang", "de")],
            empty_on_404=True,
        )

    def fetch_images(self, fz_key: str) -> list[VariantImageData]:
        """`GET /image/vehicle/{fzKey}` — one request, every size and
        perspective the provider holds (no request per size)."""

        body = self._request(OP_IMAGE_VEHICLE, "GET", f"/image/vehicle/{quote(fz_key, safe='')}", empty_on_404=True)
        return parse.parse_images(body)

    def fetch_energy_label(self, *, type_approval_number: str) -> list[EnergyLabelData]:
        """`GET /energylabel/info/typeapproval/{nr}` — one request; one row
        per gearbox, each with the class and the year it is valid for."""

        return parse.parse_energy_labels(self._energy_label_body(type_approval_number))

    def _energy_label_body(self, type_approval_number: str) -> dict[str, Any]:
        return self._request(
            OP_ENERGYLABEL_INFO,
            "GET",
            f"/energylabel/info/typeapproval/{quote(type_approval_number, safe='')}",
            [("lang", "de")],
            empty_on_404=True,
        )

    @staticmethod
    def _valuation_params(option_keys: Sequence[int], extra: _Params = ()) -> list[tuple[str, str]]:
        params = [("lang", lang) for lang in VALUATION_LANGUAGES]
        params += [(f"option[{index}].key", str(key)) for index, key in enumerate(option_keys)]
        return [*params, *extra]

    def fetch_vehicle_valuation(
        self, *, fz_key: str, model_year: int, first_registration: dt.date, mileage_km: int, option_keys: list[int]
    ) -> VehicleValuationData:
        """KAN-552: `GET /vehiclevaluation/{fzKey}/{modelYear}/{firstAdmission}/{kilometreState}`,
        one `vehiclevaluation` row — the options by their OptKey, the screen and
        print messages in the four languages. A 404 reads as "no valuation"."""

        body = self._request(
            OP_VEHICLEVALUATION,
            "GET",
            f"/vehiclevaluation/{quote(fz_key, safe='')}/{model_year}/{first_registration.isoformat()}/{mileage_km}",
            self._valuation_params(option_keys),
            empty_on_404=True,
        )
        return parse.parse_vehicle_valuation(body)

    def fetch_residual_table(
        self, *, fz_key: str, model_year: int, first_registration: dt.date, mileage_km: int, option_keys: list[int]
    ) -> ResidualTableData:
        """KAN-552: `GET /residualvalue/{fzKey}/{modelYear}?firstAdmission&kilometreState`,
        one `residualvalue_table` row — the whole predefined table for a used
        car; never a loop over durations or km bands."""

        return parse.parse_residual_table(
            self._residual_table_body(
                fz_key=fz_key, model_year=model_year, first_registration=first_registration,
                mileage_km=mileage_km, option_keys=option_keys,
            )
        )

    def _residual_table_body(
        self, *, fz_key: str, model_year: int, first_registration: dt.date, mileage_km: int, option_keys: list[int]
    ) -> dict[str, Any]:
        """`fetch_residual_table`'s request — the valuation probe sends it as is."""

        return self._request(
            OP_RESIDUALVALUE_TABLE,
            "GET",
            f"/residualvalue/{quote(fz_key, safe='')}/{model_year}",
            self._valuation_params(
                option_keys, (("firstAdmission", first_registration.isoformat()), ("kilometreState", str(mileage_km)))
            ),
            empty_on_404=True,
        )


def _json_api_title_text(response: httpx.Response) -> str | None:
    """The json:api error body's `title` — a short, bounded summary of the
    problem ("Bad Request", "Forbidden") — at most 80 characters, or None.
    Read at the top level (the body the identAPI's own documentation shows)
    or from `errors[0]` (json:api's error-object list; which of the two the
    live service sends is not verified yet, KAN-767). Its free-text `detail`
    is never read, as the token endpoint's `error_description` is not: a
    server's prose is never persisted into a message every dealer manager can
    read, nor into the call log (`errors.py`'s rule; KAN-488 review F6)."""

    try:
        body = response.json()
    except ValueError:
        return None
    if not isinstance(body, dict):
        return None
    title = body.get("title")
    if not isinstance(title, str):
        errors = body.get("errors")
        first = errors[0] if isinstance(errors, list) and errors else None
        title = first.get("title") if isinstance(first, dict) else None
    if not isinstance(title, str):
        return None
    return title.strip()[:80] or None


def _json_api_title(response: httpx.Response) -> str:
    """`_json_api_title_text` as `last_error`'s suffix: «: <title>», or nothing."""

    title = _json_api_title_text(response)
    return f": {title}" if title else ""


# -- the gateway's factory -----------------------------------------------------


_HttpClientFactory = Callable[[], httpx.Client]
# One HTTP client per process for the identAPI and one for the authorization
# server: connection pooling, no credential held (the Bearer token travels
# per request in a header). Replaced in tests by a client over
# `httpx.MockTransport` (`set_http_client_factory`).
_http_client_factory: _HttpClientFactory = build_http_client
_shared_http: httpx.Client | None = None


def set_http_client_factory(factory: _HttpClientFactory | None) -> None:
    """Test-only: the next adapter is built over `factory()`; `None` restores
    the real client."""

    global _http_client_factory, _shared_http
    _http_client_factory = factory or build_http_client
    _shared_http = None


def _http_client() -> httpx.Client:
    global _shared_http
    if _shared_http is None:
        _shared_http = _http_client_factory()
    return _shared_http


# The three ways a production call can have nobody to enrol, each its own
# sentence in `last_error` (Nexotec staff read it; a dealer reads `member_required`).
# A sandbox call enrols nobody and meets none of them (KAN-765).
NO_ACTOR_REASON = NO_USER_TO_ENROL_REASON
NO_TENANT_REASON = (
    "This connection belongs to no business, so there is no user auto-i could enrol — "
    "the identAPI service account is configured on a business's connection."
)
NOT_ACTING_IN_BETRIEB_REASON = (
    "The signed-in user is not a member of this connection's business, so auto-i cannot enrol them for it — "
    "test the connection as a member of that business (platform staff included)."
)


def enrolled_user_for(
    db: Session, connection: IntegrationConnection, actor_id: uuid.UUID | None
) -> tuple[EnrolledUser | None, str | None]:
    """The acting user as auto-i wants them named — through `platform.public`,
    the one door into the platform context — or `None` with the reason the
    adapter raises before anything is sent: no actor (a job with no user), a
    connection without a Betrieb, or an actor who does not act in it (platform
    staff testing a dealer's connection, KAN-488 review finding 9)."""

    # Imported here, not at module scope: `app.integration` imports this
    # adapter on load, and an eager import would make every import of the
    # integration package load `app.platform.public` too (the architecture
    # test that proves the submodule fallback in a fresh interpreter
    # noticed). The door stays the same: `platform.public`, nothing else.
    from app.platform.public import get_active_user_acting_in, ui_language_of

    if actor_id is None:
        return None, NO_ACTOR_REASON
    if connection.tenant_id is None:
        return None, NO_TENANT_REASON
    user = get_active_user_acting_in(db, dealership_id=connection.tenant_id, user_id=actor_id)
    if user is None:
        return None, NOT_ACTING_IN_BETRIEB_REASON
    return (
        EnrolledUser(
            user_id=str(user.id),
            email=user.email,
            first_name=user.first_name,
            last_name=user.last_name,
            language=enrolment_language_tag(ui_language_of(db, user_id=user.id)),
        ),
        None,
    )


# KAN-585: the four UI languages as the BCP 47 tags auto-i's enrolment reads
# from `Accept-Language` — Swiss regional variants, as the de-CH default was.
_ENROLMENT_LANGUAGE_TAGS = {"de": "de-CH", "fr": "fr-CH", "it": "it-CH", "en": "en-CH"}


def enrolment_language_tag(ui_language: str | None) -> str:
    """The `Accept-Language` tag for a user's UI language (`de`/`fr`/`it`/`en`);
    `de-CH` when none is known or the stored value is not one of the four."""

    return _ENROLMENT_LANGUAGE_TAGS.get((ui_language or "").lower(), "de-CH")


def _build_ident_adapter(
    db: Session, connection: IntegrationConnection, actor_id: uuid.UUID | None, purpose: str
) -> AutoIDatIdentAdapter:
    """The `_ADAPTER_FACTORIES["auto_i_dat"]` entry (services/gateway.py).
    Builds no network connection and resolves no secret: the first token
    request, inside the caller's `call_capability` block, does both. The
    connection's environment chooses the hosts and the grant (KAN-765); only
    the enrollment grant reads the acting user."""

    http = _http_client()
    environment = environment_for(connection.environment)
    user: EnrolledUser | None = None
    no_user_reason: str | None = None
    if environment.grant is Grant.USER_ENROLLMENT:
        user, no_user_reason = enrolled_user_for(db, connection, actor_id)
    return AutoIDatIdentAdapter(
        db=db,
        connection=connection,
        http=http,
        oauth=AutoiOAuthClient(http, environment=environment),
        actor_id=actor_id,
        purpose=purpose,
        environment=environment,
        user=user,
        no_user_reason=no_user_reason,
    )


def _register() -> None:
    # Imported lazily: services/gateway.py imports the adapters package's
    # mock directly, and nothing in adapters/ imports gateway.py at module
    # scope. `auto_i_dat` resolves to the identAPI adapter (ADR-111).
    from app.integration.services.gateway import register_adapter_factory

    register_adapter_factory("auto_i_dat", _build_ident_adapter)


_register()
