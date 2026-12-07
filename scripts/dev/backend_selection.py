"""Which backend tests a diff can reach (KAN-997, ADR-308).

scripts/dev/check's backend lane ran every test for any backend change. The contexts have
enforced seams - `<context>.public` is the only door (import-linter, no suppression) and calls
go only down ADR-131's layer order (tests/architecture/test_context_dependency_direction.py) -
so a change inside one context can only reach that context, the contexts ranked above it, and
the tests that reach one of those. This module works that set out; the check runs it.

What it selects for a diff confined to contexts:

- the tests under `tests/<context>/` of every changed context and of every context that may
  call it: the contexts ranked above it in the direction test's `_RANK`, plus any context its
  `_DEBT` list lets import it (one source: that test's own literals, read with `ast`, never a
  second list);
- every test module that reaches one of those contexts by itself or through the `tests/`
  modules it imports (and the `conftest.py` files above it): an `app.<context>` import, or a
  `/v1/...` path the API serves from that context (the served routes come from the running
  app, `tests/route_walk.py`; a path the scan cannot pin to one route reaches every context it
  could be);
- `tests/architecture/`, `tests/cross_context/` and the tests at the root of `tests/`, always;
- a changed test module itself, the tests that import a changed `tests/` module or sit below a
  changed `conftest.py`, the tests that name a changed script or other file, and - when the
  SPA changed - the tests that read `frontend/` (passed in by the check).

Everything else runs the whole suite: `app/core`, `app/db.py`, the composition roots (`app/main.py`,
`app/api/`, every `app/*_registry.py` - the direction test's `_TOP_LEVEL`), a top-level `app/` name
the direction test does not know, `tests/conftest.py`, a support module or data file at the root of
`tests/`, `tests/fixtures/`, `pyproject.toml`, `alembic/env.py`, `alembic.ini`, a migration outside
a context's chain, a CI workflow, and any test file that does not parse. So does a failure to read
the layer order or the routes. The nightly run on `main` stays the whole suite (ADR-308).
"""

from __future__ import annotations

import ast
import os
import re
from dataclasses import dataclass, field

DIRECTION_TEST = "tests/architecture/test_context_dependency_direction.py"
ALWAYS_DIRS = ("tests/architecture/", "tests/cross_context/")
# A file changed here can reach every test: the whole suite runs.
FULL_PATTERNS = (
    r"^app/core/", r"^app/db\.py$", r"^app/[^/]+\.py$", r"^app/api/",
    r"^tests/conftest\.py$", r"^tests/fixtures/", r"^tests/[^/]+$",
    r"^pyproject\.toml$", r"^alembic/env\.py$", r"^alembic\.ini$", r"^alembic/script\.py\.mako$",
    r"^alembic/versions/[^/]+$", r"^\.github/workflows/",
)
ROOT_TEST = re.compile(r"^tests/test_[^/]+\.py$")
ALL = "*"  # a reach that stands for every context
# A test that walks the served routes or the OpenAPI document asserts over every context.
WALKS = frozenset({"routes", "openapi"})
WALKERS = frozenset({"tests.route_walk", "tests.route_walk.api_routes"})


@dataclass
class Selection:
    """What the backend lane runs. `full` (with its `reason`) or the chosen test modules."""

    full: bool
    reason: str = ""
    changed: list[str] = field(default_factory=list)  # contexts the diff changes
    affected: list[str] = field(default_factory=list)  # those and every context that may call them
    tests: list[str] = field(default_factory=list)  # test modules to run, repository paths
    total: int = 0  # test modules in the suite
    not_run: list[str] = field(default_factory=list)  # test directories none of whose modules run

    def summary(self) -> str:
        """One line for the recorded pass and the `nexotec/check` status."""
        if self.full:
            return "all backend tests"
        above = [c for c in self.affected if c not in self.changed]
        scope = "+".join(self.changed) if self.changed else "no context"
        if above:
            scope += " (and above: {})".format("+".join(above))
        return f"backend tests of {scope} - {len(self.tests)} of {self.total} modules"

    def record(self) -> str:
        """A few words for the recorded pass and the `nexotec/check` status (140 characters in all)."""
        if self.full:
            return ""
        ran = "backend: {}{}, {}/{} test modules".format(
            "+".join(self.changed) or "no context", " and above" if len(self.affected) > len(self.changed) else "",
            len(self.tests), self.total)
        return ran + ("; not run: tests/{" + ",".join(self.not_run) + "}" if self.not_run else "")


