"""KAN-1265 PR 8 (Anto, 23.12.2026, ruling (3); ADR-411 and its addendum): the car's «Verlauf» shows
every change Stock audits on the car — but reservations, Wagenbuch lines and listing-text edits.

What is guaranteed, and how:
- Stock writes a car's audit rows only through `services/stock_item_audit.py::record_stock_item_audit`,
  whose `action` is a `StockItemAuditAction` (mypy refuses a plain string from an annotated caller;
  the enum refuses an unknown value at run time). Every member is
  shown (`stock_history.SHOWN`) or excluded here with its reason — complete by construction.
- No other inventory module reaches the core audit log: none names `record_audit_event`, `AuditEvent`,
  `list_audit_events`, `audit_model`, `app.core.audit` or the table `audit_event` anywhere in its text (an import, a re-export
  from the writer's own module, an attribute, a string), and none imports `app.core.audit`,
  `app.core` or `app` in any form (`from app.core import audit`, a relative or a function-local import
  included), nor raw SQL on the table, in any letter case. The one limit: a name assembled at run time (`getattr(x, "record_" + …)`, `__import__` of
  a built string) is not read, and is left to review.
- No module in `app/` outside inventory writes a `stock_item` row: no call of `record_audit_event` or
  `AuditEvent`, under its own name or an alias an import gives it (from any module), whose `entity_type` reads "stock_item" — a literal, or a string constant bound once
  at module scope, its own or one it imports (`X`, `module.X`). An entity type computed otherwise
  (parts' and planning's list specs, sales' `_entity_type(deal)`) is not read: rule 1 (one writer per
  fact) keeps Stock's rows Stock's, and review holds it; so does a writer re-bound by assignment
  (`w = record_audit_event`).
"""

from __future__ import annotations

import ast
import pathlib
import re

import pytest

from app.inventory.services.stock_history import SHOWN
from app.inventory.services.stock_item_audit import StockItemAuditAction

_APP = pathlib.Path(__file__).resolve().parents[2] / "app"
_WRITER = "inventory/services/stock_item_audit.py"
_AUDIT = "app.core.audit"

EXCLUDED: dict[str, str] = {
    "deleted": "a deleted car's page and its «Verlauf» answer 404 (KAN-926); the row stays in the log for the record",
    "invoicing_gate_alarm": "an internal alarm that Sales' invoicing gate was passed, not a change to the car (Anto, 23.12.2026)",
}


_AUDIT_NAMES = re.compile(r"\b(record_audit_event|AuditEvent|list_audit_events|audit_model|(?i:audit_event))\b|app\.core\.audit")
_WRITERS = {"record_audit_event": f"{_AUDIT}.record_audit_event", "AuditEvent": f"{_AUDIT}_model.AuditEvent"}


