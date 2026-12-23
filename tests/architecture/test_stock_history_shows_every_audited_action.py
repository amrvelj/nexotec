"""KAN-1265 PR 8 (Anto, 23.12.2026, ruling (3); ADR-411): the car's «Verlauf» shows every change Stock
audits on the car — but reservations, Wagenbuch lines and listing-text edits. So every `action`
written with `entity_type="stock_item"` is either shown (`stock_history.SHOWN`) or excluded here with
its reason; a new audited write fails this test until it is worded or excluded.

The scan reads every module of `app/` for calls of `app.core.audit.record_audit_event`, a name followed
through any chain of imports and re-exports (`public.py`). It reads a call's `entity_type` and `action`
to strings in these ways only: a literal or a conditional of literals; a module-level constant bound
once (never `global`); a function of the module returning those; a parameter of the enclosing
module-level function, read at every call of it in every module, by keyword, position or default.
Anything else fails by name: an `action` on `stock_item` always, an `entity_type` unless
`DYNAMIC_ENTITY_TYPES` names it with why it is never `stock_item` (none in inventory). So do: the
writer or a forwarding function used other than by calling it; a name the function binds itself
(assigned, `global`, `nonlocal`, a reassigned parameter); a star import; `app.core.audit` used other
than by naming one of its functions, or named in a string. Code built at run time past these (`exec`,
`sys.modules`, a module name assembled from parts) is not read; app/ has none today.
"""

from __future__ import annotations

import ast
import functools
import importlib
import pathlib
from dataclasses import dataclass, field

import pytest

from app.inventory.services.stock_history import SHOWN

_ROOT = pathlib.Path(__file__).resolve().parents[2]
_WRITER = ("app.core.audit", "record_audit_event")

EXCLUDED: dict[str, str] = {
    "invoicing_gate_alarm": "an internal alarm that Sales' invoicing gate was passed, not a change to the car (Anto, 23.12.2026)",
}

# (module, entity_type as written) -> why it is never "stock_item". Outside inventory only; each is
# a `ListSpec` of its module, and `test_a_dynamic_entity_type_is_never_the_stock_item` reads them all.
DYNAMIC_ENTITY_TYPES: dict[tuple[str, str], str] = {
    ("app.parts.services.master_data", "spec.entity_type"): "a parts master-data list's `ListSpec` (units, groups, reasons)",
    ("app.parts.services.master_data", "ARTICLE_GROUPS.entity_type"): "the article groups' `ListSpec`",
    ("app.planning.services.lists", "spec.entity_type"): "a planning list's `ListSpec` (workplace and technician types, qualifications)",
}


class _Unreadable(Exception):
    pass


Function = ast.FunctionDef | ast.AsyncFunctionDef


@dataclass
class _Module:
    name: str
    tree: ast.Module
    imports: dict[str, tuple[str, str | None]] = field(default_factory=dict)  # local -> (module, attr | None)
    owner: dict[ast.AST, Function] = field(default_factory=dict)  # node -> innermost enclosing function
    parent: dict[ast.AST, ast.AST] = field(default_factory=dict)

    @property
    def path(self) -> str:
        return self.name.replace(".", "/") + ".py"

    @functools.cached_property
    def functions(self) -> dict[str, Function]:
        return {n.name: n for n in self.tree.body if isinstance(n, Function)}


def _index(sources: dict[str, str]) -> dict[str, _Module]:
    modules: dict[str, _Module] = {}
    for dotted, source in sources.items():
        name = dotted.removesuffix(".__init__")
        package = dotted.split(".")[:-1]
        module = modules[name] = _Module(name, ast.parse(source))
        for node in ast.walk(module.tree):  # outer before inner, so the innermost function wins
            module.parent.update((child, node) for child in ast.iter_child_nodes(node))
            if isinstance(node, Function):
                module.owner.update((inner, node) for inner in ast.walk(node))
            if isinstance(node, ast.Import):
                for alias in node.names:
                    module.imports[alias.asname or alias.name.split(".")[0]] = (alias.asname and alias.name or alias.name.split(".")[0], None)
            elif isinstance(node, ast.ImportFrom):
                base = ".".join([*package[: len(package) - node.level + 1], *filter(None, [node.module])]) if node.level else node.module or ""
                for alias in node.names:
                    sub = f"{base}.{alias.name}"
                    is_module = sub in sources or f"{sub}.__init__" in sources
                    module.imports[alias.asname or alias.name] = (sub, None) if is_module else (base, alias.name)
    return modules