class LayerOrderUnreadableError(ValueError):
    """The direction test's literals are not the shapes the selection reads."""


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def layer_order(root: str) -> tuple[dict[str, int], set[str], list[tuple[str, str]]]:
    """(`_RANK`, the `_TOP_LEVEL` names, the `_DEBT` edges as (importing context, imported context))
    from the direction test's own literals. Raises ValueError when they cannot be read."""
    tree = ast.parse(_read(os.path.join(root, DIRECTION_TEST)))
    found: dict[str, ast.expr] = {}
    for node in tree.body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
            found[node.target.id] = node.value
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            found[node.targets[0].id] = node.value
    rank = ast.literal_eval(found["_RANK"]) if "_RANK" in found else None
    top = found.get("_TOP_LEVEL")
    debt = ast.literal_eval(found["_DEBT"]) if "_DEBT" in found else None
    if not isinstance(rank, dict) or not isinstance(top, ast.Dict) or not isinstance(debt, dict):
        raise LayerOrderUnreadableError("the layer order could not be read from " + DIRECTION_TEST)
    top_names = {k.value for k in top.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)}
    edges = []
    for key in debt:
        importer, imported = _context_of_path(key[0], rank), _context_of_module(key[1], rank)
        if importer and imported:
            edges.append((importer, imported))
    return rank, top_names, edges


def _context_of_path(path: str, rank: dict[str, int]) -> str | None:
    parts = path.split("/")
    return parts[1] if len(parts) > 2 and parts[0] == "app" and parts[1] in rank else None


def _context_of_module(module: str, rank: dict[str, int]) -> str | None:
    parts = module.split(".")
    return parts[1] if len(parts) > 1 and parts[0] == "app" and parts[1] in rank else None


def dependents(changed: set[str], rank: dict[str, int], debt: list[tuple[str, str]]) -> set[str]:
    """`changed` and every context that may call one of them: ranked above it, or importing it
    through a debt entry - to a fixed point."""
    affected = set(changed)
    while True:
        more = {c for c in rank if c != "core" and any(rank[c] > rank[a] for a in affected)}
        more |= {importer for importer, imported in debt if imported in affected}
        if more <= affected:
            return affected
        affected |= more


# ---------------------------------------------------------------- the tests' own reach

@dataclass
class _Module:
    path: str
    contexts: set[str] = field(default_factory=set)  # app.<context> imports
    walks: set[str] = field(default_factory=set)  # {ALL} when it walks every route or the OpenAPI document
    roots: set[str] = field(default_factory=set)  # app.<top-level> modules it imports (composition roots)
    test_imports: set[str] = field(default_factory=set)  # tests/ modules it imports, as paths
    urls: list[tuple[list[str | None], bool]] = field(default_factory=list)  # /v1 paths (_url_segments)
    strings: set[str] = field(default_factory=set)  # every string literal, for references to files


def _module_path(dotted: str, known: set[str]) -> str | None:
    stem = dotted.replace(".", "/")
    return next((p for p in (stem + ".py", stem + "/__init__.py") if p in known), None)


def _url_segments(text: str) -> list[tuple[list[str | None], bool]]:
    """The `/v1/...` paths in a literal, as (segments, open): `None` marks a segment built at run
    time, and `open` a path that ends in `/`, so more is appended at run time."""
    found = []
    for match in re.finditer(r"/v1(?=/|$)[^\s\"'?#]*", text):
        segments: list[str | None] = []
        for part in match.group(0).split("/"):
            if part:
                segments.append(None if "\0" in part else part)
        found.append((segments, match.group(0).endswith("/")))
    return found


