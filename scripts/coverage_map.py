#!/usr/bin/env python3
"""KAN-1075 (ADR-354): which backend tests a diff can reach, read from a map of what each test ran.

    coverage_map.py build <.coverage...> <out.json.gz> --commit <sha> [--root <dir>]
    coverage_map.py select <map.json.gz> [--base <commit>]      what scripts/dev/check would run, and why

The nightly run on main runs the whole Postgres suite with per-test coverage
(`-p tests.coverage_map_plugin --cov=app --cov=scripts --cov-context=test`), in parts on several
machines (KAN-1661), and `build` turns their recordings into the one map: for each file under app/ and scripts/, the tests that executed any of its lines, and
the functions in it that ran at import time or inside a fixture shared by several tests. The job
publishes the map on the branch `ci/coverage-map`, one commit naming main's sha.

`select` is the session check's backend lane (scripts/dev/check): the tests a diff against main can
reach, or the whole suite with the reason. A changed file reaches a test:

- a change inside a function body: through the tests that executed that file;
- a new top-level function without a decorator, under a name the module did not bind: as a body
  change - nothing runs it at import, and what calls it names it and so changes too (unless a star
  import or a lookup of module members by a computed name exists: then as below);
- a change outside every function body (an import, a constant, a class attribute, a decorator, a
  signature, a docstring, a method added to a class): under app/, every test - app.main builds the
  routes, the API schema and the registries from module-level definitions at import, outside any
  test; under scripts/, through every module that imports the file, directly or through others, and
  every test that executed one of them or whose own module imports one;
- a new module: through the modules that import it, the same way - no test has run it, so a test
  reaches it only through an import, and an import outside a function body is itself a module-level
  change (unless code under app/ imports by a computed name: then every test runs);
- a test support module (tests/, not a test module): through the test modules that import it;
- a migration or Alembic's environment (alembic/, alembic.ini): the test schema comes from the
  metadata, not the migrations, so through the test modules that name Alembic (themselves or
  through a support module they import) and the tests that ran code importing Alembic.

Always run: the tests directly under tests/, tests/architecture/, tests/cross_context/, a test
module that reads code or files the map cannot see (a subprocess, source text, a file walk), a test
module the diff or main changed since the map was recorded, and the backend tests that read
frontend/ when frontend/ changed.

The whole suite runs instead when the map cannot answer: no map, a map not on HEAD's history or
more than MAX_AGE commits of main old, or a change to pyproject.toml, app/core/, a data file under
app/, tests/conftest.py or what it imports or names, a file under tests/ that is not Python, a file
that existed but that no test ran when the map was recorded, a composition root (app/main.py,
app/worker.py), a change outside every function body under app/, a function that ran at import time or in a shared fixture or a module-level change reaching
one, or a cached function; a migration, once tests/conftest.py imports Alembic; a
new module, once code under app/ imports by a computed name.

What it cannot see (ADR-354): a test whose code path changed on main after the map was recorded
and now reaches a file this diff changes. The nightly full suite on main runs every test and
records a new map every night, so such a miss lives at most a day and turns the night red.
"""

from __future__ import annotations

import argparse
import ast
import gzip
import json
import os
import re
import sqlite3
import subprocess
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

MAP_VERSION = 1
MAP_BRANCH = "ci/coverage-map"
MAP_FILE = "coverage-map.json.gz"
# How far main may have moved past the map's commit, in first-parent commits (about a week of merges).
MAX_AGE = 100

COMPOSITION_ROOTS = ("app/main.py", "app/worker.py")
BACKEND_CODE = re.compile(r"^(app/.+|scripts/[^/]+)\.py$")  # the code the map records (--cov=app --cov=scripts)
TEST_MODULE = re.compile(r"^tests/(?:.+/)?test_[^/]+\.py$")
ALWAYS_RUN = re.compile(r"^tests/(?:[^/]+\.py|architecture/.+|cross_context/.+)$")
# A change to one of these runs every test (the first match names the reason).
WHOLE_SUITE = (
    (re.compile(r"^pyproject\.toml$"), "the dependencies"),
    (re.compile(r"^app/core/"), "app/core, which every context uses"),
    # What a composition root wires at import (routers, registries, handlers) runs outside any test.
    (re.compile(r"^app/(main|worker)\.py$"), "a composition root, which wires every context at import"),
    (re.compile(r"^app/.+(?<!\.py)$"), "a data file under app/, which coverage does not see"),
)
# A test module whose source matches reads what per-test coverage cannot attribute: code it runs in
# another process, source text, files it walks. It always runs.
SOURCE_MARKERS = re.compile(r"\bsubprocess\b|getsource|\bimportlib\b|os\.walk|\.r?glob\(|read_text\(|read_bytes\(|"
                            r"\bopen\(")