class _Scan:
    def __init__(self, sources: dict[str, str]) -> None:
        self.modules = _index(sources)
        self.dynamic: set[tuple[str, str]] = set()  # the DYNAMIC_ENTITY_TYPES entries met
        self._uses: dict[tuple[str, str], list[tuple[_Module, ast.expr]]] = {}
        for module in self.modules.values():
            for node in ast.walk(module.tree):
                if isinstance(node, ast.Name | ast.Attribute) and not isinstance(module.parent.get(node), ast.Attribute):
                    named = None if isinstance(node.ctx, ast.Store) else self.refers_to(module, node)
                    if named is not None:
                        self._uses.setdefault(named, []).append((module, node))

    def refers_to(self, module: _Module, expr: ast.expr) -> tuple[str, str | None] | None:
        """(module, top-level name) `expr` names; (module, None) for a module itself."""

        if isinstance(expr, ast.Name):
            return self.defined(module.imports.get(expr.id, (module.name, expr.id)))
        if isinstance(expr, ast.Attribute):
            base = self.refers_to(module, expr.value)
            if base is not None and base[1] is not None:  # `from app.inventory import helpers`
                base = (f"{base[0]}.{base[1]}", None) if f"{base[0]}.{base[1]}" in self.modules else None
            if base is not None and f"{base[0]}.{expr.attr}" in self.modules:
                return f"{base[0]}.{expr.attr}", None
            return self.defined((base[0], expr.attr)) if base is not None else None
        return None

    def defined(self, target: tuple[str, str | None]) -> tuple[str, str | None]:
        """`target` followed through every re-export (`public.py`) to the module defining it."""

        seen = set()
        while target[1] is not None and target[0] in self.modules and target not in seen:
            seen.add(target)
            if (imported := self.modules[target[0]].imports.get(target[1])) is None:
                break
            target = imported
        return target

    def calls_of(self, target: tuple[str, str]) -> list[tuple[_Module, ast.Call]]:
        calls = []
        for module, node in self._uses.get(target, []):
            call = module.parent.get(node)
            if not (isinstance(call, ast.Call) and call.func is node):
                raise _Unreadable(f"{target[1]}() is used other than by calling it")
            calls.append((module, call))
        return calls

    def constant(self, target: tuple[str, str | None], depth: int) -> set[str]:
        module = self.modules.get(target[0])
        if module is None or target[1] is None:
            raise _Unreadable(f"{target[0]} is not a name in app/")
        if target[1] in module.functions:  # a function of the module returning literals (sales' `_entity_type`)
            returns = [n.value for n in ast.walk(module.functions[target[1]]) if isinstance(n, ast.Return)]
            if not returns or None in returns:
                raise _Unreadable(f"{target[1]}() does not return a string")
            return set().union(*(self.values(module, None, r, depth + 1) for r in returns if r is not None))
        binds = [n for n in ast.walk(module.tree) if _binds(n, target[1]) and module.owner.get(n) is None]
        rebound = any(isinstance(n, ast.Global) and target[1] in n.names for n in ast.walk(module.tree))
        assigned = [p.value for n in binds if isinstance(p := module.parent.get(n), ast.Assign | ast.AnnAssign)]
        if rebound or len(binds) != 1 or len(assigned) != 1 or assigned[0] is None:
            raise _Unreadable(f"{target[1]} is not one module-level constant of {target[0]}")
        return self.values(module, None, assigned[0], depth + 1)

    def values(self, module: _Module, fn: Function | None, expr: ast.expr, depth: int = 0) -> set[str]:
        """The strings `expr` can be: a literal, a constant, a module function's result, or a
        parameter of `fn` read at every call of `fn` in every module."""

        if depth > 12:
            raise _Unreadable("the chain is too deep to read")
        if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
            return {expr.value}
        if isinstance(expr, ast.IfExp):
            return self.values(module, fn, expr.body, depth + 1) | self.values(module, fn, expr.orelse, depth + 1)
        if isinstance(expr, ast.Name) and fn is not None and (bound := _bound_in(module, fn, expr.id)):
            raise _Unreadable(bound)
        if isinstance(expr, ast.Name) and fn is not None and expr.id in _parameters(fn):
            if module.functions.get(fn.name) is not fn:
                raise _Unreadable(f"{fn.name}() is not a module-level function")
            calls = self.calls_of((module.name, fn.name))
            if not calls:
                raise _Unreadable(f"{fn.name}() has no caller")
            return set().union(*(self.values(m, m.owner.get(c), _argument(c, fn, expr.id), depth + 1) for m, c in calls))
        if isinstance(expr, ast.Call):
            target = self.refers_to(module, expr.func)
            if target is not None and target[0] == module.name and target[1] in module.functions:
                return self.constant(target, depth + 1)
        elif isinstance(expr, ast.Name | ast.Attribute) and (target := self.refers_to(module, expr)) is not None:
            if target[1] is not None and (target[0] != module.name or not isinstance(expr, ast.Attribute)):
                return self.constant(target, depth + 1)
        raise _Unreadable(f"`{ast.unparse(expr)}` cannot be read")

    def run(self) -> tuple[dict[str, list[str]], list[str]]:
        found: dict[str, list[str]] = {}
        unreadable: list[str] = []
        writes, audit = [], _WRITER[0]
        for module in self.modules.values():
            unreadable += [f"{module.path}:{n.lineno}: a star import hides what it binds" for n in ast.walk(module.tree)
                           if isinstance(n, ast.ImportFrom) and any(a.name == "*" for a in n.names)]
            unreadable += [f"{module.path}:{n.lineno}: {audit} is named in a string" for n in ast.walk(module.tree)
                           if isinstance(n, ast.Constant) and n.value == audit]
        unreadable += [f"{m.path}:{n.lineno}: {audit} is used other than by naming one of its functions"
                       for m, n in self._uses.get((audit, None), [])]
        unreadable.sort()
        for module, node in self._uses.get(_WRITER, []):
            call = module.parent.get(node)
            if isinstance(call, ast.Call) and call.func is node:
                writes.append((module, call))
            else:
                unreadable.append(f"{module.path}:{node.lineno}: record_audit_event is used other than by calling it")
        for module, call in writes:
            where, fn, entity = f"{module.path}:{call.lineno}", module.owner.get(call), _keyword(call, "entity_type")
            if entity is None:
                unreadable.append(f"{where}: entity_type is not passed by keyword")
                continue
            try:
                entities = self.values(module, fn, entity)
            except _Unreadable as cause:
                written = ast.unparse(entity)
                if not module.name.startswith("app.inventory.") and (module.name, written) in DYNAMIC_ENTITY_TYPES:
                    self.dynamic.add((module.name, written))
                elif "cannot be read" in str(cause):
                    unreadable.append(f"{where}: entity_type `{written}` cannot be read")
                else:
                    unreadable.append(f"{where}: entity_type: {cause}")
                continue
            if "stock_item" in entities:
                try:
                    for value in self.values(module, fn, _keyword(call, "action") or ast.Constant(None)):
                        found.setdefault(value, []).append(where)
                except _Unreadable as cause:
                    unreadable.append(f"{where}: action: {cause}")
        return found, unreadable