def _scan(path: str, source: str, rank: dict[str, int], known: set[str]) -> _Module:
    module = _Module(path)
    tree = ast.parse(source)
    dotted = path[:-3].replace("/", ".")
    package = dotted if path.endswith("/__init__.py") else dotted.rpartition(".")[0]
    package = package.removesuffix(".__init__")
    # The literal pieces of an f-string are read with it, never as paths of their own.
    pieces = {id(v) for node in ast.walk(tree) if isinstance(node, ast.JoinedStr) for v in node.values}
    for node in ast.walk(tree):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                anchor = package.split(".")
                anchor = anchor[: len(anchor) - (node.level - 1)] if node.level > 1 else anchor
                base = ".".join(anchor + ([base] if base else []))
            names = [base] + [base + "." + alias.name for alias in node.names]
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in pieces:
            module.strings.add(node.value)
            module.urls += _url_segments(node.value)
        elif isinstance(node, ast.JoinedStr):
            text = "".join(v.value if isinstance(v, ast.Constant) and isinstance(v.value, str) else "\0"
                           for v in node.values)
            module.urls += _url_segments(text)
        elif isinstance(node, ast.Attribute) and node.attr in WALKS:
            module.walks.add(ALL)  # `app.routes`, `app.openapi()`: every route, whoever serves it
        for name in names:
            context = _context_of_module(name, rank)
            parts = name.split(".")
            if context and context != "core":
                module.contexts.add(context)
            elif len(parts) > 1 and parts[0] == "app" and parts[1] not in rank:
                module.roots.add(name)
            if name in WALKERS:
                module.walks.add(ALL)
            if parts[0] == "tests":
                target = _module_path(name, known)
                if target and target != path:
                    module.test_imports.add(target)
    return module


def _route_index(root: str, routes: list[tuple[str, str]], rank: dict[str, int]) -> list[tuple[list[str | None], str]]:
    """(segments, context) per context a served route can reach; `{param}` segments are None. A
    route of a context reaches that context; one a composition root serves (`app/api/...`) reaches
    every context its module imports, read from its source; one whose module cannot be read, every
    context (ALL)."""
    index = []
    owners: dict[str, set[str]] = {}
    for template, module in routes:
        segments: list[str | None] = [None if s.startswith("{") else s for s in template.split("/") if s]
        if module not in owners:
            context = _context_of_module(module, rank)
            if context and context != "core":
                owners[module] = {context}
            else:
                owners[module] = _imported_contexts(root, module, rank)
        for context in owners[module]:
            index.append((segments, context))
    return index


def _imported_contexts(root: str, module: str, rank: dict[str, int]) -> set[str]:
    path = os.path.join(root, *module.split(".")) + ".py"
    try:
        tree = ast.parse(_read(path))
    except (OSError, SyntaxError, UnicodeDecodeError):
        return {ALL}
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names = [node.module] + [node.module + "." + alias.name for alias in node.names]
        else:
            continue
        found |= {c for c in (_context_of_module(n, rank) for n in names) if c and c != "core"}
    return found or {ALL}