CACHE_DECORATORS = frozenset({"cache", "lru_cache", "cached_property", "cached"})
IMPORT_CONTEXT = "import"
# Code under app/ that imports a module by a name computed at run time: with it, a new module could be
# reached without any importer changing, so a module the diff adds runs every test.
DYNAMIC_IMPORT = re.compile(r"\bimport_module\(|__import__\(|\bpkgutil\b|spec_from_file_location|"
                            r"\bwalk_packages\b|\bentry_points\(")
# What would let a new top-level function be reached without the code naming it changing: a star
# import, or a module's members looked up by a computed name.
STAR_IMPORT = re.compile(r"^\s*from\s+\S+\s+import\s+\*", re.MULTILINE)
MEMBER_LOOKUP = re.compile(r"inspect\.getmembers|sys\.modules\[|getattr\([^,()]*\bmod(?:ule)?\b|globals\(\)\[")
# No rule of its own for a line that adds, removes or moves a route (KAN-1152, ADR-354 amended): a
# route can capture another router's requests (FastAPI matches in order), but
# tests/architecture/test_no_route_shadows_another.py, which always runs, fails on any capture. So a
# route change selects like any other line - a decorator or a router under app/ is a module-level
# change, which runs every test anyway.
# Why a change outside every function body under app/ runs every test: app.main builds the route
# table, the API schema and the registries from what modules define (decorators, signatures,
# defaults, schema fields, docstrings, constants) at import, outside any test. A test that reads
# them - a route walk, the OpenAPI document, a request refused by a dependency before the route's
# own lines run - is never credited to the file.
APP_MODULE_LEVEL = "app.main builds the routes, the API schema and the registries from it at import, outside any test"
CONFTEST = "tests/conftest.py"
# The test schema comes from the metadata (tests/conftest.py's create_all), not from the migrations: a
# migration or Alembic's environment reaches only a test that runs Alembic or reads its files.
ALEMBIC = re.compile(r"^(alembic/|alembic\.ini$)")
NAMES_ALEMBIC = re.compile(r"\balembic\b")


# --------------------------------------------------------------------------- functions in a file


@dataclass(frozen=True)
class Span:
    qualname: str
    first: int  # the first line of the body, after a docstring (a decorated statement starts at its first decorator)
    last: int
    decorators: frozenset[str]


def _first_line(node: ast.stmt) -> int:
    return min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])])


def _body_first_line(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> int:
    """The first line of what runs when the function is called. A docstring is not in it: the def
    statement stores it at import (`__doc__`), and FastAPI reads a route's into the API schema."""
    body = fn.body
    if (isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)):
        if len(body) == 1:
            return (fn.end_lineno or fn.lineno) + 1  # nothing but a docstring: no body line
        return _first_line(body[1])
    return _first_line(body[0])


def _decorator_name(node: ast.expr) -> str:
    while isinstance(node, ast.Call):
        node = node.func
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else ""


