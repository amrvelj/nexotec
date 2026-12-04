"""KAN-485 — no provider is ever asked for its whole catalogue.

Anto's ruling, 2026-10-29: the auto-i-dat agreement permits single lookups
only (identAPI test agreement §2, §9: no retrieval of all vehicles, no storing
or passing them on), and the demo provider follows the same rule. ADR-023 is
amended accordingly. The full seed and the daily `FzKeyChanged` delta were
removed; this guard keeps them out:

  1. No adapter offers the changed-keys list a mirror is built on
     (`list_changed_keys`; the retired SOAP service's `FzKeyChanged`, kept
     here by name so it never comes back — KAN-550 removed the SOAP adapter,
     the guard stays whole).
  2. Nothing under `app/` or `scripts/` calls or names it, and the old bulk
     entry points (`seed_tenant_catalogue`, `run_daily_delta_for_tenant`) do
     not come back under those names. **The identAPI's own changed-keys list
     is refused the same way** (KAN-589): its path `/vehiclecatalog/mutations`
     (`GET /vehiclecatalog/mutations/{sinceDate}`, «Get catalog mutations») in
     any string under `app/` or `scripts/` — also assembled by `+` or an
     f-string from literals, names bound once to a literal and such names
     read as attributes (`self.BASE`; KAN-655). Out of reach, deliberately:
     an instance attribute set in `__init__`, a constant imported from another
     module (both need resolution across scopes or modules), and `%`,
     `.format()`, `"/".join(...)` and `+=` (reading those as paths would
     need evaluation and invites false positives); the literal path itself
     is still refused in any of them — and a method
     named for it (`fetch_catalog_mutations`, `fetchCatalogMutations`, … — any
     name holding `catalogmutations`, `cataloguemutations` or `mutationssince`
     once lower-cased with its underscores removed; on an adapter, any name
     holding `mutations` at all, `fetch_mutations` included).
  3. No daily job reaches a vehicle-data or catalogue provider through the
     gateway (the step every catalogue and vehicle-data call takes), and no
     daily job reaches any provider at all, except **two ruled exceptions**
     (KAN-798, amending ADR-205), both Google Business Profile and both per
     binding over the push's own fields, never a catalogue: the drift check
     (`integration.business_profile.drift_check`) reads each bound location
     back, and the horizon push (`integration.business_profile.horizon_push`,
     KAN-793) sends a closed day that entered the one-year horizon. A
     connected-account grant's revoker (KAN-559's daily repair) is not a
     gateway provider.
  4. **The identAPI's pages are never walked** (ADR-112 (4), KAN-548): the
     provider page parameter (`page[number]`) is written in the identAPI
     adapter alone, and no catalogue query (`search_catalogue_variants`,
     `facet_values`, `list_catalogue_brands`, `list_catalogue_model_groups`,
     since KAN-892 the tree's `fetch_catalogue_tree` / `ensure_tree` / `_tree`,
     and since KAN-211 the detail loaders and `load_on_open`) is called
     inside a `for`/`while` body anywhere under `app/` or `scripts/` — one
     user request is one provider page, and a loop over pages is how a
     mirror would be built. **One ruled exception** (ADR-123, KAN-211): the
     option list of the ONE car the user opened is followed page by page in
     `fetch_options`, bounded by `OPTIONS_PAGE_CAP`, pinned by
     `test_the_options_walk_is_bounded_by_the_page_cap`.
  5. **The brand tree is one brand and one vehicle type** (KAN-892, ADR-112
     and ADR-023 as amended on auto-i-dat's mail of 2026-12-01: the
     brand-scoped tree of `GET /vehiclecatalog/brands` may be stored and
     shared; the whole catalogue in one go, a daily or bulk refresh, the
     mutations list and `extended` stay forbidden). `fetch_catalogue_tree`
     joins the catalogue queries of guard 4 (never inside a loop or a
     comprehension); its path is written in the identAPI adapter alone, as
     the bare path (the brand travels as a parameter, so `?brand` without a
     value cannot be spelled anywhere); `extended` is no string anywhere
     under `app/` or `scripts/`; and both adapters refuse a blank brand
     before anything is sent, sending exactly one request with exactly the
     brand, the vehicle type, the language and the model-generation flag
     otherwise (the flag since KAN-917, Anto's ruling of 2026-12-02 amending
     ADR-112: without it the tree carries no model group for most models).

Self-tests prove the scanner catches each shape.
"""

import ast
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select

from app import worker
from app.core import daily_scheduler
from app.integration.adapters.auto_i_dat_ident import AutoIDatIdentAdapter
from app.integration.adapters.auto_i_dat_mock import MockAutoIDatAdapter
from app.integration.adapters.base import ProviderAdapter
from app.integration.models.connection import ConnectionEnvironment
from app.integration.models.provider import IntegrationProvider
from app.integration.schemas.connection import ConnectionCreate
from app.integration.services import connections as connection_service
from app.integration.services import gateway
from app.integration.services.gbp_link import GBP_PROVIDER_CODE
from tests.integration import test_kan226_business_profile as gbp_link_tests
from tests.integration import test_kan226_business_profile_drift as gbp_drift_tests
from tests.integration import test_kan226_business_profile_push as gbp_push_tests