def _root_reach(root: str, name: str, rank: dict[str, int], cache: dict[str, set[str]]) -> set[str]:
    """The contexts a composition root (`app.main`, `app.worker`, `app.*_registry`, `app.api...`)
    reaches: the contexts it imports, and those of every other root it imports, transitively. A
    name no file of the checkout holds, or a file that cannot be read, reaches every context."""
    parts = name.split(".")
    found_path = None
    for end in range(len(parts), 1, -1):
        stem = os.path.join(root, *parts[:end])
        found_path = next((p for p in (stem + ".py", os.path.join(stem, "__init__.py")) if os.path.isfile(p)), None)
        if found_path:
            dotted = ".".join(parts[:end])
            break
    if found_path is None:
        return {ALL}
    if dotted in cache:
        return cache[dotted]
    cache[dotted] = set()  # a cycle between roots adds nothing new
    try:
        tree = ast.parse(_read(found_path))
    except (OSError, SyntaxError, UnicodeDecodeError):
        cache[dotted] = {ALL}
        return cache[dotted]
    package = dotted if found_path.endswith("__init__.py") else dotted.rpartition(".")[0]
    reach: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                anchor = package.split(".")
                anchor = anchor[: len(anchor) - (node.level - 1)] if node.level > 1 else anchor
                base = ".".join(anchor + ([base] if base else []))
            names = [base] + [base + "." + alias.name for alias in node.names]
        else:
            continue
        for imported in names:
            context = _context_of_module(imported, rank)
            bits = imported.split(".")
            if context and context != "core":
                reach.add(context)
            elif len(bits) > 1 and bits[0] == "app" and bits[1] not in rank and bits[1] != "core":
                reach |= _root_reach(root, imported, rank, cache)
    cache[dotted] = reach
    return reach


def _url_reach(url: tuple[list[str | None], bool], index: list[tuple[list[str | None], str]]) -> set[str]:
    """The contexts a test path can reach: the routes it matches segment by segment. A path that
    ends in `/`, or matches no route whole, reaches every route it is the start of (the rest is
    appended at run time)."""
    segments, open_end = url

    def fits(route: list[str | None]) -> bool:
        return all(a is None or b is None or a == b for a, b in zip(segments, route))

    whole = {context for route, context in index if len(route) == len(segments) and fits(route)}
    if whole and not open_end:
        return whole
    return whole | {context for route, context in index if len(route) > len(segments) and fits(route)}


# ---------------------------------------------------------------- the selection