def _imports(path: str, tree: ast.Module) -> list[tuple[ast.stmt, str, str | None, str]]:
    """(node, module, name, the local name it binds) for each import; a relative one resolved against
    `path` (under app/)."""

    package = ["app", *path.removesuffix(".py").split("/")[:-1]]
    found: list[tuple[ast.stmt, str, str | None, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [(node, a.name if a.asname else a.name.split(".")[0], None, a.asname or a.name.split(".")[0])
                      for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = ".".join([*package[: len(package) - node.level + 1], *filter(None, [node.module])]) if node.level else node.module or ""
            found += [(node, base, a.name, a.asname or a.name) for a in node.names]
    return found


def inventory_reaches_audit(sources: dict[str, str]) -> list[str]:
    """Each place an inventory module (path under app/) other than the one writer reaches the audit log."""

    found = []
    for path, source in sorted(sources.items()):
        if not path.startswith("inventory/") or path == _WRITER:
            continue
        found += [f"{path}: names {name}" for name in sorted({m.group(0) for m in _AUDIT_NAMES.finditer(source)})]
        for node, module, name, _ in _imports(path, ast.parse(source)):
            dotted = f"{module}.{name}" if name else module
            if dotted.startswith(_AUDIT) or dotted in {"app", "app.core"}:
                found.append(f"{path}:{node.lineno}: imports {dotted}")
    return found


def _module_file(module: str, sources: dict[str, str]) -> str | None:
    stem = module.removeprefix("app.").replace(".", "/")
    return next((f for f in (f"{stem}.py", f"{stem}/__init__.py") if f in sources and module.startswith("app.")), None)


def _constants(source: str) -> dict[str, str]:
    """The module's string constants bound once at module scope."""

    bound: dict[str, list[ast.expr | None]] = {}
    for node in ast.parse(source).body:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        for target in targets:
            if isinstance(target, ast.Name):
                bound.setdefault(target.id, []).append(getattr(node, "value", None))
    return {
        name: values[0].value for name, values in bound.items()
        if len(values) == 1 and isinstance(values[0], ast.Constant) and isinstance(values[0].value, str)
    }


def _entity_type(expr: ast.expr, path: str, tree: ast.Module, sources: dict[str, str]) -> str | None:
    """A literal, or a module-level constant: its own, or one an import names (`X` or `module.X`), one level."""

    if isinstance(expr, ast.Constant):
        return expr.value if isinstance(expr.value, str) else None
    imported: dict[str, tuple[str, str | None]] = {}
    for _, module, name, local in _imports(path, tree):
        as_module = f"{module}.{name}" if name else module
        imported[local] = (as_module, None) if name is None or _module_file(as_module, sources) else (module, name)
    if isinstance(expr, ast.Name):
        if expr.id in (own := _constants(sources[path])):
            return own[expr.id]
        module, name = imported.get(expr.id, ("", None))
    elif isinstance(expr, ast.Attribute) and isinstance(expr.value, ast.Name):
        module, name = imported.get(expr.value.id, ("", None))
        module, name = (module, expr.attr) if name is None else ("", None)
    else:
        return None
    file = _module_file(module, sources)
    return _constants(sources[file]).get(name) if file and name else None


def stock_item_written_elsewhere(sources: dict[str, str]) -> list[str]:
    """Each call outside inventory of `record_audit_event` or `AuditEvent` — by its own name, or an alias
    an import gives it from whichever module — whose `entity_type` reads "stock_item" (a literal, or a
    module-level constant: its own or one it imports)."""

    found = []
    for path, source in sorted(sources.items()):
        if path.startswith("inventory/"):
            continue
        tree = ast.parse(source)
        aliases = {local: imported for _, _, imported, local in _imports(path, tree) if imported in _WRITERS}
        for node in ast.walk(tree):
            callee = getattr(node, "func", None)
            name = callee.id if isinstance(callee, ast.Name) else getattr(callee, "attr", None)
            name = aliases.get(name, name) if isinstance(callee, ast.Name) else name
            if isinstance(node, ast.Call) and name in _WRITERS and any(
                kw.arg == "entity_type" and _entity_type(kw.value, path, tree, sources) == "stock_item"
                for kw in node.keywords
            ):
                found.append(f"{path}:{node.lineno}: {name}(entity_type='stock_item')")
    return found


def _app() -> dict[str, str]:
    return {path.relative_to(_APP).as_posix(): path.read_text(encoding="utf-8") for path in sorted(_APP.rglob("*.py"))}


def test_every_action_stock_audits_on_the_car_is_shown_or_excluded_with_its_reason():
    actions = {member.value for member in StockItemAuditAction}
    assert SHOWN.isdisjoint(EXCLUDED)
    assert actions == SHOWN | EXCLUDED.keys(), "word it in stock_history (a Kind, SHOWN) or add it to EXCLUDED with its reason"


def test_inventory_reaches_the_audit_log_only_through_its_one_writer():
    assert inventory_reaches_audit(_app()) == []


def test_no_other_context_writes_a_stock_item_audit_row():
    assert stock_item_written_elsewhere(_app()) == []


@pytest.mark.parametrize(("path", "source", "finding"), [
    ("inventory/services/a.py", "def f():\n    from app.core import audit\n", "inventory/services/a.py:2: imports app.core.audit"),
    ("inventory/a.py", "import app.core.audit_model as m\n", "inventory/a.py: names app.core.audit"),
    ("inventory/a.py", "def f():\n    from app import core\n", "inventory/a.py:2: imports app.core"),
    ("inventory/a.py", "import importlib\nm = importlib.import_module('app.core.audit')\n", "inventory/a.py: names app.core.audit"),
    # The fourth review: through the one writer's own module-level names, and a relative import.
    ("inventory/a.py", "from app.inventory.services.stock_item_audit import record_audit_event\n",
     "inventory/a.py: names record_audit_event"),
    ("inventory/a.py", "from app.inventory.services import stock_item_audit\nstock_item_audit.record_audit_event(db)\n",
     "inventory/a.py: names record_audit_event"),
    ("inventory/a.py", "from app.inventory.services.stock_item_audit import AuditEvent\n", "inventory/a.py: names AuditEvent"),
    ("inventory/services/a.py", "from ...core import audit\n", "inventory/services/a.py:1: imports app.core.audit"),
    # The fifth review: raw SQL on the table.
    ("inventory/a.py", "db.execute(text('INSERT INTO audit_event (action) VALUES (:a)'))\n", "inventory/a.py: names audit_event"),
    ("inventory/a.py", "db.execute(text('INSERT INTO AUDIT_EVENT (action) VALUES (:a)'))\n", "inventory/a.py: names AUDIT_EVENT"),
])
def test_an_inventory_module_reaching_the_audit_log_is_named(path, source, finding):
    assert finding in inventory_reaches_audit({path: source, _WRITER: "from app.core.audit import record_audit_event\n"})
    assert inventory_reaches_audit({_WRITER: "from app.core.audit import record_audit_event\n"}) == []


_NAMES = "CAR = 'stock_item'\nOTHER = 'contract'\n"


@pytest.mark.parametrize(("prelude", "entity"), [
    ("", "'stock_item'"),
    ("_ENTITY = 'stock_item'\n", "_ENTITY"),
    ("from app.sales.names import CAR\n", "CAR"),
    ("from app.sales import names\n", "names.CAR"),
    ("from . import names\n", "names.CAR"),
])
@pytest.mark.parametrize("callee", ["record_audit_event", "audit.record_audit_event", "AuditEvent", "audit_write", "Row",
                                    "ReRow", "re_write"])
def test_a_stock_item_row_written_in_another_context_is_named(prelude, entity, callee):
    call = f"{callee}(db, entity_type={entity}, action='x')"
    aliased = {"audit_write": "from app.core.audit import record_audit_event as audit_write\n",
               "Row": "from app.core.audit_model import AuditEvent as Row\n",
               # Aliased from a module that re-binds the name, not the one defining it.
               "ReRow": "from app.core.audit import AuditEvent as ReRow\n",
               "re_write": "from app.vehicle.services.configuration import record_audit_event as re_write\n"}
    prelude = aliased.get(callee, "") + prelude
    line = prelude.count("\n") + 2
    sources = {"sales/names.py": _NAMES, "sales/a.py": f"{prelude}def f(db):\n    {call}\n",
               "inventory/b.py": f"{prelude}def f(db):\n    {call}\n"}
    name = {"audit_write": "record_audit_event", "Row": "AuditEvent", "ReRow": "AuditEvent",
            "re_write": "record_audit_event"}.get(callee, callee.split(".")[-1])
    assert stock_item_written_elsewhere(sources) == [f"sales/a.py:{line}: {name}(entity_type='stock_item')"]


def test_another_entity_type_constant_is_not_a_stock_item_row():
    sources = {"sales/names.py": _NAMES, "sales/a.py": (
        "from app.sales.names import OTHER\n_ENTITY = 'contract'\n"
        "def f(db):\n    record_audit_event(db, entity_type=_ENTITY)\n    record_audit_event(db, entity_type=OTHER)\n")}
    assert stock_item_written_elsewhere(sources) == []