def _binds(node: ast.AST, name: str) -> bool:
    return isinstance(node, ast.Name) and node.id == name and not isinstance(node.ctx, ast.Load) or (
        isinstance(node, ast.Global | ast.Nonlocal) and name in node.names
    )


def _bound_in(module: _Module, fn: Function, name: str) -> str | None:
    """Why `name` in `fn` is not the module's or the parameter's as passed: `fn` or a function around it binds it."""

    outer: ast.AST | None = fn
    while outer is not None:
        if isinstance(outer, Function) and (any(_binds(n, name) for n in ast.walk(outer)) or outer is not fn and name in _parameters(outer)):
            return f"`{name}` is {'reassigned' if outer is fn and name in _parameters(fn) else 'bound'} in {outer.name}()"
        outer = module.parent.get(outer)
    return None


def _parameters(fn: Function) -> set[str]:
    return {a.arg for a in (*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs)}


def _keyword(node: ast.Call, name: str) -> ast.expr | None:
    return next((kw.value for kw in node.keywords if kw.arg == name), None)


def _argument(call: ast.Call, fn: Function, name: str) -> ast.expr:
    """What `call` (a call of `fn`) passes for `fn`'s parameter `name`: by keyword, by position or its default."""

    if any(isinstance(a, ast.Starred) for a in call.args) or any(kw.arg is None for kw in call.keywords):
        raise _Unreadable(f"{fn.name}() is called with *args or **kwargs")
    positional = [a.arg for a in (*fn.args.posonlyargs, *fn.args.args)]
    defaults = dict(zip(positional[len(positional) - len(fn.args.defaults):], fn.args.defaults, strict=True))
    defaults |= {a.arg: d for a, d in zip(fn.args.kwonlyargs, fn.args.kw_defaults, strict=True) if d is not None}
    if (passed := _keyword(call, name)) is not None:
        return passed
    if name in positional and positional.index(name) < len(call.args):
        return call.args[positional.index(name)]
    if name in defaults:
        return defaults[name]
    raise _Unreadable(f"{fn.name}() is called without {name}")