# The Business Profile fixtures (fake Google, Nexotec's client connection, a Betrieb with a site).
google = gbp_link_tests.google
client_connection = gbp_link_tests.client_connection
betrieb = gbp_drift_tests.betrieb
_gbp_bind = gbp_push_tests._bind

_REPO = Path(__file__).resolve().parent.parent.parent
_SCANNED_ROOTS = (_REPO / "app", _REPO / "scripts")

_FORBIDDEN_DATENNAMEN = {"FzKeyChanged"}
_FORBIDDEN_NAMES = {"list_changed_keys", "seed_tenant_catalogue", "run_daily_delta_for_tenant"}
# KAN-589: the identAPI's changed-keys list. Its path is refused as a substring
# (an f-string's literal parts are string constants too), so a full URL, a
# relative path or `"/vehiclecatalog/mutations/" + since` are all caught.
_FORBIDDEN_PATHS = ("/vehiclecatalog/mutations",)
# …and an adapter method named for it, whatever the verb or the spelling. Names
# are compared lower-cased with their underscores removed (KAN-655), so
# `fetchCatalogMutations`, `fetch_catalog_mutations` and `FetchCatalogueMutations`
# are one name.
_FORBIDDEN_NAME_FRAGMENTS = ("catalogmutations", "cataloguemutations", "mutationssince")
# On an adapter — the class that talks to a provider — any name holding
# «mutations» is the endpoint whatever its verb (`fetch_mutations`,
# `get_mutations(since)`): an adapter has no other mutations to offer.
_ADAPTER_ROOT = "app/integration/adapters/"
_ADAPTER_NAME_FRAGMENT = "mutations"


def _normalised(name: str) -> str:
    return name.lower().replace("_", "")


def _forbidden_name(name: str, *, on_adapter: bool = False) -> bool:
    normalised = _normalised(name)
    return (
        name in _FORBIDDEN_NAMES
        or any(fragment in normalised for fragment in _FORBIDDEN_NAME_FRAGMENTS)
        or (on_adapter and _ADAPTER_NAME_FRAGMENT in normalised)
    )


def _string_constants(tree: ast.AST) -> dict[str, str]:
    """Every name bound once to a plain string literal (`BASE = "/vehiclecatalog"`),
    so a path assembled from named constants reads as the path it builds. A
    name bound twice is left out rather than guessed."""

    bound: dict[str, list[object]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        else:
            continue
        for target in targets:
            if isinstance(target, ast.Name):
                literal = value.value if isinstance(value, ast.Constant) and isinstance(value.value, str) else None
                bound.setdefault(target.id, []).append(literal)
    return {name: values[0] for name, values in bound.items() if len(values) == 1 and isinstance(values[0], str)}


def _assembled_strings(tree: ast.AST, constants: dict[str, str]) -> list[tuple[str, int]]:
    """The literal text of every string assembled from parts — a `+` chain
    (`"/vehiclecatalog" + "/mutations/" + since`, `BASE + MUTATIONS + d`,
    `self.BASE + "/mutations/"`) or an f-string interpolating named constants
    (`f"{CATALOG}/mutations/{since}"`, `f"{CATALOG}{MUTATIONS}"`; KAN-655).
    A part that is a once-bound string name — bare, or as an attribute such
    as `self.BASE` / `cls.BASE` — reads as its text; any other part (a
    variable, a call, a formatted value with a conversion or format spec) is
    a break, so only adjacent known parts are joined: two unrelated strings
    around a variable never meet."""

    def _known(node: ast.expr) -> str | None:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.Name):
            return constants.get(node.id)
        if isinstance(node, ast.Attribute):
            return constants.get(node.attr)
        return None

    def _parts(node: ast.expr) -> list[str | None]:
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return _parts(node.left) + _parts(node.right)
        if isinstance(node, ast.JoinedStr):
            parts: list[str | None] = []
            for value in node.values:
                if isinstance(value, ast.FormattedValue):
                    plain = value.conversion == -1 and value.format_spec is None
                    parts.append(_known(value.value) if plain else None)
                else:
                    parts.append(_known(value))
            return parts
        return [_known(node)]

    inner: set[int] = set()
    found: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        assembled = (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add)) or isinstance(node, ast.JoinedStr)
        if not assembled or id(node) in inner:
            continue
        inner.update(id(child) for child in ast.walk(node) if child is not node)
        run: list[str] = []
        for part in [*_parts(node), None]:
            if part is None:
                if len(run) > 1:
                    found.append(("".join(run), node.lineno))
                run = []
            else:
                run.append(part)
    return found


