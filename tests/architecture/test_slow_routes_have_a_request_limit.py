"""KAN-1719 (ADR-NEW-1719): a route that waits for somebody else's server has a limit of its own in the browser.

The app gives up a request after 30 seconds without a word from the server. A route that itself waits for a
provider, the secrets manager or the mail server, or draws a PDF, may take longer: cut off, its change is reported
as unknown although nothing went wrong. Those routes are listed in one place, `src/api/requestLimits.ts`.

This guard follows the calls from each route of the API, by name through the modules (no call through a
registered function or an object is seen, `BY_HAND`), and compares what it finds with that list.
"""

import ast
import re
from collections import defaultdict, deque
from functools import lru_cache
from pathlib import Path

from app.main import app
from tests.route_walk import api_routes

ROOT = Path(__file__).resolve().parents[2]
LIMITS = ROOT / "frontend" / "apps" / "dms" / "src" / "api" / "requestLimits.ts"

#: What takes longer than a request to our own database. The check for leaked passwords gives up after two seconds.
SLOW = {
    "call_capability", "provider_request",  # the provider gateway
    "write_pdf",
    "create_secret", "update_secret", "delete_secret", "resolve_secret", "delete_connection_folder",
    "get_mailer",
}  # fmt: skip

#: Reached, but never called by the app.
NOT_THE_APPS = {("POST", "/v1/integrations/messaging/{connection_id}/meta-webhook"): "Meta calls it"}

#: Listed, but reached through a registered function, which the walk does not see.
BY_HAND = {("GET", "/v1/document-links/current"): "renders through the hook app/sales/message_types.py registers"}

Function = tuple[str, str]
Route = tuple[str, str]


@lru_cache(maxsize=1)
def _calls() -> dict[Function, set[Function]]:
    """Every function of `app/` with the functions it names, an imported one resolved to its module."""

    trees: dict[str, ast.Module] = {}
    for path in (ROOT / "app").rglob("*.py"):
        name = ".".join(path.relative_to(ROOT).with_suffix("").parts)
        trees[name.removesuffix(".__init__")] = ast.parse(path.read_text(encoding="utf-8"))

    modules: dict[str, dict[str, str]] = defaultdict(dict)
    names: dict[str, dict[str, Function]] = defaultdict(dict)
    functions: dict[Function, ast.AST] = {}
    for module, tree in trees.items():
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[0] == "app":
                for alias in node.names:
                    if f"{node.module}.{alias.name}" in trees:
                        modules[module][alias.asname or alias.name] = f"{node.module}.{alias.name}"
                    else:
                        names[module][alias.asname or alias.name] = (node.module, alias.name)
        for node in tree.body:
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                functions[(module, node.name)] = node

    def resolve(module: str, name: str) -> Function:
        seen = set()
        while (module, name) not in functions and name in names[module] and (module, name) not in seen:
            seen.add((module, name))
            module, name = names[module][name]
        return module, name

    calls: dict[Function, set[Function]] = defaultdict(set)
    for (module, name), function in functions.items():
        for node in ast.walk(function):
            if isinstance(node, ast.Name):
                calls[(module, name)].add(resolve(module, node.id))
            elif isinstance(node, ast.Attribute):
                of = modules[module].get(node.value.id) if isinstance(node.value, ast.Name) else None
                calls[(module, name)].add(resolve(of, node.attr) if of else ("", node.attr))
    return calls


def _way_to_something_slow(start: Function) -> str | None:
    came_from: dict[Function, Function | None] = {start: None}
    queue = deque([start])
    while queue:
        here = queue.popleft()
        if here[1] in SLOW:
            way: list[str] = []
            step: Function | None = here
            while step is not None:
                way.insert(0, step[1])
                step = came_from[step]
            return " > ".join(way)
        for called in _calls().get(here, ()):
            if called not in came_from:
                came_from[called] = here
                queue.append(called)
    return None


@lru_cache(maxsize=1)
def _slow_routes() -> dict[Route, str]:
    found: dict[Route, str] = {}
    for path, route in api_routes(app.routes):
        way = _way_to_something_slow((route.endpoint.__module__, route.endpoint.__name__))
        if way:
            found |= {(method, path): way for method in route.methods or ()}
    return found


def _listed() -> set[Route]:
    rows = re.findall(r"^\s*\['(\w+)', '([^']+)', \w+_LIMIT_MS\],$", LIMITS.read_text(encoding="utf-8"), re.MULTILINE)
    return {(method, path) for method, path in rows}


def test_the_walk_sees_the_provider_the_pdf_the_secrets_and_the_mail() -> None:
    """Not vacuous: one known route of each kind is found, and the list is read."""

    found = _slow_routes()
    for route in (
        ("GET", "/v1/catalogue/brands"),
        ("GET", "/v1/sales/documents/{document_id}/pdf"),
        ("PUT", "/v1/integrations/connections/{connection_id}/secrets/{slot}"),
        ("POST", "/v1/dealerships/{dealership_id}/users"),
    ):
        assert route in found
        assert route in _listed()


def test_every_slow_route_has_a_limit_of_its_own() -> None:
    missing = {route: way for route, way in _slow_routes().items() if route not in _listed() | NOT_THE_APPS.keys()}
    assert not missing, (
        "These routes wait for a provider, the secrets manager or the mail server, or draw a PDF. The browser gives "
        f"them up after 30 seconds: list them in {LIMITS.relative_to(ROOT)}.\n{missing}"
    )


def test_the_list_names_no_route_that_is_not_slow() -> None:
    """A limit that is longer than needed keeps a user waiting before a hanging change says so."""

    assert _listed() - _slow_routes().keys() == BY_HAND.keys()
    assert NOT_THE_APPS.keys() <= _slow_routes().keys()


def test_what_is_listed_by_hand_is_a_route() -> None:
    served = {(method, path) for path, route in api_routes(app.routes) for method in route.methods or ()}
    assert BY_HAND.keys() <= served