def function_spans(source: str) -> list[Span] | None:
    """Every function's body, at any depth, or None when the source does not parse."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return None
    spans: list[Span] = []

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = prefix + child.name
                spans.append(Span(name, _body_first_line(child), child.end_lineno or child.lineno,
                                  frozenset(_decorator_name(d) for d in child.decorator_list)))
                visit(child, name + ".<locals>.")
            elif isinstance(child, ast.ClassDef):
                visit(child, prefix + child.name + ".")
            else:
                visit(child, prefix)

    visit(tree, "")
    return spans


def enclosing(spans: list[Span], line: int) -> list[Span]:
    """The functions whose body holds `line`, outermost first; [] for module-level code."""
    return sorted((s for s in spans if s.first <= line <= s.last), key=lambda s: (s.first, -s.last))


# --------------------------------------------------------------------------- build


def _context_kind(context: str) -> tuple[str, str]:
    """('import', '') | ('path', 'tests/x.py' or 'tests/sales') | ('test', nodeid)."""
    if not context or context == "shared|session|":
        return IMPORT_CONTEXT, ""
    if context.startswith("shared|"):
        _shared, scope, path = context.split("|", 2)
        return "path", path + ("/" if scope == "package" and path else "")
    nodeid, _sep, _phase = context.rpartition("|")
    return "test", nodeid or context


def _numbits_lines(blob: bytes) -> list[int]:
    from coverage.numbits import numbits_to_nums

    return list(numbits_to_nums(blob))


def _recorded(data_file: str, root: str) -> list[tuple[str, str, bytes]]:
    """(file, context, lines) of one per-test coverage file, the files under `root` by their path in it."""
    con = sqlite3.connect(data_file)
    try:
        rows = con.execute("SELECT file.path, context.context, line_bits.numbits FROM line_bits "
                           "JOIN file ON file.id = line_bits.file_id "
                           "JOIN context ON context.id = line_bits.context_id").fetchall()
    finally:
        con.close()
    if not rows:
        raise ValueError(f"{data_file} holds no per-line data (a branch-coverage run is not read)")
    recorded = [(path[len(root):].replace(os.sep, "/"), context, blob)
                for path, context, blob in rows if path.startswith(root)]
    if not recorded:  # a part recorded in another directory would be missing from the map without a word
        raise ValueError(f"{data_file} holds no file under {root}")
    return recorded


def build(data_files: list[str], root: str, commit: str) -> dict:
    """The map from the per-test coverage files that together hold the whole suite at `commit`: one, or
    one per part of the night (KAN-1661). Every file's tests are known before a fixture shared by a
    path is credited to them: the parts of one map may hold different modules of that path."""
    root = os.path.abspath(root).rstrip(os.sep) + os.sep
    rows = [row for data_file in data_files for row in _recorded(data_file, root)]
    kinds = {context: _context_kind(context) for _rel, context, _blob in rows}
    tests = sorted({value for kind, value in kinds.values() if kind == "test"})
    index = {nodeid: i for i, nodeid in enumerate(tests)}
    files: dict[str, dict] = {}
    import_lines: dict[str, set[int]] = {}
    for rel, context, blob in rows:
        entry = files.setdefault(rel, {"tests": set(), "import": []})
        kind, value = kinds[context]
        if kind == "test":
            entry["tests"].add(index[value])
        elif kind == "path":  # a module- or package-wide fixture: every test under that path
            entry["tests"].update(i for nodeid, i in index.items()
                                  if nodeid.startswith(value if value.endswith("/") else value + "::"))
        else:
            import_lines.setdefault(rel, set()).update(_numbits_lines(blob))
    for rel, lines in import_lines.items():
        try:
            with open(os.path.join(root, rel), encoding="utf-8") as fh:
                spans = function_spans(fh.read())
        except OSError:
            spans = None
        if spans is None:
            files[rel]["import"] = ["*"]  # cannot tell which: any change in it runs the whole suite
            continue
        files[rel]["import"] = sorted({s.qualname for line in lines for s in enclosing(spans, line)})
    return {
        "version": MAP_VERSION,
        "commit": commit,
        "tests": tests,
        "files": {rel: {"tests": sorted(e["tests"]), "import": e["import"]} for rel, e in sorted(files.items())},
    }


def dump(data: dict, path: str) -> None:
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        json.dump(data, fh, separators=(",", ":"))


def loads(blob: bytes) -> dict | None:
    """The map from its gzipped bytes, or None when it is not one this code reads."""
    try:
        data = json.loads(gzip.decompress(blob).decode("utf-8"))
    except (OSError, ValueError, EOFError):
        return None
    if not isinstance(data, dict) or data.get("version") != MAP_VERSION or not data.get("commit"):
        return None
    return data


# --------------------------------------------------------------------------- the diff


@dataclass
class Hunk:
    old: tuple[int, int]  # first line, count (count 0: an insertion after `first`)
    new: tuple[int, int]
    old_text: list[str] = field(default_factory=list)
    new_text: list[str] = field(default_factory=list)


HUNK_HEADER = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def parse_hunks(diff: str) -> list[Hunk]:
    hunks: list[Hunk] = []
    for line in diff.splitlines():
        m = HUNK_HEADER.match(line)
        if m:
            hunks.append(Hunk((int(m.group(1)), int(m.group(2) or 1)), (int(m.group(3)), int(m.group(4) or 1))))
        elif hunks and line.startswith("-") and not line.startswith("---"):
            hunks[-1].old_text.append(line[1:])
        elif hunks and line.startswith("+") and not line.startswith("+++"):
            hunks[-1].new_text.append(line[1:])
    return hunks


def _string_lines(tree: ast.AST) -> set[int]:
    """The lines a string literal spans past its first: a `#` there is text, not a comment."""
    lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Constant, ast.JoinedStr)) and node.end_lineno and node.end_lineno > node.lineno:
            lines.update(range(node.lineno + 1, node.end_lineno + 1))
    return lines


def _bound_at_module_level(tree: ast.Module) -> set[str]:
    """Every name the module binds outside function and class bodies."""
    names: set[str] = set()
    todo: list[ast.AST] = list(tree.body)
    while todo:
        node = todo.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
            continue
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names.update((a.asname or a.name).split(".")[0] for a in node.names)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        todo.extend(ast.iter_child_nodes(node))
    return names


def _plain_new_functions(old_tree: ast.Module, new_tree: ast.Module) -> list[tuple[str, int, int]]:
    """Top-level functions the new source adds: no decorator, a name the old module did not bind,
    not a dunder (a module `__getattr__` changes every attribute read). Nothing runs them at import,
    and only code naming them reaches them - code that changes too."""
    before = _bound_at_module_level(old_tree)
    return [(node.name, node.lineno, node.end_lineno or node.lineno) for node in new_tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.decorator_list
            and node.name not in before and not node.name.startswith("__")]


@dataclass
class Change:
    module_level: bool = False
    functions: set[str] = field(default_factory=set)
    decorators: set[str] = field(default_factory=set)
    added: set[str] = field(default_factory=set)  # new plain top-level functions (_plain_new_functions)


def classify(old_source: str | None, new_source: str | None, hunks: list[Hunk]) -> Change:
    """Whether the hunks touch module-level code, and the functions whose bodies they change (hunks
    of a zero-context diff). A blank or comment line changes nothing (a `#` inside a string literal is
    text). A new plain top-level function (_plain_new_functions) counts as its own body. Source that
    does not parse, a file added or deleted: module-level."""
    change = Change()
    try:
        old_tree = ast.parse(old_source) if old_source is not None else None
        new_tree = ast.parse(new_source) if new_source is not None else None
    except (SyntaxError, ValueError):
        old_tree = new_tree = None
    if old_tree is None or new_tree is None:
        change.module_level = True
        return change
    old_spans = function_spans(old_source or "") or []
    new_spans = function_spans(new_source or "") or []
    plain = _plain_new_functions(old_tree, new_tree)
    old_strings, new_strings = _string_lines(old_tree), _string_lines(new_tree)
    for hunk in hunks:
        sides: list[tuple[list[Span], set[int], list[tuple[str, int, int]], tuple[int, int], list[str]]] = [
            (old_spans, old_strings, [], hunk.old, hunk.old_text),
            (new_spans, new_strings, plain, hunk.new, hunk.new_text)]
        for spans, in_string, new_functions, (first, count), texts in sides:
            for offset, line in enumerate(range(first, first + count)):
                text = texts[offset].strip() if offset < len(texts) else ""
                if (not text or text.startswith("#")) and line not in in_string:
                    continue
                chain = enclosing(spans, line)
                if not chain:
                    added = next((name for name, a, b in new_functions if a <= line <= b), None)
                    if added is None:
                        change.module_level = True
                    else:
                        change.added.add(added)
                        change.functions.add(added)
                for span in chain:
                    change.functions.add(span.qualname)
                    change.decorators |= span.decorators
    return change


# --------------------------------------------------------------------------- imports


def _module_files(dotted: str, files: set[str]) -> list[str]:
    """The files importing `dotted` runs: the module itself and every package __init__ on the way."""
    found = []
    parts = dotted.split(".")
    for i in range(1, len(parts) + 1):
        stem = "/".join(parts[:i])
        for candidate in (stem + "/__init__.py",) + ((stem + ".py",) if i == len(parts) else ()):
            if candidate in files:
                found.append(candidate)
    return found


def import_graph(root: str, gone: Iterable[str] = ()) -> dict[str, set[str]]:
    """{file: files it imports} over app/, scripts/ and tests/ (.py files, repository paths). `gone`:
    files the diff deletes, still resolved as import targets - a module left importing one is found."""
    sources: dict[str, str] = {}
    for top in ("app", "scripts", "tests"):
        for folder, dirs, names in os.walk(os.path.join(root, top)):
            dirs[:] = [d for d in dirs if d not in ("__pycache__", "node_modules")]
            for name in names:
                if name.endswith(".py"):
                    path = os.path.join(folder, name)
                    rel = os.path.relpath(path, root).replace(os.sep, "/")
                    try:
                        with open(path, encoding="utf-8") as fh:
                            sources[rel] = fh.read()
                    except (OSError, UnicodeDecodeError):
                        continue
    known = set(sources) | set(gone)
    graph: dict[str, set[str]] = {}
    for rel, text in sources.items():
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError):
            graph[rel] = set()
            continue
        package = rel[:-len("/__init__.py")] if rel.endswith("/__init__.py") else rel.rpartition("/")[0]
        deps: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    deps.update(_module_files(alias.name, known))
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    base = package.split("/")
                    base = base[:len(base) - (node.level - 1)] if node.level > 1 else base
                    module = ".".join(base + ([node.module] if node.module else []))
                else:
                    module = node.module or ""
                deps.update(_module_files(module, known))
                for alias in node.names:  # `from app.x import y`: y may be a module
                    deps.update(_module_files(module + "." + alias.name, known))
        deps.discard(rel)
        graph[rel] = deps
    return graph


def importers_closure(graph: dict[str, set[str]], start: Iterable[str]) -> set[str]:
    """Every file that imports one of `start`, directly or through others, `start` included. The
    composition roots are reached but not gone past: everything imports through them."""
    reverse: dict[str, set[str]] = {}
    for rel, deps in graph.items():
        for dep in deps:
            reverse.setdefault(dep, set()).add(rel)
    seen = set(start)
    todo = list(seen)
    while todo:
        rel = todo.pop()
        if rel in COMPOSITION_ROOTS:
            continue
        for importer in reverse.get(rel, ()):
            if importer not in seen:
                seen.add(importer)
                todo.append(importer)
    return seen


def imports_closure(graph: dict[str, set[str]], start: str) -> set[str]:
    """Every file `start` imports, directly or through others, `start` included."""
    seen = {start}
    todo = [start]
    while todo:
        for dep in graph.get(todo.pop(), ()):
            if dep not in seen:
                seen.add(dep)
                todo.append(dep)
    return seen


def dynamic_import_in_app(root: str) -> str | None:
    """The first file under app/ that imports by a computed name, or None."""
    for folder, dirs, names in os.walk(os.path.join(root, "app")):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        for name in sorted(names):
            if name.endswith(".py"):
                path = os.path.join(folder, name)
                try:
                    with open(path, encoding="utf-8") as fh:
                        if DYNAMIC_IMPORT.search(fh.read()):
                            return os.path.relpath(path, root).replace(os.sep, "/")
                except (OSError, UnicodeDecodeError):
                    return os.path.relpath(path, root).replace(os.sep, "/")
    return None


def imports_alembic(source: str) -> bool:
    """Whether `source` imports Alembic (anywhere, a function body included); unparsable counts as yes."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return True
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and any(a.name.split(".")[0] == "alembic" for a in node.names):
            return True
        if isinstance(node, ast.ImportFrom) and not node.level and (node.module or "").split(".")[0] == "alembic":
            return True
    return False