def scan(sources: dict[str, str]) -> tuple[dict[str, list[str]], list[str]]:
    """Each action written on `stock_item`, with where; and what the scan could not read."""

    return _Scan(sources).run()


@functools.cache
def _app() -> tuple[dict[str, list[str]], list[str], frozenset[tuple[str, str]]]:
    scanned = _Scan({
        ".".join(path.relative_to(_ROOT).with_suffix("").parts): path.read_text(encoding="utf-8")
        for path in sorted((_ROOT / "app").rglob("*.py"))
    })
    found, unreadable = scanned.run()
    return found, unreadable, frozenset(scanned.dynamic)


def audited_stock_item_actions() -> tuple[dict[str, list[str]], list[str]]:
    found, unreadable, _ = _app()
    return found, unreadable


def test_the_scan_reads_every_audit_write_and_finds_the_known_ones():
    found, unreadable = audited_stock_item_actions()
    assert unreadable == []
    # The scan follows `_clear(action=…)` to its two callers, and reads the plain literals.
    assert {"not_for_listing_undone", "not_for_listing_cleared", "purchase_booked", "invoicing_gate_alarm"} <= found.keys()


def test_every_action_stock_audits_on_the_car_is_shown_or_excluded_with_its_reason():
    found, _ = audited_stock_item_actions()
    unclassified = {action: where for action, where in found.items() if action not in SHOWN and action not in EXCLUDED}
    assert unclassified == {}, "word it in stock_history (a Kind, SHOWN) or add it to EXCLUDED with its reason"


def test_shown_and_excluded_are_apart_and_name_only_what_stock_writes():
    found, _ = audited_stock_item_actions()
    assert SHOWN.isdisjoint(EXCLUDED)
    assert set(EXCLUDED) <= found.keys()
    # Every audited kind the Verlauf words is one Stock writes (the intake is the car's own stamp).
    assert SHOWN <= found.keys()


def test_a_dynamic_entity_type_is_named_where_the_scan_meets_it_and_is_never_the_stock_item():
    _, _, met = _app()
    assert met == DYNAMIC_ENTITY_TYPES.keys()  # none stale
    assert all(not module.startswith("app.inventory.") for module, _ in DYNAMIC_ENTITY_TYPES)
    for module in {module for module, _ in DYNAMIC_ENTITY_TYPES}:
        specs = [v for v in vars(importlib.import_module(module)).values() if type(v).__name__ == "ListSpec"]
        assert specs and "stock_item" not in {spec.entity_type for spec in specs}, module


# --- the scan itself, on small synthetic sources (KAN-1265 PR 8a reviews, F2) --------------------