def _violations(source: str, *, path: str = "") -> list[str]:
    found: list[str] = []
    tree = ast.parse(source)
    on_adapter = path.startswith(_ADAPTER_ROOT)
    for text, lineno in _assembled_strings(tree, _string_constants(tree)):
        if any(forbidden in text.lower() for forbidden in _FORBIDDEN_PATHS):
            found.append(f"path assembled as {text!r} (line {lineno})")
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if node.value in _FORBIDDEN_DATENNAMEN:
                found.append(f"string {node.value!r} (line {node.lineno})")
            elif any(path in node.value.lower() for path in _FORBIDDEN_PATHS):
                found.append(f"path in string {node.value!r} (line {node.lineno})")
        elif isinstance(node, ast.Attribute) and _forbidden_name(node.attr):
            found.append(f"attribute .{node.attr} (line {node.lineno})")
        elif isinstance(node, ast.Name) and _forbidden_name(node.id):
            found.append(f"name {node.id} (line {node.lineno})")
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and _forbidden_name(
            node.name, on_adapter=on_adapter
        ):
            found.append(f"def {node.name} (line {node.lineno})")
        elif isinstance(node, ast.alias) and _forbidden_name(node.name.split(".")[-1]):
            found.append(f"import {node.name} (line {getattr(node, 'lineno', '?')})")
    return found


_PAGE_PARAMETER = "page[number]"
_PAGE_PARAMETER_HOME = "app/integration/adapters/auto_i_dat_ident.py"
# The adapter's catalogue queries and the service functions that wrap them: a
# loop over any of them is how a mirror would be built.
_PAGED_QUERIES = {
    "search_catalogue_variants",
    "facet_values",
    "list_catalogue_brands",
    "list_catalogue_model_groups",
    "browse_variants",
    "compute_facets",
    "list_brands",
    "list_model_groups",
    # the service's own per-field helper: a loop over it is a loop over facet requests
    "_facet",
    # KAN-211 (ADR-123): the details of ONE opened car. A loop over any of them
    # — or over `load_on_open` itself — is a walk over cars, i.e. a mirror.
    "fetch_variant_with_colours",
    "fetch_options",
    "fetch_tyre_specs",
    "fetch_images",
    "fetch_energy_label",
    "load_on_open",
    "reload_details",
    "get_catalogue_specification",  # the read that loads on open: a loop over it is a loop over cars
    # KAN-892: a brand's tree. One per brand the user opened; a loop over it is a walk over brands.
    "fetch_catalogue_tree",
    # KAN-892 PR-2: the cache's entry points — each asks the provider when its data is stale.
    "ensure_tree",
    "ensure_brand_list",
    # KAN-892 PR-3: the browse's own wrapper of `ensure_tree`.
    "_tree",
}
_LOOPS = (ast.For, ast.AsyncFor, ast.While, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
# Loops allowed by name. Empty since KAN-892 PR-3: `compute_facets` once asked
# one facet field after another from the provider (KAN-548); it reads the
# stored tree now, so its loop calls no catalogue query and needs no allowance.
# The list only shrinks: a new entry is a ruling, never a way to pass.
_BOUNDED_FIELD_LOOPS: set[tuple[str, str]] = set()


def _paged_query_calls_in_loops(source: str, *, path: str = "") -> list[str]:
    """Every call of a catalogue query inside a loop body — `for`, `while`
    and every comprehension (nested functions included: a helper defined in
    the loop is still the loop's) — outside the allow-listed functions."""

    tree = ast.parse(source)
    allowed: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and (path, node.name) in _BOUNDED_FIELD_LOOPS:
            allowed.update(id(inner) for inner in ast.walk(node))
    found: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, _LOOPS) or id(node) in allowed:
            continue
        for inner in ast.walk(node):
            if isinstance(inner, ast.Call):
                callee = inner.func
                name = (
                    callee.attr
                    if isinstance(callee, ast.Attribute)
                    else callee.id
                    if isinstance(callee, ast.Name)
                    else None
                )
                if name in _PAGED_QUERIES:
                    found.append(f"{name}() inside a loop (line {inner.lineno})")
    return found


def _page_parameter_mentions(source: str) -> list[str]:
    return [
        f"string {node.value!r} (line {node.lineno})"
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and _PAGE_PARAMETER in node.value
    ]


def _python_files() -> list[Path]:
    return sorted(path for root in _SCANNED_ROOTS for path in root.rglob("*.py"))


def test_the_scan_covers_the_adapters_and_the_sync():
    files = {path.relative_to(_REPO).as_posix() for path in _python_files()}
    for expected in (
        "app/integration/adapters/auto_i_dat_ident.py",
        "app/integration/adapters/auto_i_dat_mock.py",
        "app/vehicle/services/catalogue_sync.py",
        "app/integration/daily_jobs.py",
        "scripts/seed_demo_provider_code_map.py",
    ):
        assert expected in files, expected


