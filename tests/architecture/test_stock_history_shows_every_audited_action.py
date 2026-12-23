"""KAN-1265 PR 8 (Anto, 23.12.2026, ruling (3); ADR-411 and its addendum): the car's «Verlauf» shows
every change Stock audits on the car — but reservations, Wagenbuch lines and listing-text edits.

What is guaranteed, and how:
- Stock writes a car's audit rows only through `services/stock_item_audit.py::record_stock_item_audit`,
  whose `action` is a `StockItemAuditAction` (mypy holds every caller to a member). Every member is
  shown (`stock_history.SHOWN`) or excluded here with its reason — complete by construction.
- No other inventory module reaches the core audit log: none imports `app.core.audit` or
  `app.core.audit_model` in any form (`import`, `from app.core import audit`, a function-local import
  included), imports `app.core` or `app` themselves, or names `app.core.audit` in its text (an
  `importlib` string, an attribute chain).
- No module outside inventory writes a `stock_item` row with a literal `entity_type="stock_item"`
  (`record_audit_event(...)` or `AuditEvent(...)`). A non-literal one outside inventory is not
  read: rule 1 (one writer per fact) keeps Stock's rows Stock's, and review holds it.
"""

from __future__ import annotations

import ast
import pathlib

import pytest

from app.inventory.services.stock_history import SHOWN
from app.inventory.services.stock_item_audit import StockItemAuditAction

_APP = pathlib.Path(__file__).resolve().parents[2] / "app"
_WRITER = "inventory/services/stock_item_audit.py"
_AUDIT = "app.core.audit"

EXCLUDED: dict[str, str] = {
    "invoicing_gate_alarm": "an internal alarm that Sales' invoicing gate was passed, not a change to the car (Anto, 23.12.2026)",
}


def inventory_reaches_audit(sources: dict[str, str]) -> list[str]:
    """Each place an inventory module (path under app/) other than the one writer reaches the audit log."""

    found = []
    for path, source in sorted(sources.items()):
        if not path.startswith("inventory/") or path == _WRITER:
            continue
        if _AUDIT in source:
            found.append(f"{path}: names {_AUDIT}")
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and not node.level:
                names = [f"{node.module}.{alias.name}" for alias in node.names]
            else:
                continue
            if any(name.startswith(_AUDIT) or name in {"app", "app.core"} for name in names):
                found.append(f"{path}:{node.lineno}: imports {', '.join(names)}")
    return found


def stock_item_written_elsewhere(sources: dict[str, str]) -> list[str]:
    """Each `record_audit_event(...)` or `AuditEvent(...)` outside inventory with a literal `stock_item`."""

    found = []
    for path, source in sorted(sources.items()):
        if path.startswith("inventory/"):
            continue
        for node in ast.walk(ast.parse(source)):
            callee = getattr(node, "func", None)
            name = callee.id if isinstance(callee, ast.Name) else getattr(callee, "attr", None)
            if isinstance(node, ast.Call) and name in {"record_audit_event", "AuditEvent"} and any(
                kw.arg == "entity_type" and isinstance(kw.value, ast.Constant) and kw.value.value == "stock_item"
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
])
def test_an_inventory_module_reaching_the_audit_log_is_named(path, source, finding):
    assert finding in inventory_reaches_audit({path: source, _WRITER: "from app.core.audit import record_audit_event\n"})
    assert inventory_reaches_audit({_WRITER: "from app.core.audit import record_audit_event\n"}) == []


@pytest.mark.parametrize("call", [
    "record_audit_event(db, entity_type='stock_item', action='x')",
    "audit.record_audit_event(db, entity_type='stock_item', action='x')",
    "AuditEvent(entity_type='stock_item', action='x')",
])
def test_a_stock_item_row_written_in_another_context_is_named(call):
    sources = {"sales/services/a.py": f"def f(db):\n    {call}\n", "inventory/b.py": f"def f(db):\n    {call}\n"}
    assert stock_item_written_elsewhere(sources) == [f"sales/services/a.py:2: {call.split('(')[0].split('.')[-1]}(entity_type='stock_item')"]