def _read(root: str, rel: str) -> str:
    try:
        with open(os.path.join(root, rel), encoding="utf-8") as fh:
            return fh.read()
    except (OSError, UnicodeDecodeError):
        return ""


def member_lookup_risk(root: str) -> str | None:
    """The first file that star-imports (app/, scripts/, tests/) or looks up a module's members by a
    computed name (app/, scripts/), or None: with one, a new function is not reached only by name."""
    for top in ("app", "scripts", "tests"):
        for folder, dirs, names in os.walk(os.path.join(root, top)):
            dirs[:] = sorted(d for d in dirs if d not in ("__pycache__", "node_modules"))
            for name in sorted(names):
                if not name.endswith(".py"):
                    continue
                rel = os.path.relpath(os.path.join(folder, name), root).replace(os.sep, "/")
                text = _read(root, rel)
                if STAR_IMPORT.search(text) or (top != "tests" and MEMBER_LOOKUP.search(text)):
                    return rel
    return None


def _module_name(rel: str) -> str:
    return rel[:-len(".py")].removesuffix("/__init__").replace("/", ".")


# --------------------------------------------------------------------------- select


@dataclass
class Selection:
    whole_suite: str | None = None  # the reason, when every test runs
    modules: set[str] = field(default_factory=set)  # test modules run whole
    tests: set[str] = field(default_factory=set)  # node ids the map selected
    reasons: list[str] = field(default_factory=list)

    def run_all(self, reason: str) -> Selection:
        if self.whole_suite is None:
            self.whole_suite = reason
        return self