@pytest.mark.parametrize(
    "adapter", [ProviderAdapter, MockAutoIDatAdapter, AutoIDatIdentAdapter], ids=lambda a: a.__name__
)
def test_no_adapter_offers_the_changed_keys_list(adapter):
    assert not hasattr(adapter, "list_changed_keys"), (
        f"{adapter.__name__} offers list_changed_keys again — FzKeyChanged is what a full catalogue mirror is "
        "built on, which the provider contract forbids (KAN-485, ADR-023 as amended 2026-10-29)."
    )
    mutations = [name for name in dir(adapter) if _forbidden_name(name, on_adapter=True)]
    assert not mutations, (
        f"{adapter.__name__} offers {mutations} — the identAPI's /vehiclecatalog/mutations is its FzKeyChanged, "
        "the list a catalogue mirror is built on (KAN-589, KAN-485)."
    )


def test_nothing_in_app_or_scripts_retrieves_the_whole_catalogue():
    offending = {
        rel: hits
        for path in _python_files()
        if (hits := _violations(path.read_text(), path=(rel := path.relative_to(_REPO).as_posix())))
    }
    assert not offending, (
        f"Bulk catalogue retrieval is back — single lookups only (KAN-485, ADR-023 as amended 2026-10-29): {offending}"
    )


# The daily jobs that may resolve a provider adapter, and the only provider each may resolve
# (KAN-798, ADR-205 as amended 2026-11-25): Google Business Profile, per binding, the push's own
# fields — the drift check reads them back, the horizon push (KAN-793) sends a closed day that
# entered the one-year horizon. Neither touches a catalogue.
_DAILY_PROVIDER_EXCEPTIONS = {
    "integration.business_profile.horizon_push": {GBP_PROVIDER_CODE},
    "integration.business_profile.drift_check": {GBP_PROVIDER_CODE},
}
# Provider categories a daily job may never resolve, exception or not (KAN-485).
_NEVER_DAILY_CATEGORIES = {"vehicle_data"}


class _ReachedProvider(Exception):
    """Raised by the recording factory: the job got as far as a provider, which is all we ask."""


def test_no_daily_job_reaches_a_provider(db_session, monkeypatch, google, client_connection, betrieb):
    """Every registered daily job runs against a tenant with an enabled demo
    vehicle-data connection AND an active Business Profile binding, and the
    gateway's `_adapter_factory` — the step every provider call goes through
    — records which job resolved which provider. No job resolves the
    vehicle-data adapter; no job outside the exceptions resolves any adapter;
    and each ruled exception (the drift check, the horizon push) does
    resolve the Business Profile adapter, so it is exercised, not assumed
    (KAN-798). The daily catalogue delta
    used to be the first thing `integration.daily_jobs` did.

    The recorder raises on each resolution, so a job sees only its first
    provider per unit of work (per binding for the drift check, which goes on
    to the next binding); a second provider resolved later in the same unit
    would not be reached. Returning a working stub instead would run the
    jobs' provider code against nothing, so the bound is accepted and named.
    """

    provider = IntegrationProvider(
        provider_code="auto_i_dat_mock",
        category="vehicle_data",
        display_name="auto-i-dat (mock)",
        auth_type="none",
        required_secret_slots=[],
        capability_codes=["vehicle_data"],
    )
    db_session.add(provider)
    db_session.commit()
    connection_service.create_connection(
        db_session,
        tenant_id=uuid.uuid4(),
        data=ConnectionCreate(
            provider_id=provider.id, display_name="auto-i-dat", environment=ConnectionEnvironment.SANDBOX
        ),
        actor_id=uuid.uuid4(),
    )
    dealership, location = betrieb
    _gbp_bind(db_session, google, dealership.id, location.id)

    providers = {row.id: row for row in db_session.scalars(select(IntegrationProvider)).all()}
    current: list[str] = []
    resolved: list[tuple[str, str, str]] = []

    def _record(db, connection):
        row = providers[connection.provider_id]
        resolved.append((current[-1], row.provider_code, row.category))
        raise _ReachedProvider(row.provider_code)

    monkeypatch.setattr(gateway, "_adapter_factory", _record)
    monkeypatch.setattr(daily_scheduler, "_REGISTRY", {})
    worker.register_daily_jobs()
    jobs = dict(daily_scheduler._REGISTRY)
    for name in ("integration.daily_jobs", *_DAILY_PROVIDER_EXCEPTIONS):
        assert name in jobs, f"the daily job {name!r} is not registered — the guard would pass vacuously"
    for name, job in jobs.items():
        current.append(name)
        try:
            job(db_session)
        except Exception:  # noqa: BLE001 - a job failing for another reason is not this guard's question
            db_session.rollback()

    never = [(job, code) for job, code, category in resolved if category in _NEVER_DAILY_CATEGORIES]
    assert not never, f"a daily job reached a vehicle-data provider: single lookups only (KAN-485): {never}"
    outside = [(job, code) for job, code, _ in resolved if code not in _DAILY_PROVIDER_EXCEPTIONS.get(job, set())]
    assert not outside, f"a daily job reached a provider outside its ruled exception (KAN-798, ADR-205): {outside}"
    for job, codes in _DAILY_PROVIDER_EXCEPTIONS.items():
        reached = {code for name, code, _ in resolved if name == job}
        assert reached == codes, (
            f"{job!r} resolved {sorted(reached)}, not {sorted(codes)}: the fixture no longer exercises the "
            "exception, so the guard would pass vacuously for it"
        )