def select(root: str, files: list[str], routes: list[tuple[str, str]] | None,
           frontend_readers: list[str] | None = None) -> Selection:
    """The backend tests `files` (changed vs origin/main) can reach. `routes`: (path template,
    the endpoint's module) of every served API route, or None when they could not be listed
    (then the whole suite runs)."""
    try:
        rank, top_names, debt = layer_order(root)
    except (OSError, SyntaxError, ValueError, KeyError) as exc:
        return Selection(True, f"the layer order could not be read ({exc})")
    if routes is None:
        return Selection(True, "the served API routes could not be listed")

    tests = _test_files(root)
    known = set(tests)
    modules: dict[str, _Module] = {}
    for path in sorted(known):
        try:
            modules[path] = _scan(path, _read(os.path.join(root, path)), rank, known)
        except (OSError, SyntaxError, UnicodeDecodeError) as exc:
            return Selection(True, f"{path} could not be read ({exc})")
    test_modules = sorted(p for p in modules if _is_test(p))

    changed: set[str] = set()
    changed_tests: set[str] = set()  # tests/ files whose importers run
    conftest_dirs: set[str] = set()  # directories whose tests all run
    referenced: set[str] = set()  # other files: the tests naming them run
    for f in files:
        reason = _full_reason(f, rank, top_names)
        if reason:
            return Selection(True, reason, total=len(test_modules))
        context = _context_of_path(f, rank)
        if context is None and f.startswith("alembic/versions/"):
            chain = f.split("/")[2]
            context = chain if chain in rank else None
            if context is None:
                return Selection(True, f"{f} is in a migration chain no context owns", total=len(test_modules))
            referenced.add("alembic")
        if context is not None:
            changed.add(context)
        elif f.startswith("tests/"):
            if os.path.basename(f) == "conftest.py":
                conftest_dirs.add(os.path.dirname(f) + "/")
            elif f.endswith(".py"):
                changed_tests.add(f)
            else:
                conftest_dirs.add(os.path.dirname(f) + "/")  # a data file beside a context's tests
        elif f.startswith("app/"):
            return Selection(True, f"{f} is in no context the layer order knows", total=len(test_modules))
        elif f.startswith("scripts/") and f.endswith(".py") and "/" not in f[len("scripts/"):]:
            stem = os.path.basename(f)[:-3]
            referenced |= {"scripts." + stem, stem + ".py", "scripts/" + stem}
        elif not f.startswith("frontend/"):
            referenced |= {f, os.path.basename(f)}

    affected = dependents(changed, rank, debt)
    index = _route_index(root, routes, rank)
    roots: dict[str, set[str]] = {}
    # A conftest.py composes the app for every test below it (`app.main`, `app.model_registry`): the
    # harness, not a reach. Its context imports still count; its root imports and walks do not.
    own_reach = {p: m.contexts | {c for u in m.urls for c in _url_reach(u, index)}
                 | (set() if os.path.basename(p) == "conftest.py"
                    else m.walks | {c for r in m.roots for c in _root_reach(root, r, rank, roots)})
                 for p, m in modules.items()}
    for path, module in modules.items():
        if referenced and (module.strings & referenced or any(r in s for s in module.strings for r in referenced)):
            own_reach[path].add("ref")

    chosen = set()
    frontend_changed = any(f.startswith("frontend/") for f in files)
    for path in test_modules:
        closure = _closure(path, modules)
        reach = set().union(*(own_reach[p] for p in closure))
        folder = path.split("/")[1] if path.count("/") >= 2 else ""
        if (ROOT_TEST.match(path) or path.startswith(ALWAYS_DIRS) or folder in affected
                or ALL in reach or reach & affected or "ref" in reach or path in changed_tests
                or closure & changed_tests or any(path.startswith(d) for d in conftest_dirs)
                or (frontend_changed and path in (frontend_readers or []))):
            chosen.add(path)
    if len(chosen) == len(test_modules):
        return Selection(True, "every test module can be reached", sorted(changed), sorted(affected),
                         total=len(test_modules))
    order = sorted(affected, key=lambda c: (rank[c], c))
    # The context directories (tests/<context>/) the run leaves out whole: what the record names as not run.
    dirs = {p.split("/")[1] for p in test_modules if p.count("/") >= 2 and p.split("/")[1] in rank}
    reached = {p.split("/")[1] for p in chosen if p.count("/") >= 2}
    not_run = sorted(dirs - reached, key=lambda c: (rank[c], c))
    return Selection(False, "", sorted(changed, key=lambda c: (rank[c], c)), order, sorted(chosen), len(test_modules),
                     not_run)


def _full_reason(path: str, rank: dict[str, int], top_names: set[str]) -> str:
    """Why `path` runs the whole suite, or ''."""
    parts = path.split("/")
    if parts[0] == "app" and len(parts) >= 2:
        name = parts[1].removesuffix(".py")
        if name == "core" or name in top_names or len(parts) == 2:
            return f"{path} is under every context or above them all (core, a composition root)"
        return ""  # a context's file, or one in a folder the caller refuses
    if ROOT_TEST.match(path):
        return ""  # a root test module: it runs itself
    for pattern in FULL_PATTERNS:
        if re.search(pattern, path):
            return f"{path} can reach every test"
    return ""


def _test_files(root: str) -> set[str]:
    found = set()
    for folder, dirs, names in os.walk(os.path.join(root, "tests")):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for name in names:
            if name.endswith(".py"):
                found.add(os.path.relpath(os.path.join(folder, name), root).replace(os.sep, "/"))
    return found


def _is_test(path: str) -> bool:
    return os.path.basename(path).startswith("test_") and path.endswith(".py")


def _closure(path: str, modules: dict[str, _Module]) -> set[str]:
    """`path`, the tests/ modules it imports at any depth, and the conftest.py files above it and theirs."""
    todo = [path]
    folder = os.path.dirname(path)
    while folder.startswith("tests"):
        todo.append(folder + "/conftest.py")
        folder = os.path.dirname(folder)
    seen: set[str] = set()
    while todo:
        current = todo.pop()
        if current in seen or current not in modules:
            continue
        seen.add(current)
        todo.extend(modules[current].test_imports)
    return seen