@dataclass
class Repo:
    """What `select` reads from the checkout; a test passes its own."""

    root: str
    changed: list[str]  # files differing from the base (committed or not), both sides of a rename
    changed_since_map: list[str]  # files differing from the map's commit
    old_source: Callable[[str], str | None]  # a file at the base, None when it did not exist
    hunks: Callable[[str], list[Hunk]]  # the diff of a file against the base
    frontend_reading_tests: Callable[[], list[str]] = list


def always_run_modules(root: str) -> set[str]:
    found = set()
    for folder, dirs, names in os.walk(os.path.join(root, "tests")):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for name in names:
            rel = os.path.relpath(os.path.join(folder, name), root).replace(os.sep, "/")
            if not TEST_MODULE.match(rel):
                continue
            if ALWAYS_RUN.match(rel):
                found.add(rel)
                continue
            try:
                with open(os.path.join(folder, name), encoding="utf-8") as fh:
                    if SOURCE_MARKERS.search(fh.read()):
                        found.add(rel)
            except (OSError, UnicodeDecodeError):
                found.add(rel)
    return found


def select(data: dict, repo: Repo) -> Selection:
    """The backend tests `repo.changed` can reach, by the map `data` (the module docstring's rules)."""
    sel = Selection()
    files = data.get("files") or {}
    tests = data.get("tests") or []
    module_level: set[str] = set()
    bodies: set[str] = set()
    added: set[str] = set()
    harness: set[str] = set()
    migrations: list[str] = []
    risk: list[str | None] | None = None
    for rel in repo.changed:
        if ALEMBIC.match(rel):
            migrations.append(rel)
            continue
        whole = next((why for pattern, why in WHOLE_SUITE if pattern.search(rel)), None)
        if whole:
            return sel.run_all(f"{rel} changed: {whole}")
        if TEST_MODULE.match(rel):
            if os.path.exists(os.path.join(repo.root, rel)):
                sel.modules.add(rel)
            continue
        if rel.startswith("tests/"):
            if not rel.endswith(".py") or rel in (CONFTEST, "tests/__init__.py"):
                return sel.run_all(f"{rel} changed: the test harness")
            harness.add(rel)  # a support module: reached through the test modules that import it
            continue
        if rel.startswith("frontend/"):
            sel.modules.update(repo.frontend_reading_tests())
            continue
        if not BACKEND_CODE.match(rel):
            continue  # not code the backend tests run; the other lanes and the always-run tests cover it
        if rel not in files:
            if repo.old_source(rel) is not None:
                return sel.run_all(f"{rel} changed: the map has never seen it (no test ran it when it was recorded)")
            # New: no test has run it, so a test reaches it only through a module that imports it.
            added.add(rel)
            module_level.add(rel)
            continue
        path = os.path.join(repo.root, rel)
        new_source = None
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                new_source = fh.read()
        hunks = repo.hunks(rel)
        change = classify(repo.old_source(rel), new_source, hunks)
        if change.added and not change.module_level:
            if risk is None:
                risk = [member_lookup_risk(repo.root)]
            if risk[0]:
                change.module_level = True  # a new function may be reached by more than its name
        imported = set(files[rel].get("import") or [])
        if "*" in imported and (change.module_level or change.functions):
            return sel.run_all(f"{rel} changed: some of its code ran at import time")
        ran_early = sorted(change.functions & imported)
        if ran_early:
            return sel.run_all(f"{rel} changed: {ran_early[0]} ran at import time or in a shared fixture")
        cached = sorted(change.decorators & CACHE_DECORATORS)
        if cached:
            return sel.run_all(f"{rel} changed: a function under @{cached[0]} keeps its result across tests")
        if change.module_level and rel.startswith("app/"):
            return sel.run_all(f"{rel} changed outside a function body: {APP_MODULE_LEVEL}")
        if change.module_level:
            module_level.add(rel)
        elif change.functions:
            bodies.add(rel)
    if added:
        dynamic = dynamic_import_in_app(repo.root)
        if dynamic:
            return sel.run_all(f"{min(added)} is new and {dynamic} imports modules by a computed name")
    reached = set(bodies)
    graph: dict[str, set[str]] = {}
    if module_level or harness:
        gone = [rel for rel in module_level | harness if not os.path.exists(os.path.join(repo.root, rel))]
        graph = import_graph(repo.root, gone)
    if harness:
        conftest = os.path.join(repo.root, CONFTEST)
        loaded = imports_closure(graph, CONFTEST)
        text = ""
        if os.path.exists(conftest):
            with open(conftest, encoding="utf-8") as fh:
                text = fh.read()
        for rel in sorted(harness):
            if rel in loaded or re.search(r"\b" + re.escape(_module_name(rel)) + r"\b", text):
                return sel.run_all(f"{rel} changed: the test harness ({CONFTEST} loads or names it)")
        sel.modules.update(rel for rel in importers_closure(graph, harness)
                           if TEST_MODULE.match(rel) and os.path.exists(os.path.join(repo.root, rel)))
    if migrations:
        if imports_alembic(_read(repo.root, CONFTEST)):
            return sel.run_all(f"{migrations[0]} changed: {CONFTEST} runs Alembic")
        graph = graph or import_graph(repo.root)
        naming = {rel for rel in graph if rel.startswith("tests/") and rel != CONFTEST
                  and NAMES_ALEMBIC.search(_read(repo.root, rel))}
        sel.modules.update(rel for rel in importers_closure(graph, naming)
                           if TEST_MODULE.match(rel) and os.path.exists(os.path.join(repo.root, rel)))
        reached |= {rel for rel in graph if BACKEND_CODE.match(rel) and imports_alembic(_read(repo.root, rel))}
    if module_level:
        closure = importers_closure(graph, module_level)
        # A function that ran at import time in a changed file, or in a file importing one (a
        # registry's register_*, say), may read what changed; what it did then belongs to no test.
        wiring = sorted(rel for rel in closure
                        if rel not in COMPOSITION_ROOTS and (files.get(rel) or {}).get("import"))
        if wiring:
            first = files[wiring[0]]["import"][0]
            return sel.run_all(f"{wiring[0]} ran {first} at import time or in a shared fixture, and it is or "
                               "imports what changed")
        reached |= closure
        sel.modules.update(rel for rel in closure if TEST_MODULE.match(rel) and os.path.exists(
            os.path.join(repo.root, rel)))
    for rel in sorted(reached):
        for i in (files.get(rel) or {}).get("tests") or []:
            sel.tests.add(tests[i])
    sel.modules.update(always_run_modules(repo.root))
    # A test module changed since the map was recorded: its own entries are missing or stale.
    sel.modules.update(rel for rel in repo.changed_since_map
                       if TEST_MODULE.match(rel) and os.path.exists(os.path.join(repo.root, rel)))
    sel.reasons = [(f"{len(bodies)} file(s) changed in function bodies, {len(module_level)} at module level"
                    f" ({len(added)} new; {len(reached - bodies - module_level)} file(s) import them),"
                    f" {len(harness)} test support module(s), {len(migrations)} migration file(s)")]
    return sel