def test_the_identapi_page_parameter_is_written_in_the_adapter_alone():
    """ADR-112 (4): a page number the user did not ask for is a page nobody
    may fetch — the parameter has one home, and the adapter sends exactly
    the page it was given."""

    offending = {
        path.relative_to(_REPO).as_posix(): hits
        for path in _python_files()
        if path.relative_to(_REPO).as_posix() != _PAGE_PARAMETER_HOME
        and (hits := _page_parameter_mentions(path.read_text()))
    }
    assert not offending, f"the identAPI page parameter outside the adapter: {offending}"
    assert _page_parameter_mentions((_REPO / _PAGE_PARAMETER_HOME).read_text()), (
        "the adapter no longer pages — the guard would pass vacuously"
    )


def test_no_catalogue_query_runs_inside_a_loop():
    """A loop over a catalogue query — the adapter's or the service wrapper's,
    a `for`, a `while` or a comprehension — is how a mirror would be built; one
    user request is one provider page (KAN-548). No loop is allowed one since
    KAN-892 PR-3: the facet panel reads the stored tree (pinned below)."""

    offending = {
        rel: hits
        for path in _python_files()
        if (hits := _paged_query_calls_in_loops(path.read_text(), path=(rel := path.relative_to(_REPO).as_posix())))
    }
    assert not offending, f"a catalogue query inside a loop (ADR-112 (4), KAN-548): {offending}"


def test_the_facet_panel_asks_the_provider_at_most_once():
    """KAN-892 PR-3: the facet panel reads the brand's stored tree — one
    `_tree` call (at most one provider request, when the tree is absent or
    stale), outside any loop; its walk over the fixed `FACET_FIELDS` tuple
    reads our own tables and calls no catalogue query. The allow-list that
    once let it ask the provider per field (KAN-548) is empty."""

    from app.vehicle.services import catalogue_browse

    assert 1 <= len(catalogue_browse.FACET_FIELDS) <= 4
    source = (_REPO / "app/vehicle/services/catalogue_browse.py").read_text()
    tree = ast.parse(source)
    facets = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "compute_facets")

    def _name(call: ast.Call) -> str | None:
        return call.func.attr if isinstance(call.func, ast.Attribute) else call.func.id if isinstance(call.func, ast.Name) else None

    queries = [_name(c) for c in ast.walk(facets) if isinstance(c, ast.Call) and _name(c) in _PAGED_QUERIES]
    assert queries == ["_tree"], f"one tree read and no other catalogue query: {queries}"
    assert not _paged_query_calls_in_loops(source, path="app/vehicle/services/catalogue_browse.py")
    assert _BOUNDED_FIELD_LOOPS == set(), "no loop is allow-listed"


def test_the_options_walk_is_bounded_by_the_page_cap():
    """KAN-211 (ADR-123): `fetch_options` is the one place a paged identAPI
    endpoint is followed past its first page — the option list of the ONE car
    the user opened (Anto, 2026-11-08: every option, searchable). The walk is
    a plain `for` over `range(1, OPTIONS_PAGE_CAP + 1)`, the cap a constant
    of at most 30, and the loop body sends requests (`_request`) and calls no
    catalogue query; nothing else in the adapter loops over a page."""

    from app.integration.adapters import auto_i_dat_ident

    assert 1 <= auto_i_dat_ident.OPTIONS_PAGE_CAP <= 30
    source = (_REPO / _PAGE_PARAMETER_HOME).read_text()
    tree = ast.parse(source)
    functions = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    fetch_options = functions["fetch_options"]
    loops = [n for n in ast.walk(fetch_options) if isinstance(n, _LOOPS)]
    assert len(loops) == 1 and isinstance(loops[0], ast.For), "one loop, a plain for"
    bound = loops[0].iter
    assert isinstance(bound, ast.Call) and isinstance(bound.func, ast.Name) and bound.func.id == "range"
    assert any(isinstance(n, ast.Name) and n.id == "OPTIONS_PAGE_CAP" for n in ast.walk(bound))
    assert not _paged_query_calls_in_loops(source, path=_PAGE_PARAMETER_HOME), "the walk calls no catalogue query"
    # every other method of the adapter that sends a page parameter does so once, outside a loop
    for name, function in functions.items():
        if name == "fetch_options":
            continue
        for loop in (n for n in ast.walk(function) if isinstance(n, _LOOPS)):
            assert not _page_parameter_mentions(ast.unparse(loop)), f"{name} pages inside a loop"
            # KAN-918: the page request is `_options_page` (the probe sends its page 1);
            # only `fetch_options` may call it more than once.
            assert not any(
                isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "_options_page"
                for n in ast.walk(loop)
            ), f"{name} walks the option pages inside a loop"