_W = "from app.core.audit import record_audit_event\n"
_STAMP_CAR = _W + "def stamp_car(db, *, action):\n    record_audit_event(db, entity_type='stock_item', action=action)\n"
_FORWARDER = _W + "def audit(db, action):\n    record_audit_event(db, entity_type='stock_item', action=action)\n"
_CASES = {
    "an alias of the writer": ({"inventory.a": (
        "from app.core.audit import record_audit_event as write\n"
        "def f(db):\n    write(db, entity_type='stock_item', action='aliased')\n")}, ["aliased"], []),
    "the writer handed on as a value": ({"inventory.a": _W + "write = record_audit_event\n"}, [], [
        "app/inventory/a.py:2: record_audit_event is used other than by calling it"]),
    "another context's write, through a module and a constant": ({
        "sales.a": ("from app.core import audit\nfrom app.sales.names import CAR\n"
                    "def f(db):\n    audit.record_audit_event(db, entity_type=CAR, action='from_sales')\n"),
        "sales.names": "CAR = 'stock_item'\n"}, ["from_sales"], []),
    "an entity type not read, outside the list": ({"sales.a": _W + (
        "def f(db, pick):\n    record_audit_event(db, entity_type=pick.kind, action='x')\n")}, [], [
        "app/sales/a.py:3: entity_type `pick.kind` cannot be read"]),
    "a forwarder called in other modules, by keyword, position and default": ({
        "inventory.helpers": _W + (
            "def audit(db, item, action, entity='stock_item'):\n"
            "    record_audit_event(db, entity_type=entity, action=action)\n"
            "def g(db, item):\n    audit(db, item, 'positional')\n"),
        "inventory.other": (
            "from app.inventory.helpers import audit as stamp\nfrom app.inventory import helpers\n"
            "def f(db, item):\n    stamp(db, item, action='far_away')\n    helpers.audit(db, item, 'dotted')\n")},
        ["dotted", "far_away", "positional"], []),
    "a forwarder handed on as a value": ({
        "inventory.helpers": _FORWARDER,
        "inventory.other": "from app.inventory.helpers import audit\nHANDLERS = [audit]\n"}, [], [
        "app/inventory/helpers.py:3: action: audit() is used other than by calling it"]),
    "an entity type not passed by keyword, or not read in inventory": ({"inventory.services.x": _W + (
        "def f(db, spec, payload):\n    record_audit_event(db, entity_type=spec.entity_type, action='x')\n"
        "    record_audit_event(db, **payload)\n")}, [], [
        "app/inventory/services/x.py:3: entity_type `spec.entity_type` cannot be read",
        "app/inventory/services/x.py:4: entity_type is not passed by keyword"]),
    "the writer re-exported, under its name and another": ({
        "inventory.audit_helpers": _W,
        "core.history": "from app.core.audit import record_audit_event as stamp\n",
        "inventory.a": (
            "from app.inventory.audit_helpers import record_audit_event\nfrom app.core.history import stamp\n"
            "def f(db):\n    record_audit_event(db, entity_type='stock_item', action='re_exported')\n"
            "    stamp(db, entity_type='stock_item', action='re_stamped')\n")}, ["re_exported", "re_stamped"], []),
    "a forwarder re-exported through public and called from another context": ({
        "inventory.services.x": _STAMP_CAR + "def f(db):\n    stamp_car(db, action='vin_corrected')\n",
        "inventory.public": "from app.inventory.services.x import stamp_car\n",
        "sales.services.y": "from app.inventory.public import stamp_car\ndef g(db):\n    stamp_car(db, action='sales_hidden_write')\n"},
        ["sales_hidden_write", "vin_corrected"], []),
    "the same, with no caller in its own module": ({
        "inventory.services.x": _STAMP_CAR,
        "inventory.public": "from app.inventory.services.x import stamp_car\n",
        "sales.services.y": "from app.inventory.public import stamp_car\ndef g(db):\n    stamp_car(db, action='sales_hidden_write')\n"},
        ["sales_hidden_write"], []),
    "a name the function binds itself": ({"inventory.a": _W + (
        "ACTION = 'shown'\nE = 'contract'\n"
        "def f(db):\n    ACTION = 'local'\n    record_audit_event(db, entity_type='stock_item', action=ACTION)\n"
        "def g(db):\n    E = 'stock_item'\n    record_audit_event(db, entity_type=E, action='hidden')\n"
        "def h(db):\n    global ACTION\n    record_audit_event(db, entity_type='stock_item', action=ACTION)\n"
        "def audit(db, action):\n    action = action.upper()\n    record_audit_event(db, entity_type='stock_item', action=action)\n"
        "def k(db):\n    audit(db, 'x')\n")}, [], [
        "app/inventory/a.py:6: action: `ACTION` is bound in f()",
        "app/inventory/a.py:9: entity_type: `E` is bound in g()",
        "app/inventory/a.py:12: action: `ACTION` is bound in h()",
        "app/inventory/a.py:15: action: `action` is reassigned in audit()"]),
    "a star import, or any other reach into the audit module": ({
        "inventory.a": "from app.core.audit import *\n",
        "inventory.b": "from app.core import audit\nwrite = getattr(audit, 'record_audit_event')\n",
        "inventory.c": "import importlib\naudit = importlib.import_module('app.core.audit')\n"}, [], [
        "app/inventory/a.py:1: a star import hides what it binds",
        "app/inventory/b.py:2: app.core.audit is used other than by naming one of its functions",
        "app/inventory/c.py:2: app.core.audit is named in a string"]),
}


@pytest.mark.parametrize("case", _CASES)
def test_the_scan_on_synthetic_sources(case):
    modules, actions, failures = _CASES[case]
    found, unreadable = scan({
        "app.core.audit": "def record_audit_event(db, *, entity_type, entity_id, tenant_id, action, **rest): ...\n",
        **{f"app.{name}": source for name, source in modules.items()},
    })
    assert (sorted(found), unreadable) == (actions, failures)