def selection_plan(data: dict, sel: Selection) -> dict:
    """What tests/coverage_map_plugin.py reads: the modules to collect, and within the modules run for
    the map's sake, the tests the map knows and did not select. A test the map does not know (new,
    or one that runs no app code) is never left out."""
    whole = set(sel.modules)
    by_module: dict[str, set[str]] = {}
    for nodeid in sel.tests:
        by_module.setdefault(nodeid.split("::", 1)[0], set()).add(nodeid)
    skip = sorted(nodeid for nodeid in data.get("tests") or []
                  if nodeid.split("::", 1)[0] in by_module and nodeid.split("::", 1)[0] not in whole
                  and nodeid not in by_module[nodeid.split("::", 1)[0]])
    return {"modules": sorted(whole | set(by_module)), "skip": skip}


def describe(data: dict, sel: Selection, behind: int | None = None) -> str:
    """One line for the check's record and the `nexotec/check` status."""
    where = "map {}{}".format(str(data.get("commit") or "?")[:8],
                              "" if behind is None else f", {behind} behind main")
    if sel.whole_suite:
        return f"whole suite ({sel.whole_suite}; {where})"
    plan = selection_plan(data, sel)
    return "selected {} test modules, {} known tests left out ({})".format(
        len(plan["modules"]), len(plan["skip"]), where)