# -- guard 5: the brand tree (KAN-892) ----------------------------------------

_TREE_PATH = "/vehiclecatalog/brands"
_TREE_PATH_HOME = _PAGE_PARAMETER_HOME
_EXTENDED = "extended"


def _docstring_ids(tree: ast.AST) -> set[int]:
    """The docstrings of a module, its classes and functions: prose may name a
    path or a parameter; only code that could send one is held to the rule."""

    found: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                found.add(id(first.value))
    return found


def _code_strings(source: str) -> list[tuple[str, int]]:
    """Every string a module's code holds — literal constants, f-string parts
    and assembled `+` chains — docstrings left out."""

    tree = ast.parse(source)
    docstrings = _docstring_ids(tree)
    strings = [
        (node.value, node.lineno)
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings
    ]
    return strings + _assembled_strings(tree, _string_constants(tree))


def _tree_path_mentions(source: str) -> list[str]:
    return [f"{text!r} (line {line})" for text, line in _code_strings(source) if _TREE_PATH in text.lower()]


def _extended_mentions(source: str) -> list[str]:
    """`extended` as something that could be sent: the bare word as a string
    (a parameter name or value) or the word as a query parameter in a URL."""

    hits: list[str] = []
    for text, line in _code_strings(source):
        lowered = text.strip().lower()
        if lowered == _EXTENDED or any(f"{sep}{_EXTENDED}" in lowered for sep in ("?", "&")) or f"{_EXTENDED}=" in lowered:
            hits.append(f"{text!r} (line {line})")
    return hits


def test_the_tree_path_is_written_in_the_adapter_alone_and_bare():
    """The tree path has one home, the identAPI adapter, and is written there
    as the bare path: the brand is a request parameter the method fills, so
    the all-brands form (`?brand` with no value) cannot be spelled."""

    offending = {
        path.relative_to(_REPO).as_posix(): hits
        for path in _python_files()
        if path.relative_to(_REPO).as_posix() != _TREE_PATH_HOME and (hits := _tree_path_mentions(path.read_text()))
    }
    assert not offending, f"the brand-tree path outside the identAPI adapter (KAN-892): {offending}"
    home = [text for text, _ in _code_strings((_REPO / _TREE_PATH_HOME).read_text()) if _TREE_PATH in text.lower()]
    assert home, "the adapter no longer fetches the tree — the guard would pass vacuously"
    assert set(home) == {_TREE_PATH}, f"the tree path carries more than the path (a query, a suffix): {home}"


def test_extended_is_never_sent():
    """`extended` is a licence-protected option of the tree (auto-i-dat,
    2026-12-01): no code under `app/` or `scripts/` holds it as a string."""

    offending = {
        path.relative_to(_REPO).as_posix(): hits
        for path in _python_files()
        if (hits := _extended_mentions(path.read_text()))
    }
    assert not offending, f"the licence-protected `extended` option in code (KAN-892): {offending}"


def test_the_tree_is_one_brand_one_type_one_request_and_never_blank(db_session, monkeypatch):
    """Behaviour, through the real identAPI adapter over the fake transport and
    the demo provider: a blank brand is refused before anything is sent; a
    brand is exactly one request carrying exactly the brand, the vehicle type,
    the language and the model-generation flag (KAN-917) — no `extended`, no
    paging."""

    from app.integration.errors import ProviderRequestError
    from app.integration.services import resilience
    from app.integration.services.gateway import call_capability
    from tests import identapi_support as fx
    from tests.identapi_support import FakeAutoi

    fake = FakeAutoi(api_bodies={_TREE_PATH: {"data": [], "meta": {}}})
    try:
        s = fx.connected(db_session, monkeypatch, fake=fake)
        for blank in ("", "   "):
            with (
                pytest.raises(ProviderRequestError),
                call_capability(db_session, connection=s.connection, capability="t", actor_id=s.user.id) as adapter,
            ):
                adapter.fetch_catalogue_tree(vehicle_kind_code="01", brand=blank)
        assert fake.api_requests() == [], "a blank brand sends nothing"

        with call_capability(db_session, connection=s.connection, capability="t", actor_id=s.user.id) as adapter:
            adapter.fetch_catalogue_tree(vehicle_kind_code="01", brand="Testmarke")
        (request,) = fake.api_requests()
        assert request.path == _TREE_PATH
        assert sorted(request.query) == sorted(
            [("brand", "Testmarke"), ("vehicleType", "passenger"), ("lang", "de"), ("modelGeneration", "true")]
        )
    finally:
        fx.uninstall()
        for connection_id in list(resilience._CIRCUITS):
            resilience.reset_circuit(connection_id)

    from app.integration.services import metering

    recorded: list[str] = []
    with metering.metering(lambda operation, *_: recorded.append(operation)):  # type: ignore[arg-type,return-value]
        for blank in ("", "   "):
            with pytest.raises(KeyError):
                MockAutoIDatAdapter().fetch_catalogue_tree(vehicle_kind_code="01", brand=blank)
        assert recorded == [], "the demo provider refuses a blank brand before metering a request"
        MockAutoIDatAdapter().fetch_catalogue_tree(vehicle_kind_code="01", brand="Volkswagen")
    assert recorded == ["vehiclecatalog_brands"], "a brand is one metered request"


@pytest.mark.parametrize(
    "source",
    [
        'self._request(OP, "GET", "/vehiclecatalog/brands?brand", [])',
        'self._request(OP, "GET", "/vehiclecatalog/brands", [("brand", b), ("extended", "true")])',
        'params.append(("extended", "1"))',
        'url = "/vehicleCatalog/Brands?brand=" + b + "&extended=true"',
        'BASE = "/vehiclecatalog"\nurl = BASE + "/brands"',
    ],
)
def test_the_tree_scanners_catch(source):
    assert _tree_path_mentions(source) or _extended_mentions(source)


def test_the_tree_scanners_leave_prose_and_ordinary_words_alone():
    assert not _tree_path_mentions('"""`GET /vehiclecatalog/brands?brand=…` in a docstring."""\nx = 1')
    assert not _extended_mentions('"""Never send `extended`."""\nlabel = "extended warranty"\nmode = "extended_search"')
    assert _extended_mentions('flag = "extended"')


# -- self-tests: the scanner catches each shape ------------------------------


@pytest.mark.parametrize(
    "source",
    [
        "for n in range(1, 50):\n    page = adapter.search_catalogue_variants(vehicle_kind_code='01', brand=b, page_number=n)",
        "while more:\n    more = fetch(adapter.facet_values(field='fuel', vehicle_kind_code='01', brand=b))",
        "for kind in kinds:\n    def go():\n        return adapter.list_catalogue_brands(vehicle_kind_code=kind)",
        "for brand in brands:\n    adapter.list_catalogue_model_groups(vehicle_kind_code='01', brand=brand)",
        "pages = [adapter.search_catalogue_variants(vehicle_kind_code='01', brand=b, page_number=n) for n in range(9)]",
        "pages = (adapter.search_catalogue_variants(vehicle_kind_code='01', brand=b, page_number=n) for n in range(9))",
        "facets = {f: _facet(adapter.facet_values(field=f, vehicle_kind_code='01', brand=b)) for f in FIELDS}",
        "for n in range(1, 99):\n    catalogue_browse.browse_variants(db, tenant_id=t, actor_id=a, vehicle_kind=k, brand=b, model_group_key=None, filters=f, sort=[], page=n)",
        "rows = {b: list_brands(db, tenant_id=t, actor_id=a, vehicle_kind=b) for b in kinds}",
        "for f in fields:\n    coded[f] = _facet(db, provider, actor_id=a, kind_code=k, brand=b, model_group_key=None, api_field=f)",
        # KAN-892: the brand tree, over brands — the whole catalogue in steps
        "for brand in brands:\n    adapter.fetch_catalogue_tree(vehicle_kind_code='01', brand=brand.name)",
        "trees = [adapter.fetch_catalogue_tree(vehicle_kind_code=k, brand=b) for k, b in pairs]",
        "while queue:\n    store(adapter.fetch_catalogue_tree(vehicle_kind_code='01', brand=queue.pop()))",
        "for brand in brands:\n    catalogue_tree.ensure_tree(db, connection=c, provider_code=p, actor_id=None, vehicle_kind_code='01', brand=brand)",
        "lists = [catalogue_tree.ensure_brand_list(db, connection=c, provider_code=p, actor_id=None, vehicle_kind_code=k) for k in kinds]",
    ],
)
def test_the_loop_scanner_catches(source):
    assert _paged_query_calls_in_loops(source)


def test_the_loop_scanner_allows_no_function_a_loop_since_the_facets_read_the_tree():
    """KAN-892 PR-3: the facet walk over the provider that KAN-548 allowed is
    caught like any other loop now — in `compute_facets` too."""

    source = "def compute_facets():\n    for f in FACET_FIELDS:\n        adapter.facet_values(field=f, vehicle_kind_code='01', brand=b)\n"
    assert _paged_query_calls_in_loops(source, path="app/vehicle/services/catalogue_browse.py")
    assert _paged_query_calls_in_loops(
        "for f in FACET_FIELDS:\n    _tree(db, provider, actor_id=a, kind_code=k, brand=b)\n"
    ), "a tree read in a loop is a walk over brands"