# --------------------------------------------------------------------------- the checkout


def _git(root: str, *args: str, binary: bool = False, timeout: int = 120):
    proc = subprocess.run(["git", *args], cwd=root, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False,
                          timeout=timeout)
    if proc.returncode != 0:
        return None
    return proc.stdout if binary else proc.stdout.decode("utf-8", "replace")


def checkout_repo(root: str, base: str, map_commit: str, frontend_reading_tests=list) -> Repo:
    def names(*args: str) -> list[str]:
        out = _git(root, "diff", "--name-only", "--no-renames", *args) or ""
        untracked = _git(root, "ls-files", "--others", "--exclude-standard") or ""
        return sorted({f for f in (out + "\n" + untracked).splitlines() if f})

    def old_source(rel: str) -> str | None:
        return _git(root, "show", f"{base}:{rel}")

    def hunks(rel: str) -> list[Hunk]:
        return parse_hunks(_git(root, "diff", "-U0", "--no-renames", base, "--", rel) or "")

    return Repo(root, names(base), names(map_commit), old_source, hunks, frontend_reading_tests)


def fetch_map(root: str) -> tuple[dict | None, str]:
    """(map, problem): the newest map on `origin/ci/coverage-map`."""
    ref = "refs/remotes/origin/" + MAP_BRANCH
    try:
        fetched = _git(root, "fetch", "--quiet", "--no-tags", "origin", f"+refs/heads/{MAP_BRANCH}:{ref}",
                       timeout=90)
    except subprocess.TimeoutExpired:
        fetched = None
    if fetched is None and _git(root, "rev-parse", "--verify", "--quiet", ref) is None:
        return None, f"no map: `origin/{MAP_BRANCH}` could not be fetched"
    blob = _git(root, "show", f"{ref}:{MAP_FILE}", binary=True)
    data = loads(blob) if blob else None
    if data is None:
        return None, f"no map this code reads on `origin/{MAP_BRANCH}`"
    return data, ""