def test_the_loop_scanner_leaves_one_page_alone():
    assert not _paged_query_calls_in_loops(
        "page = adapter.search_catalogue_variants(vehicle_kind_code='01', brand=b, page_number=page_number)\n"
        "rows = [store(m) for m in page.items]\n"
        "for api_field in FACET_FIELDS:\n    coded[api_field] = resolve(values[api_field])\n"
    )
    assert not _paged_query_calls_in_loops(
        "def list_brands(db, *, tenant_id, actor_id, vehicle_kind):\n"
        "    return _call(db, provider, call=lambda adapter: adapter.list_catalogue_brands(vehicle_kind_code=kind_code))\n"
    ), "a lambda is not a loop"
    assert _page_parameter_mentions("params.append(('page[number]', str(n)))")
    assert not _page_parameter_mentions("params.append(('page[size]', '10'))")


@pytest.mark.parametrize(
    "source",
    [
        'adapter._request("FzKeyChanged", "GET", "/changes", [])',
        "keys = adapter.list_changed_keys(since=today)",
        "def list_changed_keys(self, *, since): ...",
        "def seed_tenant_catalogue(db, *, tenant_id): ...",
        "from app.vehicle.public import run_daily_delta_for_tenant",
        "run_daily_delta_for_tenant(db, tenant_id=tenant_id)",
        # KAN-589: the identAPI's mutations endpoint, as a path and as a method
        'self._request("GET", "/vehiclecatalog/mutations/2026-11-01")',
        'self._request("GET", f"/vehiclecatalog/mutations/{since.isoformat()}")',
        'url = BASE_URL + "/vehiclecatalog/mutations/" + since',
        'url = "https://api.auto-i.ch/v1/VehicleCatalog/Mutations/2026-11-01"',
        "def fetch_catalog_mutations(self, *, since): ...",
        "def list_catalogue_mutations(self, *, since): ...",
        "changes = adapter.fetch_catalog_mutations(since=yesterday)",
        "def fetch_mutations_since(self, since): ...",
        "from app.integration.adapters.auto_i_dat_ident import fetch_catalog_mutations",
        # KAN-655: camelCase and run-together spellings of the same names
        "def fetchCatalogMutations(self, since): ...",
        "def FetchCatalogueMutations(self, since): ...",
        "changes = adapter.listCatalogMutations(since=d)",
        "def mutationsSince(self, d): ...",
        "from app.integration.adapters.auto_i_dat_ident import fetchCatalogMutations",
        # KAN-655: a path assembled from two literals or two named constants
        'url = "/vehiclecatalog" + "/mutations/" + d',
        'url = base + "/vehicleCatalog" + "/Mutations/" + d.isoformat()',
        'CATALOG = "/vehiclecatalog"\nMUTATIONS = "/mutations/"\nurl = CATALOG + MUTATIONS + since',
        'CATALOG: str = "/vehiclecatalog"\nurl = CATALOG + f"/mutations/{since}"',
        # KAN-655 review: an f-string interpolating named constants, and a class constant
        'CATALOG = "/vehiclecatalog"\nurl = f"{CATALOG}/mutations/{since}"',
        'CATALOG = "/vehiclecatalog"\nMUT = "/mutations"\nurl = f"{CATALOG}{MUT}/{since}"',
        'class A:\n    BASE = "/vehiclecatalog"\n    def go(self, d):\n        return self.BASE + "/mutations/" + d',
    ],
)
def test_the_scanner_catches(source):
    assert _violations(source)


@pytest.mark.parametrize(
    "source",
    [
        "def fetch_mutations(self, since): ...",
        "def getMutations(self, *, since): ...",
        "async def list_mutations(self, since_date): ...",
    ],
)
def test_the_scanner_catches_a_mutations_method_on_an_adapter(source):
    """On an adapter, «mutations» under any verb is the changed-keys endpoint
    (KAN-655); elsewhere the word is ordinary (`line_items.py` speaks of a
    line-item mutation), so only the adapter files are held to it."""

    assert _violations(source, path="app/integration/adapters/auto_i_dat_ident.py")
    assert not _violations(source, path="app/sales/services/line_items.py")


def test_the_scanner_does_not_join_strings_across_a_variable():
    """Only adjacent literal parts are joined: `"/vehiclecatalog" + x +
    "/mutations"` is two strings around a value, not the path."""

    assert not _violations('url = "/vehiclecatalog" + variant_key + "/mutations"')
    assert not _violations('BASE = "/vehiclecatalog"\nBASE = "/other"\nurl = BASE + "/mutations/"'), (
        "a name bound twice is not resolved"
    )
    assert not _violations('url = "/vehiclecatalog" + "/" + fz_key')
    assert not _violations('CATALOG = "/vehiclecatalog"\nurl = f"{CATALOG}/{fz_key}/mutations"'), (
        "a formatted variable between the parts breaks the run"
    )
    assert not _violations('CATALOG = "/vehiclecatalog"\nurl = f"{CATALOG!r}/mutations/"'), (
        "a conversion is not the constant's text"
    )


def test_the_scanner_leaves_single_lookups_alone():
    assert not _violations(
        "adapter.fetch_variant(fz_key)\n"
        "sync_catalogue_variant(db, tenant_id=tenant_id, fz_key=fz_key)\n"
        '"""A docstring may mention FzKeyChanged in prose."""\n'
    )