def usable(root: str, data: dict) -> tuple[int | None, str]:
    """(commits of main since the map, problem): the map's commit must be on HEAD's history and at
    most MAX_AGE first-parent commits behind origin/main."""
    commit = str(data.get("commit"))
    if _git(root, "merge-base", "--is-ancestor", commit, "HEAD") is None:
        return None, f"map {commit[:8]} is not on HEAD's history (merge origin/main)"
    count = (_git(root, "rev-list", "--count", "--first-parent", f"{commit}..origin/main") or "").strip()
    behind = int(count) if count.isdigit() else None
    if behind is None or behind > MAX_AGE:
        return behind, f"map {commit[:8]} is {behind} commits of main old (at most {MAX_AGE})"
    return behind, ""


# --------------------------------------------------------------------------- command line


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="coverage_map.py")
    sub = parser.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("data_files", nargs="+")
    b.add_argument("out")
    b.add_argument("--commit", required=True)
    b.add_argument("--root", default=".")
    s = sub.add_parser("select")
    s.add_argument("map")
    s.add_argument("--base", default=None)
    s.add_argument("--root", default=".")
    args = parser.parse_args(argv)
    if args.cmd == "build":
        data = build(args.data_files, args.root, args.commit)
        dump(data, args.out)
        print("map for {}: {} tests, {} files".format(args.commit[:12], len(data["tests"]), len(data["files"])))
        return 0
    with open(args.map, "rb") as fh:
        read = loads(fh.read())
    if read is None:
        print("not a map this code reads: " + args.map, file=sys.stderr)
        return 2
    data = read
    root = os.path.abspath(args.root)
    base = args.base or (_git(root, "merge-base", "HEAD", "origin/main") or "").strip()
    sel = select(data, checkout_repo(root, base, str(data["commit"])))
    print(describe(data, sel))
    for reason in sel.reasons:
        print("  " + reason)
    plan = selection_plan(data, sel)
    print("  modules: {}, tests left out: {}".format(len(plan["modules"]), len(plan["skip"])))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
